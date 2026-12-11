from types import SimpleNamespace
from typing import Any
from unittest.mock import AsyncMock
from uuid import uuid4

import meteorjson
import pytest
from fastapi import HTTPException, Request
from starlette.routing import Match

import uproot as u
import uproot.core as c
import uproot.deployment as d
import uproot.server4 as api
import uproot.storage as s
from uproot import server1, server2
from uproot.passwords import hash_password
from uproot.services import auth


@pytest.fixture(autouse=True)
def clean_rate_limit():
    auth.FAILED_ATTEMPTS.clear()
    auth.BANNED_IPS.clear()
    auth.LAST_CLEANUP = 0.0
    yield
    auth.FAILED_ATTEMPTS.clear()
    auth.BANNED_IPS.clear()
    auth.LAST_CLEANUP = 0.0


def reset_admin_state() -> None:
    d.DATABASE.reset()
    u.CONFIGS["test-api"] = []
    u.CONFIGS_EXTRA["test-api"] = {"settings": {}}

    with s.Admin() as admin:
        c.create_admin(admin)


def test_admin_api_uses_plural_resource_paths() -> None:
    prefix = api.router.prefix
    paths = {route.path for route in api.router.routes}

    expected_paths = {
        f"{prefix}/dashboard/",
        f"{prefix}/sessions/{{sname}}/",
        f"{prefix}/sessions/{{sname}}/players/group/",
        f"{prefix}/sessions/{{sname}}/players/initialize/",
        f"{prefix}/sessions/{{sname}}/players/admin-chat/replies/",
        f"{prefix}/sessions/{{sname}}/data/export/",
        f"{prefix}/sessions/{{sname}}/digests/",
        f"{prefix}/sessions/{{sname}}/digests/html/",
        f"{prefix}/sessions/{{sname}}/digests/{{appname}}/html/",
        f"{prefix}/sessions/{{sname}}/pipelines/{{appname}}/runs/",
        f"{prefix}/sessions/{{sname}}/pipelines/html/",
        f"{prefix}/sessions/{{sname}}/pipelines/{{appname}}/html/",
        f"{prefix}/rooms/{{roomname}}/",
        f"{prefix}/rooms/{{roomname}}/sessions/",
        f"{prefix}/rooms/{{roomname}}/sessions/",
        f"{prefix}/configs/{{cname}}/",
        f"{prefix}/database/dump/",
        f"{prefix}/praise/",
        f"{prefix}/auth/login/",
        f"{prefix}/auth/logout/",
        f"{prefix}/auth/logout-all/",
        f"{prefix}/sessions/{{sname}}/players/{{uname}}/",
        f"{prefix}/sessions/{{sname}}/online-players/",
    }

    assert expected_paths <= paths
    assert not any(path.startswith(f"{prefix}/session/") for path in paths)
    assert not any(path.startswith(f"{prefix}/room/") for path in paths)
    assert f"{prefix}/configs/{{cname}}/summary/" not in paths
    assert not any(path.startswith(f"{prefix}/auth/tokens/") for path in paths)
    assert f"{prefix}/sessions/{{sname}}/players/online/" not in paths

    pipeline_path = f"{prefix}/sessions/{{sname}}/pipelines/{{appname}}/runs/"
    pipeline_methods = set()
    for route in api.router.routes:
        if route.path == pipeline_path:
            pipeline_methods |= route.methods
    assert {"GET", "POST"} <= pipeline_methods


async def test_create_session_accepts_zero_players_like_the_admin_ui() -> None:
    reset_admin_state()
    sname = f"api-zero-{uuid4().hex[:8]}"

    result = await api.create_session(
        api.SessionCreate(config="test-api", n_players=0, sname=sname),
        None,
    )
    detail = await api.get_session(sname, None)

    assert result["sname"] == sname
    assert detail["n_players"] == 0
    assert detail["players"] == []


