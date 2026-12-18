from __future__ import annotations

import argparse
import logging
import sys
from pathlib import Path
from typing import Sequence

import seriessource as ss

if __package__ in {None, ""}:
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
    from limelight.app import run_app
    from limelight.logging_config import configure_logging
    from limelight.reader import LimelightError
else:
    from .app import run_app
    from .logging_config import configure_logging
    from .reader import LimelightError

logger = logging.getLogger("limelight.gui_cli")


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="limelight-gui",
        description="Open a Limelight package in the desktop app.",
    )
    parser.add_argument(
        "package",
        nargs="?",
        help="Path to a .limelight or .ll folder or archive; omit it to be asked on startup",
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
