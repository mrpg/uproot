# Copyright Max R. P. Grossmann, Holger Gerhardt, et al., 2025.
# SPDX-License-Identifier: LGPL-3.0-or-later

import asyncio
import gzip
import logging
import os
import platform
import shutil
import signal
import sys
import tempfile
import time
import zipfile
from collections.abc import Collection, Generator, Mapping
from contextlib import contextmanager
from pathlib import Path
from typing import Any

import click
import h2corn
import httpx2
from click.core import ParameterSource

import uproot.deployment as d
import uproot.examples as ex
from uproot import archive

sys.argv[0] = "uproot"


@contextmanager
def confirmation(
    action: str, ctx: click.Context, yes: bool = False
) -> Generator[None, None, None]:
    """Context manager for dangerous operations requiring confirmation."""
    if not yes:
        user_says = input(f"Please type YES to {action}: ")

        if user_says != "YES":
            click.echo("Aborting.")
            if ctx:
                ctx.exit(1)
            else:
                sys.exit(1)

        for i in range(3):
            # We are nice
            print(f"{3 - i}...")
            time.sleep(1)

    try:
        yield
    finally:
        if not yes:
            click.echo("Done.")


def set_ulimit() -> None:
    if platform.system() == "Windows":
        return

    try:
        import resource
    except ModuleNotFoundError:
        return

    try:
        resource.setrlimit(
            resource.RLIMIT_NOFILE, (resource.RLIM_INFINITY, resource.RLIM_INFINITY)
        )
    except (OSError, ValueError):
        try:
            hard_limit = resource.getrlimit(resource.RLIMIT_NOFILE)[1]
            resource.setrlimit(resource.RLIMIT_NOFILE, (hard_limit, hard_limit))
        except (OSError, ValueError):
            pass


def configure_server(
    host: str,
    port: int,
    unsafe: bool,
    public_demo: bool,
    uds: str | None = None,
) -> None:
    if public_demo and not unsafe:
        raise click.ClickException(
            "If you use --public-demo, you MUST also use --unsafe."
        )

    d.HOST = host
    d.PORT = port
    d.UDS = uds
    d.UNSAFE = unsafe
    d.PUBLIC_DEMO = public_demo


def listener_kwargs(host: str, port: int, uds: str | None) -> dict[str, Any]:
    if uds is None:
        return {"host": host, "port": port}

    # Owner and group may connect. Restrict access further through the
    # permissions of the socket's directory.
    return {"bind": (f"unix:{uds}",), "unix_permissions": 0o660}


# h2corn settings that uproot controls, with the reason shown to users
UPROOT_H2CORN_SETTINGS = {
    "bind": "Use --host, --port or --uds instead.",
    "host": "Use --host instead.",
    "port": "Use --port instead.",
    "unix_permissions": "Use --uds and the permissions of its directory instead.",
    # Live experiment state and database connections must stay in one process
    # with one loop thread.
    "workers": "uproot runs in a single process.",
    "loop_threads": "uproot runs on a single loop thread.",
}


def h2corn_env_kwargs(env: Mapping[str, str]) -> dict[str, str]:
    """h2corn settings from H2CORN_* environment variables, still unparsed."""
    kwargs = {}

    for name, value in env.items():
        if not name.startswith("H2CORN_"):
            continue

        key = name.removeprefix("H2CORN_").lower()
        if key in UPROOT_H2CORN_SETTINGS:
            raise click.ClickException(
                f"{name} is not supported because uproot sets {key} itself. "
                f"{UPROOT_H2CORN_SETTINGS[key]}"
            )
        if key == "config":
            raise click.ClickException(
                f"{name} is not supported. Set single H2CORN_* environment "
                "variables or upd.H2CORN_KWARGS in main.py instead."
            )

        kwargs[key] = value

    return kwargs


