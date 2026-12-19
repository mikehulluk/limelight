"""Build every example and check the package it produces still validates.

The examples are the only place several manifest shapes are exercised end to
end, and example00 writes its `project.dhall` by hand rather than through
`LimelightProject`, so it is the one package that does not follow the writer when
the schema moves. Both times the schema has gained a required field, that
example silently stopped typechecking.
"""

from __future__ import annotations

import os
import re
import subprocess
import sys
from pathlib import Path

import pytest

from limelight.app import LimelightRuntime
from limelight.reader import open_limelight
from limelight.semantic import validate_manifest_semantics

REPO_ROOT = Path(__file__).resolve().parents[1]
EXAMPLES_DIR = REPO_ROOT / "examples"
OUT = REPO_ROOT / "_build" / "examples"

# example30 needs a 400 MB HDF5 source it generates on first run. Building it
# inside a test would be antisocial, so it runs only where that file already
# exists.
LARGE_SOURCE = EXAMPLES_DIR / "example30_largedataset" / "_generated" / "bigseries.h5"
NEEDS_LARGE_SOURCE = {"example30-largedataset"}


def _example_names() -> list[str]:
    """Each example's name, as its SConscript gives it to `env.Report`."""
    names = []
    for sconscript in sorted(EXAMPLES_DIR.glob("*/SConscript")):
        match = re.search(r'env\.Report\(\s*"([^"]+)"', sconscript.read_text(encoding="utf-8"))
        assert match, f"{sconscript} has no env.Report(...)"
        names.append(match.group(1))
    return names


@pytest.mark.parametrize("name", _example_names())
def test_example_builds_and_validates(name: str) -> None:
    if name in NEEDS_LARGE_SOURCE and not LARGE_SOURCE.exists():
        pytest.skip(f"{LARGE_SOURCE.name} has not been generated on this machine")

    # SCons rebuilds what changed, the library included, so an up-to-date
    # bundle is one this checkout would build.
    bundle = OUT / f"{name}.limelight"
    result = subprocess.run(
        [sys.executable, "-m", "SCons", "-Q", f"-j{os.cpu_count() or 1}", str(bundle.relative_to(REPO_ROOT))],
        capture_output=True,
        text=True,
        cwd=REPO_ROOT,
    )
    assert result.returncode == 0, f"{name} failed:\n{result.stdout[-4000:]}\n{result.stderr[-4000:]}"
    assert bundle.exists(), f"{name} built no {bundle.name}"

    # Evaluating the manifest catches a package whose Dhall no longer resolves;
    # the other two are what the application does before it shows anything,
    # and between them they read most of the manifest.
    with open_limelight(bundle) as package:
        manifest = package.manifest_json()
        validate_manifest_semantics(manifest, package.datasets(), package.figures())
        LimelightRuntime(package, manifest)
