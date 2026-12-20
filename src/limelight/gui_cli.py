from __future__ import annotations

import argparse
import logging
import sys
from typing import Sequence

import seriessource as ss

from .logging_config import configure_logging
from .errors import LimelightError
from .reader import open_limelight

logger = logging.getLogger("limelight.gui_cli")


# The desktop app and the pdf command need Qt, which is the `gui` extra so
# that a library-only install (a server building packages, say) stays small.
GUI_MISSING_MESSAGE = (
    "The Limelight desktop app and PDF export need PySide6, which is the `gui` extra: "
    'install with `pip install "limelight-app[gui]"` (or `pip install -e ".[gui]"` from a checkout).'
)


def run_app(path: str | None = None, *, debug_timing: bool = False, dbg_server_port: int | None = None) -> None:
    log_path = configure_logging()
    logger.info("Starting Limelight app for %s; log file is %s", path, log_path)
    try:
        from .qt_app import prompt_for_package_path, run_qt_app
    except ImportError as error:
        logger.exception("Could not import Limelight Qt application dependencies")
        raise LimelightError(GUI_MISSING_MESSAGE) from error

    if path is None:
        # Launching from a desktop shortcut passes no package, so ask for one.
        path = prompt_for_package_path()
        if path is None:
            logger.info("No package selected; exiting")
            return

    logger.debug("Opening Limelight package %s", path)
    package = open_limelight(path)
    try:
        logger.debug("Reading manifest for %s", package.path)
        manifest, _ = package.checked()
        logger.info("Launching Limelight Qt app for %s", package.path)
        # The debug server implies --debug-timing: otherwise /timing has nothing to serve.
        run_qt_app(
            package,
            manifest,
            debug_timing=debug_timing or dbg_server_port is not None,
            dbg_server_port=dbg_server_port,
        )
    finally:
        logger.debug("Closing Limelight package %s", package.path)
        package.close()


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="limelight-gui",
        description="Open a Limelight package in the desktop app.",
    )
    parser.add_argument(
        "package",
        nargs="?",
        help="Path to a .limelight package or a .llf folder; omit it to be asked on startup",
    )
    parser.add_argument(
        "--log-file",
        help="Write diagnostic logs to this path instead of the default Limelight log file",
    )
    parser.add_argument(
        "--debug-timing",
        action="store_true",
        help="Log detailed UI/data rendering timings while the app is open",
    )
    parser.add_argument(
        "--dbg-server",
        type=int,
        nargs="?",
        const=8731,
        default=None,
        metavar="PORT",
        help=(
            "Start a loopback HTTP debug server (default port 8731) that an external tool can use to "
            "reload the open package, scroll to a figure or section, pop a figure out, and read "
            "logs/timing: POST /reload, POST /scroll-to {id}, POST /open-figure {id}, "
            "GET /logs?lines=N, GET /timing?lines=N. Implies --debug-timing."
        ),
    )

    # For the packaged-app smoke test: the keychain and the Public Suffix List
    # load from the bundle. Not in --help.
    parser.add_argument("--self-check", action="store_true", help=argparse.SUPPRESS)

    args = parser.parse_args(argv)
    if args.self_check:
        return _self_check()
    log_path = configure_logging(args.log_file)
    logger.info("Limelight GUI started with log file %s", log_path)

    try:
        run_app(args.package, debug_timing=args.debug_timing, dbg_server_port=args.dbg_server)
    except (FileNotFoundError, LimelightError, ss.Error) as error:
        logger.exception("Limelight failed: %s", error)
        return 1
    except Exception:
        logger.exception("Unexpected Limelight failure")
        return 1

    return 0


def _self_check() -> int:
    """Exit 0 if the bundled sign-in dependencies work (a keychain backend may still be absent)."""
    import keyring

    from seriessource.signin import registrable_domain

    # A windowed bundle has no stdout; the exit status is the answer there.
    if registrable_domain("a.b.example.co.uk") != "example.co.uk":
        if sys.stderr is not None:
            print("self-check: the Public Suffix List did not load", file=sys.stderr)
        return 1
    backend = keyring.get_keyring()
    # Windows and macOS always have a keychain; finding none there means the
    # bundle lost keyring's backends. (Headless Linux CI really has none.)
    if sys.platform in ("win32", "darwin") and type(backend).__module__.endswith(".fail"):
        if sys.stderr is not None:
            print("self-check: no keyring backend in the bundle", file=sys.stderr)
        return 1
    if sys.stdout is not None:
        print(f"self-check: ok (keyring backend {type(backend).__module__}.{type(backend).__name__})")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