def h2corn_config(
    host: str,
    port: int,
    uds: str | None = None,
    env: Mapping[str, str] | None = None,
) -> h2corn.Config:
    """Merge h2corn settings. Environment variables override main.py."""
    env_kwargs = h2corn_env_kwargs(os.environ if env is None else env)

    try:
        # from_mapping parses strings like h2corn's own environment variables
        # and treats other values like the Config constructor.
        return h2corn.Config.from_mapping(
            d.H2CORN_KWARGS
            | env_kwargs
            | listener_kwargs(host, port, uds)
            | {"workers": 1, "loop_threads": 1}
        )
    except (TypeError, ValueError) as e:
        raise click.ClickException(
            "Invalid h2corn settings in H2CORN_* environment variables or "
            f"upd.H2CORN_KWARGS: {e}"
        ) from e


def run_server(host: str, port: int, uds: str | None = None) -> None:
    from main import uproot_server

    set_ulimit()
    config = h2corn_config(host, port, uds)

    async def serve() -> None:
        # Keep live experiment state and database connections in this process.
        server = h2corn.Server(uproot_server, config)
        loop = asyncio.get_running_loop()
        # Signal handlers interrupt the loop thread, which may hold a lock that
        # server.shutdown() takes, so defer the call to the loop.
        handlers = {
            signum: signal.signal(
                signum,
                lambda signum, frame: loop.call_soon_threadsafe(server.shutdown),
            )
            for signum in (signal.SIGINT, signal.SIGTERM)
        }
        try:
            await server.serve()
        finally:
            for signum, handler in handlers.items():
                signal.signal(signum, handler)

    asyncio.run(serve())


def show_announcements(data: dict[str, Any], current_version: str) -> None:
    click.secho(
        f"You are running version {current_version}. "
        f"The current version is {data['recommendedVersion']}.",
        fg="cyan",
    )

    if general_announcement := data.get("generalAnnouncement"):
        click.secho(f"General announcement: {general_announcement}", fg="green")

    version_announcement = data.get("versionAnnouncement")

    if not data.get("versionIsCurrent"):
        click.secho(
            "Your version is outdated. How to upgrade: https://uproot.science/upgrade/",
            fg="red",
            bold=True,
        )
    elif version_announcement is None:
        click.secho("Your version appears to be up to date.", fg="green")

    if version_announcement is not None:
        click.secho(
            f"Announcement for your version: {version_announcement}",
            fg="red",
            bold=True,
        )


def project_configs() -> list[str]:
    import uproot as u

    return sorted(config for config in u.CONFIGS if not config.startswith("~"))


def resolve_start_config(config_arg: str | None, config: str | None) -> str:
    if config_arg and config:
        raise click.ClickException(
            "Pass the config either as CONFIG or --config, not both."
        )

    selected_config = config or config_arg
    configs = project_configs()
    config_list = ", ".join(configs)

    if selected_config:
        if selected_config not in configs:
            if config_list:
                raise click.ClickException(
                    f"Unknown config {selected_config!r}. Available configs: {config_list}"
                )

            raise click.ClickException(f"Unknown config {selected_config!r}.")

        return selected_config

    if len(configs) == 1:
        return configs[0]

    if configs:
        raise click.ClickException(
            f"Multiple configs are loaded. Pass one explicitly: {config_list}"
        )

    raise click.ClickException("No project configs are loaded.")


def quick_room_number(roomname: str) -> int | None:
    if not roomname.startswith("quick"):
        return None

    suffix = roomname.removeprefix("quick")
    if not suffix.isdigit():
        return None

    return int(suffix)


def next_quick_roomname(roomnames: Collection[str]) -> str:
    highest = 0

    for roomname in roomnames:
        number = quick_room_number(roomname)

        if number is not None:
            highest = max(highest, number)

    return f"quick{highest + 1}"


def create_quick_room(config: str, simulate: bool) -> str:
    import uproot as u
    import uproot.core as c
    import uproot.jobs as j
    import uproot.rooms as r
    from uproot.storage import Admin, Session

    d.DATABASE.ensure()

    with Admin() as admin:
        c.create_admin(admin)
        j.synchronize_rooms(admin)

        roomname = next_quick_roomname(admin.rooms)
        sid = c.create_session(
            admin,
            config,
            settings=u.CONFIGS_EXTRA.get(config, {}).get("settings", {}),
        )
        admin.rooms[roomname] = r.room(
            roomname,
            config=config,
            open=True,
            sname=sid.sname,
        )

    with Session(sid.sname) as session:
        session.room = roomname

        if simulate:
            session._uproot_simulate = True

    r.sync(roomname)

    return roomname


