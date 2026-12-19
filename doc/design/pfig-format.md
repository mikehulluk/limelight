# The `.pfig` figure package format: moved

The format of a figure package (`.pfig`, a zip, and `.pfigf`, a folder) is
specified and implemented by the `pfig` package in the lightspeed
repository:

- the specification: `lightspeed/pfig/doc/pfig-format.md` (version 3; a
  document is headed `"pfig": 3, "kind": "figurePackage"`);
- the code: `lightspeed/pfig/src/pfig/` (the model, the codec, the checks
  against the data, and package read and write);
- examples: `lightspeed/pfig/examples/`.

limelight depends on `pfig` (a path source in `pyproject.toml`) and reads
and writes figure packages only through it; [`figures-core.md`](figures-core.md)
says how limelight's code meets it. Section references in limelight's code
and tests (`pfig-format.md, 8.3`) are to pfig's copy.
