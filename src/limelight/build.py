"""For a report's build steps: each a script that writes one thing - the
datasets of a data step, a figure package, or the report - into the path
the build gives it::

    from limelight.build import step

    def main() -> None:
        out = step(__file__)
        ...
        print(fig.write_pfig(out))

A step works from its own folder, so the paths it reads - and the local paths
its packages record - are relative to that folder, which can then be moved or
checked out elsewhere. `limelight.scons` gives the build's side: an SCons
build whose steps pass each script its target.
"""

from __future__ import annotations

import os
import shutil
import sys
from pathlib import Path


def step(script: str | Path) -> Path:
    """Start a build step: work from the folder `script` is in (pass
    `__file__`), wherever the step was started from, and return the path to
    write, the step's first argument (`limelight.scons` gives each step its
    target; a data step its datasets' folder). Arguments after it are the
    step's own (`sys.argv[2:]`)."""

    folder = Path(script).resolve().parent
    if len(sys.argv) < 2:
        raise SystemExit(f"{sys.argv[0]}: give the path to write, as the build does: "
                         f"python {Path(script).name} <path>")
    target = Path(sys.argv[1]).resolve()
    os.chdir(folder)
    return target


def fresh_folder(path: str | Path) -> Path:
    """An empty folder at `path`, whatever was there removed; return it.

    For a step that writes a recording with rollover: seriessource's writer
    numbers its files on from those already in the folder, so a step run
    again would add to the last run's files rather than replace them. Such a
    step declares the recording's `.sstemplate` as its target."""

    folder = Path(path)
    if folder.is_dir() and not folder.is_symlink():
        shutil.rmtree(folder)
    elif folder.exists() or folder.is_symlink():
        folder.unlink()
    folder.mkdir(parents=True)
    return folder


def scan(template: str | Path, target: str | Path, *, since: bool = False) -> Path:
    """Scan the seriessource template `template` into the recording `target`
    (an `.ssrec`); return `target`.

    The scan is from scratch, unless `since`: then it reads only what is new
    since the last scan, `target` as it is, and scans from scratch when that
    scan's files were rewritten or lost rows (or there is none). A build
    runs it every time (`env.Scan`), since the files a glob matches are not
    known to the build."""

    import seriessource as ss

    target = Path(target)
    loaded = ss.load_template(template)
    spec = None
    if since and target.exists():
        try:
            spec = loaded.scan(since=ss.load(target))
        except (ss.SourceRewrittenError, ss.RowsLostError) as error:
            print(f"{template}: scanning from scratch: {error}")
    if spec is None:
        spec = loaded.scan()
    target.parent.mkdir(parents=True, exist_ok=True)
    spec.save(target, overwrite=True)
    return target


def _main(argv: list[str]) -> None:
    """`python -m limelight.build scan TEMPLATE TARGET [--since]`, as `env.Scan` runs it."""

    if len(argv) not in (3, 4) or argv[0] != "scan" or argv[3:] not in ([], ["--since"]):
        raise SystemExit("usage: python -m limelight.build scan TEMPLATE TARGET [--since]")
    print(scan(argv[1], argv[2], since=argv[3:] == ["--since"]))


if __name__ == "__main__":
    _main(sys.argv[1:])