async def get_examples(url: str, target_dir: str = "uproot-examples-main") -> None:
    zip_path = None
    try:
        async with (
            httpx2.AsyncClient(follow_redirects=True) as client,
            client.stream("GET", url) as response,
        ):
            response.raise_for_status()

            with tempfile.NamedTemporaryFile(suffix=".zip", delete=False) as f:
                zip_path = f.name
                async for chunk in response.aiter_bytes(8192):
                    f.write(chunk)

        if zip_path is None:
            raise RuntimeError("Failed to download ZIP archive")

        with zipfile.ZipFile(zip_path, "r") as zip_ref:
            all_files = zip_ref.namelist()

            readme_dirs = set()
            target_prefix = target_dir + "/"

            for file_path in all_files:
                if file_path.startswith(target_prefix) and file_path.endswith(
                    "README.md"
                ):
                    rel_path = file_path[len(target_prefix) :]
                    path_parts = rel_path.split("/")

                    if len(path_parts) == 2 and path_parts[1] == "README.md":
                        dir_name = path_parts[0]
                        readme_dirs.add(target_prefix + dir_name)

            for file_path in all_files:
                for readme_dir in readme_dirs:
                    if file_path.startswith(readme_dir + "/"):
                        rel_path = file_path[len(target_prefix) :]
                        target_path = Path(rel_path)

                        # Only create parent directory if the file is not at root level
                        if target_path.parent != Path():
                            target_path.parent.mkdir(parents=True, exist_ok=True)

                        # Skip if it's a directory entry
                        if not file_path.endswith("/"):
                            with (
                                zip_ref.open(file_path) as source,
                                open(target_path, "wb") as target,  # noqa: ASYNC230
                            ):
                                shutil.copyfileobj(source, target)
                        break
    finally:
        if zip_path is not None:
            Path(zip_path).unlink(missing_ok=True)


@click.group()
def cli() -> None:
    pass


# fmt: off
@click.command(help="Run this uproot project")
@click.option("--host", "-h", default="127.0.0.1", show_default="127.0.0.1", help="Host")
@click.option("--port", "-p", default=8000, show_default=8000, help="Port")
@click.option("--uds", default=None, metavar="PATH", help="Listen on a Unix domain socket instead of host and port (requires UPROOT_ORIGIN)")
@click.option("--unsafe", default=False, is_flag=True, help="Run without admin authentication")
@click.option("--public-demo", default=False, is_flag=True, help="Run a public demo (use with --unsafe)")
@click.pass_context
def run(
    ctx: click.Context,
    host: str,
    port: int,
    uds: str | None,
    unsafe: bool,
    public_demo: bool,
) -> None:
    if uds is not None:
        if not uds:
            raise click.UsageError("--uds requires a socket path.")
        if any(
            ctx.get_parameter_source(name) is not ParameterSource.DEFAULT
            for name in ("host", "port")
        ):
            raise click.UsageError("--uds cannot be combined with --host or --port.")
        if d.ORIGIN is None:
            raise click.UsageError(
                "--uds requires UPROOT_ORIGIN, the public address of the reverse "
                "proxy (e.g., UPROOT_ORIGIN=https://example.com)."
            )

    configure_server(host, port, unsafe, public_demo, uds)
    run_server(host, port, uds)


# fmt: off
@click.command(help="Create and open a quick room, then run this uproot project")
@click.option("--host", "-h", default="127.0.0.1", show_default="127.0.0.1", help="Host")
@click.option("--port", "-p", default=8000, show_default=8000, help="Port")
@click.option("--unsafe", default=False, is_flag=True, help="Run without admin authentication")
@click.option("--public-demo", default=False, is_flag=True, help="Run a public demo (use with --unsafe)")
@click.option("--config", "-c", default=None, help="Config to start")
@click.option("--simulate", default=False, is_flag=True, help="Enable simulation for the quick room session")
@click.argument("config_arg", required=False, metavar="CONFIG")
@click.pass_context
def start(
    ctx: click.Context,
    host: str,
    port: int,
    unsafe: bool,
    public_demo: bool,
    config: str | None,
    simulate: bool,
    config_arg: str | None,
) -> None:
    configure_server(host, port, unsafe, public_demo)
    selected_config = resolve_start_config(config_arg, config)
    d.QUICK_ROOM = create_quick_room(selected_config, simulate)
    run_server(host, port)


