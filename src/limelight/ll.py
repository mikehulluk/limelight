"""``LL``: the short command.

``LL <package>`` opens a package in the desktop app, and ``LL`` alone opens
the app and asks for one; ``LL verify <package>``, ``LL pdf <package>`` and the
other subcommands are the command line (`cli`). The first argument decides
which, so the two never need to share a parser.
"""

from __future__ import annotations

import sys
from typing import Sequence

from . import cli, gui_cli

USAGE = f"""usage: LL [<package>] [--log-file PATH] [--debug-timing]
       LL {{{",".join(cli.COMMANDS)}}} ...

Open a Limelight package in the desktop app (the first form, as limelight-gui),
or inspect one from the command line (the second).

  LL example.limelight          open a package in the app
  LL                            open the app and choose a package there
  LL verify example.limelight   run a command (the commands are below)

commands:
{chr(10).join(f"  {command:<15}{summary}" for command, summary in cli.COMMAND_HELP.items())}

Run `LL <command> --help` or `LL --gui-help` for the details of either form.
"""


def main(argv: Sequence[str] | None = None) -> int:
    args = list(sys.argv[1:] if argv is None else argv)
    if args and args[0] in cli.COMMANDS:
        return cli.main(args)
    if args and args[0] in ("-h", "--help"):
        print(USAGE, end="")
        return 0
    if args and args[0] == "--gui-help":
        args[0] = "--help"
    return gui_cli.main(args)


if __name__ == "__main__":
    raise SystemExit(main())
