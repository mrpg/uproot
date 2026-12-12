# Copyright Max R. P. Grossmann, Holger Gerhardt, et al., 2025.
# SPDX-License-Identifier: LGPL-3.0-or-later

import click
import pytest
from click.testing import CliRunner

import uproot as u
import uproot.cli as uproot_cli
from uproot import defaultcli
from uproot.services import config_service


def test_announcements_matches_status_page_messages(monkeypatch) -> None:
    data = {
        "recommendedVersion": u.__version__,
        "generalAnnouncement": "A general message.",
        "versionIsCurrent": True,
        "versionAnnouncement": "A version message.",
    }

    async def fetch_announcements():
        return data

    monkeypatch.setattr(config_service, "announcements", fetch_announcements)

    result = CliRunner().invoke(uproot_cli.cli, ["announcements"], color=True)

    assert result.exit_code == 0
    assert click.unstyle(result.output) == (
        f"You are running version {u.__version__}. "
        f"The current version is {u.__version__}.\n"
        "General announcement: A general message.\n"
        "Announcement for your version: A version message.\n"
    )
    assert (
        click.style("General announcement: A general message.", fg="green")
        in result.output
    )
    assert (
        click.style(
            "Announcement for your version: A version message.",
            fg="red",
            bold=True,
        )
        in result.output
    )


def test_announcements_error(monkeypatch) -> None:
    async def fetch_announcements():
        return {"error": True}

    monkeypatch.setattr(config_service, "announcements", fetch_announcements)

    result = CliRunner().invoke(uproot_cli.cli, ["announcements"])

    assert result.exit_code == 1
    assert "We couldn't load announcements." in result.output


def test_version_is_current() -> None:
    assert config_service.version_is_current("1.2.3", "1.2.3")
    assert config_service.version_is_current("1.10", "1.9.5")
    assert not config_service.version_is_current("1.2", "1.2.1")
    assert not config_service.version_is_current("1.2.3rc1", "1.2.3")
    assert not config_service.version_is_current("0.1.0rc1", "0.2.0")
    assert not config_service.version_is_current("garbage", "0.1")


def test_run_uds_requires_origin(monkeypatch) -> None:
    monkeypatch.setattr(uproot_cli.d, "ORIGIN", None)
    monkeypatch.setattr(
        uproot_cli, "run_server", lambda *args: pytest.fail("server started")
    )

    result = CliRunner().invoke(uproot_cli.run, ["--uds", "/tmp/uproot.sock"])

    assert result.exit_code == 2
    assert "--uds requires UPROOT_ORIGIN" in result.output


def test_run_uds_rejects_host_and_port(monkeypatch) -> None:
    monkeypatch.setattr(uproot_cli.d, "ORIGIN", "https://example.com")
    monkeypatch.setattr(
        uproot_cli, "run_server", lambda *args: pytest.fail("server started")
    )

    for extra in (["--port", "8000"], ["-h", "127.0.0.1"]):
        result = CliRunner().invoke(
            uproot_cli.run, ["--uds", "/tmp/uproot.sock", *extra]
        )

        assert result.exit_code == 2
        assert "--uds cannot be combined with --host or --port" in result.output


def test_run_uds_starts_server_on_socket(monkeypatch) -> None:
    calls = []
    for name in ("HOST", "PORT", "UDS", "UNSAFE", "PUBLIC_DEMO"):
        monkeypatch.setattr(uproot_cli.d, name, getattr(uproot_cli.d, name))
    monkeypatch.setattr(uproot_cli.d, "ORIGIN", "https://example.com")
    monkeypatch.setattr(uproot_cli, "run_server", lambda *args: calls.append(args))

    result = CliRunner().invoke(uproot_cli.run, ["--uds", "/run/uproot/uproot.sock"])

    assert result.exit_code == 0, result.output
    assert calls == [("127.0.0.1", 8000, "/run/uproot/uproot.sock")]
    assert uproot_cli.d.UDS == "/run/uproot/uproot.sock"


def test_h2corn_config_uds(monkeypatch) -> None:
    monkeypatch.setattr(uproot_cli.d, "H2CORN_KWARGS", {"unix_permissions": 0o777})

    config = uproot_cli.h2corn_config("127.0.0.1", 8000, "/run/u.sock", env={})

    assert config.bind == ("unix:/run/u.sock",)
    assert config.unix_permissions == 0o660