async def test_session_settings_validation_errors_are_bad_requests(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    reset_admin_state()

    def validate_session_settings(
        admin: s.Storage,
        config: str,
        settings: dict[str, Any],
    ) -> None:
        raise ValueError("Invalid example settings")

    app = SimpleNamespace(validate_session_settings=validate_session_settings)
    monkeypatch.setattr(u, "APPS", {"settings_app": app}, raising=False)
    monkeypatch.setitem(u.CONFIGS, "test-api", ["settings_app"])

    with pytest.raises(HTTPException) as excinfo:
        await api.create_session(
            api.SessionCreate(config="test-api", n_players=0),
            None,
        )

    assert excinfo.value.status_code == 400
    assert excinfo.value.detail == "Invalid example settings"

    roomname = f"api-settings-room-{uuid4().hex[:8]}"
    await api.create_room(
        api.RoomCreate(name=roomname, config="test-api"),
        None,
    )

    with pytest.raises(HTTPException) as excinfo:
        await api.create_session_in_room(
            roomname,
            api.RoomSessionCreate(config="test-api", n_players=0),
            None,
        )

    assert excinfo.value.status_code == 400
    assert excinfo.value.detail == "Invalid example settings"


async def test_room_patch_preserves_omitted_fields() -> None:
    reset_admin_state()
    roomname = f"api-room-{uuid4().hex[:8]}"

    await api.create_room(
        api.RoomCreate(
            name=roomname,
            config="test-api",
            capacity=5,
            open=True,
        ),
        None,
    )

    detail = await api.update_room(roomname, api.RoomUpdate(labels=["alpha"]), None)

    assert detail["config"] == "test-api"
    assert detail["capacity"] == 5
    assert detail["open"] is True
    assert detail["labels"] == ["alpha"]


async def test_data_export_matches_admin_ui_filetype_switch() -> None:
    reset_admin_state()
    sname = f"api-export-{uuid4().hex[:8]}"

    await api.create_session(
        api.SessionCreate(config="test-api", n_players=0, sname=sname),
        None,
    )

    csv_response = await api.download_session_export(
        sname,
        "csv",
        ["label"],
        True,
        None,
    )
    jsonl_response = await api.download_session_export(
        sname,
        "jsonl",
        ["label"],
        True,
        None,
    )

    assert csv_response.media_type == "application/zip"
    assert jsonl_response.media_type == "application/zip"

    with pytest.raises(HTTPException) as excinfo:
        await api.download_session_export(
            sname,
            "xlsx",
            [],
            True,
            None,
        )

    assert excinfo.value.status_code == 400


async def test_rest_auth_can_create_and_revoke_ui_browser_session(monkeypatch) -> None:
    reset_admin_state()
    monkeypatch.setattr(auth, "ADMINS", {})
    monkeypatch.setattr(auth, "ADMINS_HASH", None)
    monkeypatch.setattr(auth, "ADMINS_SECRET_KEY", None)
    monkeypatch.setattr(d, "ADMINS", {"admin": ...}, raising=False)
    monkeypatch.setattr(d, "LOGIN_TOKEN", "test-login-token")
    request = SimpleNamespace(client=SimpleNamespace(host="10.20.30.40"))

    created = await api.create_auth_session(
        request,
        api.AuthLogin(user="admin", token="test-login-token"),
    )
    sessions = await api.get_auth_sessions(None)
    revoked = await api.revoke_auth_session(
        api.AuthToken(auth_token=created["auth_token"]),
        None,
    )

    assert created["user"] == "admin"
    assert created["cookie"]["name"] == "uauth"
    assert auth.FAILED_ATTEMPTS == {}
    assert sessions["admin"]["token_count"] == 1
    assert revoked == {"user": "admin", "revoked": True}
    assert await api.get_auth_sessions(None) == {}


async def test_rest_auth_can_revoke_all_ui_browser_sessions_for_current_user(
    monkeypatch,
) -> None:
    reset_admin_state()
    monkeypatch.setattr(auth, "ADMINS", {})
    monkeypatch.setattr(auth, "ADMINS_HASH", None)
    monkeypatch.setattr(auth, "ADMINS_SECRET_KEY", None)
    monkeypatch.setattr(d, "ADMINS", {"admin": ...}, raising=False)
    monkeypatch.setattr(d, "LOGIN_TOKEN", "test-login-token")
    request = SimpleNamespace(client=SimpleNamespace(host="10.20.30.40"))

    first = await api.create_auth_session(
        request,
        api.AuthLogin(user="admin", token="test-login-token"),
    )
    await api.create_auth_session(
        request,
        api.AuthLogin(user="admin", token="test-login-token"),
    )

    revoked = await api.revoke_token_user_auth_sessions(
        api.AuthToken(auth_token=first["auth_token"]),
        None,
    )

    assert revoked == {"user": "admin", "revoked": 2}
    assert await api.get_auth_sessions(None) == {}


async def test_rest_auth_accepts_argon2id_admin_password(monkeypatch) -> None:
    reset_admin_state()
    monkeypatch.setattr(auth, "ADMINS", {})
    monkeypatch.setattr(auth, "ADMINS_HASH", None)
    monkeypatch.setattr(auth, "ADMINS_SECRET_KEY", None)
    monkeypatch.setattr(
        d, "ADMINS", {"alice": hash_password("wonderland")}, raising=False
    )
    request = SimpleNamespace(client=SimpleNamespace(host="10.20.30.41"))

    with pytest.raises(HTTPException) as excinfo:
        await api.create_auth_session(
            request, api.AuthLogin(user="alice", pw="wonderlant")
        )

    assert excinfo.value.status_code == 401

    created = await api.create_auth_session(
        request, api.AuthLogin(user="alice", pw="wonderland")
    )

    assert created["user"] == "alice"
    assert auth.FAILED_ATTEMPTS == {}


async def test_rest_auth_rate_limits_before_rechecking_credentials(monkeypatch):
    ip = "10.20.30.40"
    request = SimpleNamespace(client=SimpleNamespace(host=ip))
    authenticate = AsyncMock(return_value=None)
    monkeypatch.setattr(auth, "create_auth_token_async", authenticate)
    monkeypatch.setattr(auth, "MAX_FAILED_ATTEMPTS", 1)

    with pytest.raises(HTTPException) as excinfo:
        await api.create_auth_session(request, api.AuthLogin(user="admin", pw="bad"))

    assert excinfo.value.status_code == 401

    with pytest.raises(HTTPException) as excinfo:
        await api.create_auth_session(request, api.AuthLogin(user="admin", pw="bad"))

    assert excinfo.value.status_code == 429
    assert authenticate.await_count == 1


async def create_api_session(n_players: int = 0) -> tuple[str, list[str]]:
    sname = f"api-{uuid4().hex[:8]}"

    await api.create_session(
        api.SessionCreate(config="test-api", n_players=n_players, sname=sname),
        None,
    )

    return sname, (await api.get_session(sname, None))["players"]


@pytest.mark.parametrize("entrypoint", ["browser", "session", "player"])
async def test_initialization_callbacks_run_once_across_entrypoints(
    monkeypatch: pytest.MonkeyPatch, entrypoint: str
) -> None:
    reset_admin_state()
    calls: list[str] = []

    def new_session(session: s.Storage) -> None:
        calls.append("session")
        session.ready = True

    def new_player(player: s.Storage) -> None:
        assert player.session.ready
        calls.append(player.name)
        player.ready = True

    def page_order(player: s.Storage) -> list[Any]:
        assert player.ready
        return []

    app = SimpleNamespace(
        new_session=new_session, new_player=new_player, page_order=page_order
    )
    monkeypatch.setattr(u, "APPS", {"init_app": app}, raising=False)
    monkeypatch.setitem(u.CONFIGS, "test-api", ["init_app"])
    sname, unames = await create_api_session(n_players=2)

    if entrypoint == "browser":
        with s.Player(sname, unames[0]) as player:
            server1.initialize(player)
    elif entrypoint == "session":
        await api.initialize_session(sname, None)
    else:
        await api.initialize_players(sname, api.PlayersAction(unames=unames[:1]), None)

    for uname in unames:
        with s.Player(sname, uname) as player:
            server1.initialize(player)
            player.page_order = ["stale"]
            server1.initialize(player)
            assert player.page_order == ["init_app/#StartApp"]

    await api.initialize_players(sname, api.PlayersAction(unames=unames), None)
    assert calls == ["session", *unames]

    with pytest.raises(HTTPException) as excinfo:
        await api.initialize_session(sname, None)
    assert excinfo.value.status_code == 400


@pytest.mark.parametrize("callback", ["new_session", "new_player"])
async def test_failed_initialization_can_be_retried_through_another_entrypoint(
    monkeypatch: pytest.MonkeyPatch, callback: str
) -> None:
    reset_admin_state()
    attempts = 0

    def initialize(player: s.Storage) -> None:
        nonlocal attempts
        attempts += 1
        if attempts == 1:
            raise RuntimeError("Callback failed")

    monkeypatch.setattr(
        u,
        "APPS",
        {"init_app": SimpleNamespace(**{callback: initialize})},
        raising=False,
    )
    monkeypatch.setitem(u.CONFIGS, "test-api", ["init_app"])
    sname, unames = await create_api_session(n_players=1)

    with (
        s.Player(sname, unames[0]) as player,
        pytest.raises(RuntimeError, match="Callback failed"),
    ):
        server1.initialize(player)

    with s.Session(sname) as session, s.Player(sname, unames[0]) as player:
        assert session._uproot_initialized is (callback == "new_player")
        assert not player._uproot_initialized

    await api.initialize_players(sname, api.PlayersAction(unames=unames), None)
    assert attempts == 2
    with s.Session(sname) as session, s.Player(sname, unames[0]) as player:
        assert session._uproot_initialized
        assert player._uproot_initialized


async def test_session_settings_may_contain_any_key() -> None:
    reset_admin_state()
    sname, _ = await create_api_session()

    result = await api.update_session_settings(
        sname,
        api.SettingsUpdate(settings={"sname": 1, "settings": 2}),
        None,
    )
    detail = await api.get_session(sname, None)

    assert result == {"settings": {"sname": 1, "settings": 2}}
    assert detail["settings"] == {"sname": 1, "settings": 2}


async def test_invalid_player_field_names_are_bad_requests() -> None:
    reset_admin_state()
    sname, unames = await create_api_session(1)

    with pytest.raises(HTTPException) as excinfo:
        await api.set_player_fields(
            sname,
            api.PlayersFields(unames=unames, fields={"ok": 1, "a b": 2}),
            None,
        )

    assert excinfo.value.status_code == 400
    assert (await api.get_player(sname, unames[0], ["ok"], None)) == {"ok": None}


async def test_get_player_returns_requested_fields() -> None:
    reset_admin_state()
    sname, unames = await create_api_session(2)

    await api.set_player_fields(
        sname,
        api.PlayersFields(unames=unames[:1], fields={"score": 7}),
        None,
    )

    assert await api.get_player(sname, unames[0], ["score"], None) == {"score": 7}

    with pytest.raises(HTTPException) as excinfo:
        await api.get_player(sname, "nobody", ["score"], None)

    assert excinfo.value.status_code == 404


async def test_online_username_reaches_the_player_detail_route() -> None:
    reset_admin_state()
    sname = f"api-online-{uuid4().hex[:8]}"
    await api.create_session(
        api.SessionCreate(
            config="test-api", n_players=1, sname=sname, unames=["online"]
        ),
        None,
    )

    assert await api.get_player(sname, "online", ["id"], None) == {"id": 0}

    for path, expected_endpoint in (
        (f"{api.router.prefix}/sessions/{sname}/players/online/", api.get_player),
        (
            f"{api.router.prefix}/sessions/{sname}/online-players/",
            api.get_online_players,
        ),
    ):
        scope = {"type": "http", "method": "GET", "path": path, "root_path": ""}
        matched_route = next(
            route
            for route in api.router.routes
            if route.matches(scope)[0] is Match.FULL
        )
        assert matched_route.endpoint is expected_endpoint


async def test_session_active_and_testing_are_set_explicitly() -> None:
    reset_admin_state()
    sname, _ = await create_api_session()

    for _ in range(2):
        assert await api.set_session_active(
            sname, api.SessionActive(active=False), None
        ) == {"active": False}
        assert await api.set_session_testing(
            sname, api.SessionTesting(testing=True), None
        ) == {"testing": True}


async def test_room_session_defaults_to_room_config() -> None:
    reset_admin_state()
    roomname = f"api-room-{uuid4().hex[:8]}"
    bare_roomname = f"api-bare-{uuid4().hex[:8]}"

    await api.create_room(api.RoomCreate(name=roomname, config="test-api"), None)
    await api.create_room(api.RoomCreate(name=bare_roomname), None)

    result = await api.create_session_in_room(
        roomname,
        api.RoomSessionCreate(n_players=1),
        None,
    )

    assert result["config"] == "test-api"
    assert result["roomname"] == roomname

    with pytest.raises(HTTPException) as excinfo:
        await api.create_session_in_room(
            bare_roomname,
            api.RoomSessionCreate(n_players=1),
            None,
        )

    assert excinfo.value.status_code == 400


@pytest.mark.parametrize(
    "handler", [api.run_session_pipeline_response, server2.session_pipeline_run]
)
@pytest.mark.parametrize(
    "method, body, expected",
    [
        ("GET", b"", None),
        ("POST", b"false", False),
        ("POST", b'{"limit":3}', {"limit": 3}),
    ],
)
async def test_pipeline_routes_pass_data(monkeypatch, handler, method, body, expected):
    reset_admin_state()

    def pipeline(session, data):
        return {"session": session.name, "data": data}

    monkeypatch.setattr(
        u, "APPS", {"pipeline_app": SimpleNamespace(pipeline=pipeline)}, raising=False
    )
    monkeypatch.setitem(u.CONFIGS, "test-api", ["pipeline_app"])
    sname = (await create_api_session())[0]

    async def receive():
        return {"type": "http.request", "body": body}

    request = Request({"type": "http", "method": method}, receive)
    response = await handler(request, sname, "pipeline_app", "csv")

    assert response.status_code == 200
    assert meteorjson.loads(response.body) == {"session": sname, "data": expected}


async def test_pipeline_filetype_is_checked_before_running(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    reset_admin_state()
    calls = []

    def pipeline(session: s.Storage, data: Any = None) -> list[dict[str, Any]]:
        calls.append(session.name)
        return [{"a": 1}]

    app = SimpleNamespace(pipeline=pipeline)
    monkeypatch.setattr(u, "APPS", {"pipeline_app": app}, raising=False)
    monkeypatch.setitem(u.CONFIGS, "test-api", ["pipeline_app"])
    sname, _ = await create_api_session()
    request = SimpleNamespace(method="GET")

    with pytest.raises(HTTPException) as excinfo:
        await api.get_session_pipeline_run(request, sname, "pipeline_app", "xlsx", None)

    assert excinfo.value.status_code == 400
    assert calls == []


async def test_digest_fragments_skip_apps_without_template(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    reset_admin_state()
    app = SimpleNamespace(digest=lambda session: 1)
    monkeypatch.setattr(u, "APPS", {"digest_app_without_template": app}, raising=False)
    monkeypatch.setitem(u.CONFIGS, "test-api", ["digest_app_without_template"])
    sname, _ = await create_api_session()

    assert await api.get_session_digest_fragments(sname, None) == {
        "apps": ["digest_app_without_template"],
        "html": {},
    }


async def test_dashboard_reports_version_and_announcements_nudge(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    reset_admin_state()
    monkeypatch.setattr(d, "UPSTREAM", False)
    monkeypatch.setattr(api.session_ops, "sessions", dict)

    dashboard = await api.get_dashboard(None)

    assert dashboard["uproot_version"] == u.__version__
    assert dashboard["nudge_announcements"] is False
