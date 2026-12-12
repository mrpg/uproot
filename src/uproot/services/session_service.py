# Copyright Max R. P. Grossmann, Holger Gerhardt, et al., 2025.
# SPDX-License-Identifier: LGPL-3.0-or-later

"""Session management service."""

from collections.abc import Iterable
from typing import Any

from fastapi import HTTPException, Request

import uproot as u
import uproot.core as c
import uproot.deployment as d
import uproot.storage as s
import uproot.types as t
from uproot.stable import parse_json
from uproot.types import ensure_awaitable


def session_exists(sname: t.Sessionname, raise_http: bool = True) -> None:
    """Check if a session exists.

    Args:
        sname: Session name to check
        raise_http: If True, raise HTTPException; otherwise raise ValueError
    """
    with s.Admin() as admin:
        if sname not in admin._uproot_sessions:
            if raise_http:
                raise HTTPException(status_code=404, detail="Session not found")
            else:
                raise ValueError("Session not found")


def players_exist(
    sname: t.Sessionname, unames: Iterable[str], raise_http: bool = True
) -> None:
    """Check that a session exists and contains all given players.

    Args:
        sname: Session name to check
        unames: Usernames that must belong to the session
        raise_http: If True, raise HTTPException; otherwise raise ValueError
    """
    session_exists(sname, raise_http)

    with s.Session(sname) as session:
        known = {pid.uname for pid in session._uproot_players}

    for uname in unames:
        if uname not in known:
            detail = f"Player {uname!r} not found in session {sname!r}"

            if raise_http:
                raise HTTPException(status_code=404, detail=detail)
            else:
                raise ValueError(detail)


def sessions() -> dict[str, dict[str, Any]]:
    """Get all sessions with their stats."""
    if d.PUBLIC_DEMO:
        return {}

    stats = {}

    with s.Admin() as admin:
        snames = admin._uproot_sessions

    for sname in snames:
        with s.Session(sname) as session:
            stats[sname] = {
                "sname": session.name,  # Exactly equal to sname
                "created": session.history()["_uproot_session"][0].time,
                "active": session.active,
                "config": session.config,
                "room": session.room,
                "description": session.description,
                "n_players": len(session._uproot_players),
                "n_groups": len(session._uproot_groups),
            }

    return stats


async def flip_active(sname: t.Sessionname) -> None:
    """Toggle the active status of a session."""
    session_exists(sname, False)

    with s.Session(sname) as session:
        session.active = not session.active


async def set_active(sname: t.Sessionname, active: bool) -> None:
    """Set the active status of a session."""
    session_exists(sname, False)

    with s.Session(sname) as session:
        session.active = active


async def flip_testing(sname: t.Sessionname) -> None:
    """Toggle the testing status of a session."""
    session_exists(sname, False)

    with s.Session(sname) as session:
        session._uproot_testing = not session._uproot_testing


async def set_testing(sname: t.Sessionname, testing: bool) -> None:
    """Set the testing status of a session."""
    session_exists(sname, False)

    with s.Session(sname) as session:
        session._uproot_testing = testing


def run_new_session_callbacks(session: s.Storage) -> None:
    if session._uproot_initialized:
        return

    for appname in session.apps:
        app = u.APPS[appname]

        if hasattr(app, "new_session"):
            app.new_session(session)

    session._uproot_initialized = True


async def run_new_session(sname: t.Sessionname) -> None:
    """Manually run new_session callbacks for a session that hasn't been initialized."""
    session_exists(sname, False)

    with s.Session(sname) as session:
        if session._uproot_initialized:
            raise HTTPException(status_code=400, detail="Session already initialized")

        run_new_session_callbacks(session)


async def update_description(sname: t.Sessionname, newdesc: str) -> None:
    """Update session description."""
    if d.PUBLIC_DEMO:
        raise PermissionError("Cannot update description in public demo.")

    session_exists(sname, False)

    with s.Session(sname) as session:
        session.description = newdesc if newdesc else None


async def update_settings(sname: t.Sessionname, settings: dict[str, Any]) -> None:
    """Update session settings."""
    session_exists(sname, False)

    if not isinstance(settings, dict):
        raise TypeError("Session settings must be a JSON object")

    with s.Admin() as admin, s.Session(sname) as session:
        c.validate_session_settings(admin, session.config, settings)
        session._uproot_settings = settings


def get_digest(sname: t.Sessionname) -> list[str]:
    """Get list of apps that have digest methods for a session."""
    with s.Session(sname) as session:
        apps = session.apps

    return [appname for appname in apps if hasattr(u.APPS[appname], "digest")]


def get_pipelines(sname: t.Sessionname) -> list[str]:
    """Get list of apps that have pipeline methods for a session."""
    with s.Session(sname) as session:
        apps = session.apps

    return [appname for appname in apps if hasattr(u.APPS[appname], "pipeline")]


async def pipeline_data_from_request(request: Request) -> Any:
    if request.method != "POST":
        return None

    body = await request.body()
    if not body.strip():
        return None

    try:
        return parse_json(body)
    except (ValueError, RecursionError) as exc:
        raise HTTPException(
            status_code=400, detail="Pipeline data must be valid JSON"
        ) from exc


async def run_pipeline(
    sname: t.Sessionname,
    appname: str,
    data: Any = None,
) -> Any:
    """Call pipeline(session=session, data=data), awaiting an async result."""
    session_exists(sname, False)

    if appname not in get_pipelines(sname):
        raise ValueError("No pipeline available")

    app = u.APPS[appname]

    with s.Session(sname) as session:
        return await ensure_awaitable(
            app.pipeline,
            session=session,
            data=data,
        )
