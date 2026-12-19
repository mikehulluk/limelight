# Build every example, a step at a time, into one folder:
#
#     uv run scons                                   # every example's bundle and proof PDF, a step per core
#     uv run scons example01-lotka-volterra          # one example (-j1 for one step at a time)
#     uv run scons -c                                # remove what was built
#
# Each example is a folder under examples/ with an SConscript listing its
# steps: a data step writing its datasets (seriessource recordings, .ssrec),
# a step per figure writing a figure package, and a report step writing the
# example's bundle, _build/examples/<name>.limelight, which a last step
# proofs as _build/examples/<name>.pdf.
#
# SCons compares contents, not times: a step whose output comes out the same
# bytes as before does not rebuild what uses it. Every step also depends on
# the Python packages the steps run - limelight, seriessource, pfig and lightspeed
# - and on uv.lock, so changing any of them rebuilds the examples.
#
# Two kinds of step need more than that:
#
# - A step writing a recording with rollover empties its folder first
#   (limelight.build.fresh_folder), since the writer numbers its files on
#   from those already there, and declares the recording's .sstemplate as
#   its target.
# - A template's files are found by a glob, which SCons cannot see, so a
#   template is scanned by a step run every build (env.Scan). A follower
#   (seriessource's follow) is never used in a build: it keeps its own
#   record of what it has read, which SCons's record cannot see, and the two
#   would disagree.

import importlib.util
import os
import sys
from pathlib import Path

# The scripts run with this Python, which is the one uv runs SCons with, and
# with this environment, so they find matplotlib's and Qt's settings.
env = Environment(ENV=dict(os.environ), PYTHON=sys.executable)
# Which path the Python was started by (python, python3, ...) is not part of
# what a step does, so it is left out of the step's signature: $( ... $).
env["RUN"] = "$( $PYTHON $)"
# Whether a file changed is decided by its contents alone, hashed every
# build: example 30's 400 MB source costs a little more than half a second,
# and no change is missed, as one within a second of the last build can be
# when its time is trusted.
env.Decider("content")
# A step per core unless -j says otherwise: the steps are separate processes.
SetOption("num_jobs", os.cpu_count() or 1)

OUT = Dir("#_build/examples")


def package_files(name):
    """Every file of the installed Python package `name`."""
    folder = Path(importlib.util.find_spec(name).origin).parent
    return [
        File(str(path))
        for path in sorted(folder.rglob("*"))
        if path.is_file() and "__pycache__" not in path.parts
    ]


# What every step runs, besides its own scripts.
LIBRARY = [*package_files("limelight"), *package_files("seriessource"), *package_files("pfig"), *package_files("lightspeed"),
           File("#uv.lock")]


def Step(env, script, targets, sources=(), args=""):
    """Run `script` (from its example's folder) to make `targets` from `sources`."""
    return env.Command(targets, [script, *sources, *LIBRARY], f"$RUN ${{SOURCES[0]}} {args}".rstrip())


def Data(env, script, datasets, sources=(), csv=True, also=()):
    """The step writing `datasets`, each `_build/data/<id>.ssrec`, with
    `<id>.csv` beside it when `csv` (its data, written by the writer API),
    and the files `also`. Returns each dataset's .ssrec by id: a step that
    reads a dataset depends on its .ssrec, which checks the files it names."""
    suffixes = (".ssrec", ".csv") if csv else (".ssrec",)
    targets = [f"_build/data/{name}{suffix}" for name in datasets for suffix in suffixes]
    env.Step(script, [*targets, *also], sources)
    return {name: File(f"_build/data/{name}.ssrec") for name in datasets}


def Scan(env, template, dataset, since=False):
    """The step scanning the seriessource template `template` into
    `_build/data/<dataset>.ssrec`; returns that .ssrec.

    It runs every build, since the files the template's glob matches are not
    known to SCons; what uses the dataset rebuilds only when the scan comes
    out different. The scan is from scratch, or with `since` only what is new
    since the last one (which is why its .ssrec is never deleted before the
    step), from scratch when that one's files were rewritten or lost rows."""
    target = File(f"_build/data/{dataset}.ssrec")
    command = "$RUN -m limelight.build scan ${SOURCES[0]} $TARGET" + (" --since" if since else "")
    scanned = env.Command(target, [template, *LIBRARY], command)
    env.AlwaysBuild(scanned)
    env.Precious(scanned)
    return target


def Report(env, name, sources=()):
    """The example's report step, writing its bundle, and the bundle's proof PDF.

    `build_report.py` is given the bundle's path. `scons <name>` builds both,
    and `scons -c` removes them and the example's _build folder.
    """
    bundle = env.Step("build_report.py", OUT.File(f"{name}.limelight"), sources, args="${TARGET.abspath}")
    pdf = env.Command(OUT.File(f"{name}.pdf"), [bundle, *LIBRARY], "$RUN -m limelight.cli pdf ${SOURCES[0]}")
    built = bundle + pdf
    env.Clean(built, Dir("_build"))
    env.Alias(name, built)
    env.Default(built)
    return built


env.AddMethod(Step)
env.AddMethod(Data)
env.AddMethod(Scan)
env.AddMethod(Report)

for sconscript in sorted(Path("examples").glob("*/SConscript")):
    env.SConscript(sconscript.as_posix(), exports="env")
