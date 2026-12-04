"""For a report's build steps: each a script that writes one package.

A step works from its own folder, so the paths it names - and the local paths
its packages record - are relative to that folder, which can then be moved or
checked out elsewhere::

    from limelight.build import output_path, run_here

    def main() -> None:
        run_here(__file__)
        ...
        print(project.write(output_path("_build/report.limelight"), overwrite=True))
"""

from __future__ import annotations

import os
import sys
from pathlib import Path


def run_here(script: str | Path) -> Path:
    """Work from the folder `script` is in (pass `__file__`), wherever the
    step was started from; return that folder."""

    folder = Path(script).resolve().parent
    os.chdir(folder)
    return folder


def output_path(default: str | Path) -> str:
    """Where the step writes: the path the build gives it as its one argument,
    else `default`."""

    if len(sys.argv) > 2:
        raise SystemExit(f"{sys.argv[0]}: takes at most one argument, the path to write; got {sys.argv[1:]}")
    return sys.argv[1] if len(sys.argv) == 2 else str(default)
