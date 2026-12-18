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
import shutil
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
    loaded = ss.load(template)
    if not isinstance(loaded, ss.RecordingSpecTemplate):
        raise SystemExit(f"{template} holds a {type(loaded).__name__}, not a template")
    spec = None
    if since and target.exists():
        try:
            spec = loaded.scan(since=ss.load(target))
        except (ss.SourceRewrittenError, ss.RowsLostError) as error:
            print(f"{template}: scanning from scratch: {error}")
    if spec is None:
        spec = loaded.scan()
    target.parent.mkdir(parents=True, exist_ok=True)
    spec.save(target)
    return target


def _main(argv: list[str]) -> None:
    """`python -m limelight.build scan TEMPLATE TARGET [--since]`, as `env.Scan` runs it."""

    if len(argv) not in (3, 4) or argv[0] != "scan" or argv[3:] not in ([], ["--since"]):
        raise SystemExit("usage: python -m limelight.build scan TEMPLATE TARGET [--since]")
    print(scan(argv[1], argv[2], since=argv[3:] == ["--since"]))


if __name__ == "__main__":
    _main(sys.argv[1:])