# fmt: off
@click.command(help="Check for important announcements")
def announcements() -> None:
    import uproot as u
    from uproot.services import config_service

    httpx2_logger = logging.getLogger("httpx2")
    previous_level = httpx2_logger.level
    httpx2_logger.setLevel(logging.WARNING)
    try:
        data = asyncio.run(config_service.announcements())
    finally:
        httpx2_logger.setLevel(previous_level)

    if data.get("error"):
        click.secho(
            "We couldn't load announcements. Please visit https://uproot.science/.",
            fg="red",
            bold=True,
        )
        raise click.exceptions.Exit(1)

    show_announcements(data, u.__version__)


# fmt: off
@click.command(help="Reset database")
@click.option("--yes", is_flag=True, help="Do not ask for confirmation.")
@click.pass_context
def reset(ctx: click.Context, yes: bool) -> None:
    with confirmation("reset the database", ctx, yes):
        d.DATABASE.reset()
        d.DATABASE.close()


# fmt: off
@click.command(help="Dump database to file")
@click.option("--file", required=True, help="Output file.")
@click.pass_context
def dump(ctx: click.Context, file: str) -> None:
    with gzip.open(file, "wb") as f:
        f.writelines(d.DATABASE.dump())


# fmt: off
@click.command(name="archive", help="Archive project code to file")
@click.option("--file", required=True, help="Output file.")
@click.pass_context
def archive_project(ctx: click.Context, file: str) -> None:
    root = Path(d.PATH)

    if not archive.available(root):
        raise click.ClickException(
            "Project code can only be archived if the project has a .gitignore."
        )

    if archive.contains(root, Path(file)):
        raise click.ClickException(
            "The archive must be stored outside the project, e.g., "
            f"--file {Path('..') / f'{root.resolve().name}.tar.gz'}"
        )

    with open(file, "wb") as f:
        archive.write(root, f)


# fmt: off
@click.command(help="Restore database from file")
@click.option("--file", required=True, help="Input file.")
@click.option("--yes", is_flag=True, help="Do not ask for confirmation.")
@click.pass_context
def restore(ctx: click.Context, file: str, yes: bool) -> None:
    with confirmation("reset the database", ctx, yes):
        d.DATABASE.reset()
        d.DATABASE.close()

    with open(file, "rb") as raw:
        magic = raw.read(2)
        raw.seek(0)
        if magic == b"\x1f\x8b":
            with gzip.open(raw, "rb") as gz:
                d.DATABASE.restore(gz)
        else:
            d.DATABASE.restore(raw)

    if not yes:
        click.echo("Database was restored.")


# fmt: off
@click.command(help="Create new app")
@click.option("--minimal", is_flag=True, help="Create a minimal app.")
@click.argument("app")
@click.pass_context
def new(ctx: click.Context, app: str, minimal: bool = False) -> None:
    if minimal:
        ex.new_minimal_app(Path(), app)
    else:
        ex.new_prisoners_dilemma(Path(), app)


# fmt: off
@click.command(help="Create new page in an app")
@click.argument("app")
@click.argument("page")
@click.pass_context
def newpage(ctx: click.Context, app: str, page: str) -> None:
    ex.new_page(Path(), app, page)


# fmt: off
@click.command(help="Download examples")
@click.pass_context
def examples(ctx: click.Context) -> None:
    asyncio.run(
        get_examples(
            "https://github.com/mrpg/uproot-examples/archive/refs/heads/main.zip"
        )
    )


# fmt: off
@click.command(help="View deployment")
@click.pass_context
def deployment(ctx: click.Context) -> None:
    for k, v in os.environ.items():
        if k.startswith("UPROOT"):
            click.echo(f"{k}={v}")


cli.add_command(announcements)
cli.add_command(archive_project)
cli.add_command(deployment)
cli.add_command(dump)
cli.add_command(examples)
cli.add_command(new)
cli.add_command(newpage)
cli.add_command(reset)
cli.add_command(restore)
cli.add_command(run)
cli.add_command(start)
