# Build every example, a step at a time, into one folder:
#
#     uv run scons                                   # every example's bundle and proof PDF, a step per core
#     uv run scons example01-lotka-volterra          # one example (-j1 for one step at a time)
#     uv run scons -c                                # remove what was built
#
# Each example is a folder under examples/ with an SConscript listing its
# steps: a data step writing dataset packages, a step per figure writing a
# figure package, and a report step writing the example's bundle,
# _build/examples/<name>.limelight, which a last step proofs as
# _build/examples/<name>.pdf.
#
# SCons compares contents, not times: a step whose output comes out the same
# bytes as before does not rebuild what uses it. Every step also depends on
# the library's source, so changing Limelight rebuilds the examples.

import os
import sys
from pathlib import Path

# The scripts run with this Python, which is the one uv runs SCons with, and
# with this environment, so they find matplotlib's and Qt's settings.
env = Environment(ENV=dict(os.environ), PYTHON=sys.executable)
# Which path the Python was started by (python, python3, ...) is not part of
# what a step does, so it is left out of the step's signature: $( ... $).
env["RUN"] = "$( $PYTHON $)"
# A file is hashed again only when its time changes: example 30's source is 400 MB.
env.Decider("content-timestamp")
# A step per core unless -j says otherwise: the steps are separate processes.
SetOption("num_jobs", os.cpu_count() or 1)

OUT = Dir("#_build/examples")
LIBRARY = [
    File(f"#{path.as_posix()}")
    for path in sorted(Path("src/limelight").rglob("*"))
    if path.is_file() and "__pycache__" not in path.parts
]


def Step(env, script, targets, sources=(), args=""):
    """Run `script` (from its example's folder) to make `targets` from `sources`."""
    return env.Command(targets, [script, *sources, *LIBRARY], f"$RUN ${{SOURCES[0]}} {args}".rstrip())


def Report(env, name, sources=()):
    """The example's report step, writing its bundle, and the bundle's proof PDF.

    `build_report.py` is given the bundle's path. `scons <name>` builds both.
    """
    bundle = env.Step("build_report.py", OUT.File(f"{name}.limelight"), sources, args="${TARGET.abspath}")
    pdf = env.Command(OUT.File(f"{name}.pdf"), [bundle, *LIBRARY], "$RUN -m limelight.cli pdf ${SOURCES[0]}")
    built = bundle + pdf
    env.Alias(name, built)
    env.Default(built)
    return built


env.AddMethod(Step)
env.AddMethod(Report)

for sconscript in sorted(Path("examples").glob("*/SConscript")):
    env.SConscript(sconscript.as_posix(), exports="env")
