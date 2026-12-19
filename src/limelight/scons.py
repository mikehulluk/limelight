"""SCons build steps for a report: a data step, a step per figure and the
report, each a script that `limelight.build.step` starts.

In an `SConstruct`::

    import limelight.scons

    env = Environment(ENV=dict(os.environ))
    limelight.scons.generate(env, out="#_build")
    env.SConscript("report/SConscript", exports="env")

and in the report's `SConscript`::

    Import("env")
    data = env.Data("build_data.py", ["readings"], ["raw/readings.csv"])
    figure = env.Step("build_figure_trace.py", "_build/figures/trace.pfig", [data["readings"]])
    env.Report("my-report", [data["readings"], figure])

SCons compares contents, not times: a step whose output comes out the same
bytes as before does not rebuild what uses it. Every step also depends on
the Python packages the steps run - limelight, seriessource, pfig and
lightspeed - and on `uv.lock` when there is one, so changing any of them
rebuilds the report.

Two kinds of step need more than that:

- A step writing a recording with rollover empties its folder first
  (`limelight.build.fresh_folder`), since the writer numbers its files on
  from those already there, and declares the recording's `.sstemplate` as
  its target.
- A template's files are found by a glob, which SCons cannot see, so a
  template is scanned by a step run every build (`env.Scan`). A follower
  (seriessource's follow) is never used in a build: it keeps its own
  record of what it has read, which SCons's record cannot see, and the two
  would disagree.
"""

from __future__ import annotations

import importlib.util
import os
import sys
from pathlib import Path
from typing import Any

# The packages every step runs, whose files every step depends on.
PACKAGES = ("limelight", "seriessource", "pfig", "lightspeed")


def _package_files(env: Any, name: str) -> list[Any]:
    """Every file of the installed Python package `name`."""
    spec = importlib.util.find_spec(name)
    if spec is None or spec.origin is None:
        return []
    folder = Path(spec.origin).parent
    return [env.File(str(path)) for path in sorted(folder.rglob("*"))
            if path.is_file() and "__pycache__" not in path.parts]


def generate(env: Any, *, out: str = "#_build") -> None:
    """Give `env` the report steps - `env.Step`, `env.Data`, `env.Scan` and
    `env.Report` - each report's bundle and proof PDF written in `out`."""

    # The scripts run with this Python, the one SCons runs in. Which path it
    # was started by (python, python3, ...) is not part of what a step does,
    # so it is left out of the step's signature: $( ... $).
    env.SetDefault(PYTHON=sys.executable)
    env["RUN"] = "$( $PYTHON $)"
    # Whether a file changed is decided by its contents alone, hashed every
    # build: no change is missed, as one within a second of the last build
    # can be when its time is trusted.
    env.Decider("content")
    lock = env.File("#uv.lock")
    library = [file for name in PACKAGES for file in _package_files(env, name)]
    if os.path.exists(lock.abspath):
        library.append(lock)
    output = env.Dir(out)

    def Step(env: Any, script: str, targets: Any, sources: Any = (), args: str = "", *,
             given: str = "${TARGET.abspath}") -> Any:
        """Run `script` (from its folder) to make `targets` from `sources`.
        The script is given its first target's path (`given`), then `args`:
        `limelight.build.step` returns the first."""
        return env.Command(targets, [script, *sources, *library],
                           f"$RUN ${{SOURCES[0]}} {given} {args}".rstrip())

    def Data(env: Any, script: str, datasets: Any, sources: Any = (), csv: bool = True, also: Any = ()) -> dict:
        """The step writing `datasets`, each `_build/data/<id>.ssrec`, with
        `<id>.csv` beside it when `csv` (its data, written by the writer
        API), and the files `also`; the script is given the folder. Returns
        each dataset's .ssrec by id: a step that reads a dataset depends on
        its .ssrec, which checks the files it names."""
        suffixes = (".ssrec", ".csv") if csv else (".ssrec",)
        targets = [f"_build/data/{name}{suffix}" for name in datasets for suffix in suffixes]
        env.Step(script, [*targets, *also], sources, given="${TARGET.dir.abspath}")
        return {name: env.File(f"_build/data/{name}.ssrec") for name in datasets}

    def Scan(env: Any, template: str, dataset: str, since: bool = False) -> Any:
        """The step scanning the seriessource template `template` into
        `_build/data/<dataset>.ssrec`; returns that .ssrec.

        It runs every build, since the files the template's glob matches
        are not known to SCons; what uses the dataset rebuilds only when the
        scan comes out different. The scan is from scratch, or with `since`
        only what is new since the last one (which is why its .ssrec is
        never deleted before the step), from scratch when that one's files
        were rewritten or lost rows."""
        target = env.File(f"_build/data/{dataset}.ssrec")
        command = "$RUN -m limelight.build scan ${SOURCES[0]} $TARGET" + (" --since" if since else "")
        scanned = env.Command(target, [template, *library], command)
        env.AlwaysBuild(scanned)
        env.Precious(scanned)
        return target

    def Report(env: Any, name: str, sources: Any = ()) -> Any:
        """The report step, `build_report.py`, writing its bundle
        `<out>/<name>.limelight`, and the bundle's proof PDF.

        `scons <name>` builds both, and `scons -c` removes them and the
        report's _build folder."""
        bundle = env.Step("build_report.py", output.File(f"{name}.limelight"), sources)
        pdf = env.Command(output.File(f"{name}.pdf"), [bundle, *library], "$RUN -m limelight.cli pdf ${SOURCES[0]}")
        built = bundle + pdf
        env.Clean(built, env.Dir("_build"))
        env.Alias(name, built)
        env.Default(built)
        return built

    env.AddMethod(Step)
    env.AddMethod(Data)
    env.AddMethod(Scan)
    env.AddMethod(Report)


def exists(env: Any) -> bool:
    return True
