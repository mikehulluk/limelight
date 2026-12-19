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
# proofs as _build/examples/<name>.pdf. The steps are limelight's own
# (limelight.scons), which a report in another repository uses the same way.

import os
from pathlib import Path

import limelight.scons

# The scripts run with this environment, so they find matplotlib's and Qt's settings.
env = Environment(ENV=dict(os.environ))
limelight.scons.generate(env, out="#_build/examples")
# A step per core unless -j says otherwise: the steps are separate processes.
SetOption("num_jobs", os.cpu_count() or 1)

for sconscript in sorted(Path("examples").glob("*/SConscript")):
    env.SConscript(sconscript.as_posix(), exports="env")