def test_h2corn_config_defaults(monkeypatch) -> None:
    monkeypatch.setattr(uproot_cli.d, "H2CORN_KWARGS", {"proxy_headers": True})

    config = uproot_cli.h2corn_config("0.0.0.0", 8080, env={})

    assert config.bind == ("0.0.0.0:8080",)
    assert config.proxy_headers is True
    assert config.trusted_peers == ("127.0.0.1", "::1", "unix")
    assert (config.workers, config.loop_threads) == (1, 1)


def test_h2corn_config_reads_environment(monkeypatch) -> None:
    monkeypatch.setattr(uproot_cli.d, "H2CORN_KWARGS", {"proxy_headers": True})

    config = uproot_cli.h2corn_config(
        "0.0.0.0",
        8080,
        env={
            "H2CORN_TRUSTED_PEERS": "*",
            "H2CORN_ACCESS_LOG": "false",
            "UPROOT_ORIGIN": "https://example.com",
        },
    )

    assert config.trusted_peers == ("*",)
    assert config.access_log is False
    assert config.proxy_headers is True


def test_h2corn_config_environment_overrides_main_py(monkeypatch) -> None:
    monkeypatch.setattr(
        uproot_cli.d,
        "H2CORN_KWARGS",
        {"proxy_headers": True, "trusted_peers": ("10.0.0.0/8",)},
    )

    config = uproot_cli.h2corn_config(
        "127.0.0.1", 8000, env={"H2CORN_TRUSTED_PEERS": "*"}
    )

    assert config.trusted_peers == ("*",)


def test_h2corn_config_keeps_main_py_strings(monkeypatch) -> None:
    monkeypatch.setattr(
        uproot_cli.d,
        "H2CORN_KWARGS",
        {"proxy_headers": True, "trusted_peers": "*"},
    )

    config = uproot_cli.h2corn_config("127.0.0.1", 8000, env={})

    assert config.trusted_peers == ("*",)


@pytest.mark.parametrize(
    "name",
    [
        "H2CORN_BIND",
        "H2CORN_HOST",
        "H2CORN_PORT",
        "H2CORN_UNIX_PERMISSIONS",
        "H2CORN_WORKERS",
        "H2CORN_LOOP_THREADS",
        "H2CORN_CONFIG",
    ],
)
def test_h2corn_config_rejects_settings_uproot_controls(monkeypatch, name) -> None:
    monkeypatch.setattr(uproot_cli.d, "H2CORN_KWARGS", {"proxy_headers": True})

    with pytest.raises(click.ClickException, match=name):
        uproot_cli.h2corn_config("127.0.0.1", 8000, env={name: "2"})


@pytest.mark.parametrize(
    "env",
    [
        {"H2CORN_NO_SUCH_SETTING": "1"},
        {"H2CORN_TRUSTED_PEERS": "not-an-address"},
        {"H2CORN_ACCESS_LOG": "maybe"},
    ],
)
def test_h2corn_config_rejects_invalid_environment(monkeypatch, env) -> None:
    monkeypatch.setattr(uproot_cli.d, "H2CORN_KWARGS", {"proxy_headers": True})

    with pytest.raises(click.ClickException, match="Invalid h2corn settings"):
        uproot_cli.h2corn_config("127.0.0.1", 8000, env=env)


def test_api_command_json(monkeypatch, capsys):
    def request(url, version, auth, method, endpoint, data):
        assert data == {"limit": 2**64 + 1}
        return 200, {"z": "Zoë", "a": 1}

    monkeypatch.setattr(defaultcli, "api_request", request)
    defaultcli.api_command("", 1, "", "POST", '{"limit":18446744073709551617}', "test")
    assert capsys.readouterr().out == '{\n  "z": "Zoë",\n  "a": 1\n}\n'

    with pytest.raises(SystemExit) as error:
        defaultcli.api_command("", 1, "", "POST", '{"n":Infinity}', "test")
    assert error.value.code == 1
    assert "Invalid JSON" in capsys.readouterr().err
