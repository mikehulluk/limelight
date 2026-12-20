# Limelight

Limelight is a portable package format for data-driven figures and analysis
stories, and a desktop app for reading them.

A Limelight package is an archive named `.limelight`, or a folder with the
same layout named `.llf`, holding a `project.json` manifest alongside the datasets it
describes, the figure specs drawn from them, and a story that walks a reader
through the analysis. The app opens either form, validates the manifest,
resolves the data, renders the figures, and follows the story.

Packages are meant to be produced by libraries and tools rather than by hand:
the `limelight` package is the Python library for writing them (see
[Write a report](#write-a-report)), and `limelight.reader` opens them
without the app.

## Installing

```bash
pip install "limelight-app[gui]"    # the desktop app, the CLI and the library
pip install limelight-app           # the library and CLI only: no Qt
```

The distribution is `limelight-app` (PyPI would not allow plain `limelight`),
but the package imports as `limelight` and the commands are named as below.
The `gui` extra is Qt (PySide6), which only the desktop app and `LL pdf`
need, and Typst, which `LL pdf` sets the story's PDF with; a program that
only builds or reads packages leaves it out.

A package's manifest, `project.json`, is JSON designed as pfig's and
seriessource's documents are: headed `"limelight": 1`, closed, strictly
read, every refusal naming its place. `doc/design/project-format.md` is its
specification; `limelight.manifest` its model.

Native installers for Windows, macOS and Linux are built by `packaging/`;
see `packaging/README.md`.

## Write a report

A report is a `LimelightProject`: datasets, figures, a story in Markdown that
places them, and settings. A figure drawn with matplotlib is captured as it
is drawn (`mpl_subplots`, pfig.mpl's), and the story places it by its id:

```python
import numpy as np

from limelight import LimelightProject, mpl_subplots

t = np.linspace(0.0, 2.0, 200)
fig, ax = mpl_subplots()
ax.plot(t, np.sin(2 * np.pi * t), label="sin")
ax.set_xlabel("Time (s)")
ax.set_ylabel("Signal")
fig.configure(id="wave", title="A wave", caption="Two periods of a sine.")

project = LimelightProject(title="A minimal report", authors=["Me"])
project.add_figure(fig)
project.set_story_markdown("# A wave\n\nIt goes up and down.\n\n@figure(wave)\n")
project.write("minimal.limelight")
```

The figure's data travels with it, and `write` refuses a project a reader
would refuse (a story placing a figure there is not, say) before writing
anything. Then:

```bash
LL minimal.limelight            # read it in the app
LL verify minimal.limelight     # check it as the app does
LL pdf minimal.limelight        # set its story as minimal.pdf
```

A figure can also be built in Python from pfig's model (`Figure` and
`Panel`), with views (`fig.view("id").xlim(...)`) and controls
(`ControlParameter`); `examples/example00_simple_physicalmeasurements/` is
a report written that way in one script. Data a figure shares with others is
a dataset (`csv_dataset`, `hdf_dataset`, see [Datasets](#datasets)).

## Using it

```bash
LL example.limelight            # open a package in the desktop app
LL summary example.limelight    # print a summary of a package
LL verify example.limelight     # validate one or more packages
LL pdf example.limelight        # render a package's story to PDF
LL meta example.limelight       # print a package's metadata as JSON
```

`limelight-gui` opens the app too, without a console window on Windows.

On a Linux desktop, `LL desktop-entry` gives a pip or uv install what the
native installers have: an entry in the applications menu, a taskbar icon,
and `.limelight` files that open with Limelight. `LL desktop-entry --remove`
takes it away again.

Each folder in `examples/` is a sample report. `example00` is the smallest,
written in one step; the others are built a step at a time (see [Building a
report with SCons](#building-a-report-with-scons)), and
`examples/example40_incremental/` is the one to read for that. `uv run scons
-j8` builds every example into `_build/examples/`, each as a `.limelight`
bundle and a proof PDF; `uv run scons -j8 example01-lotka-volterra` builds
one.

## Building a report with SCons

A report whose data and figures take a while to make is built a step at a
time: a data step writes its datasets once, a step per figure writes a
figure package, and the report step gathers them. SCons runs each step when
what it reads has changed, comparing contents, so changing one figure's
script redraws that figure and rewrites the report, and nothing else.
`limelight.scons` gives an SCons environment the steps:

```py
# SConstruct
import os

import limelight.scons

env = Environment(ENV=dict(os.environ))
limelight.scons.generate(env, out="#_build")
env.SConscript("report/SConscript", exports="env")
```

```py
# report/SConscript
Import("env")
data = env.Data("build_data.py", ["readings"], ["raw/readings.csv"])
trace = env.Step("build_figure_trace.py", "_build/figures/trace.pfig", [data["readings"]])
env.Report("my-report", [data["readings"], trace])
```

`env.Data` writes `_build/data/<id>.ssrec` for each dataset named,
`env.Step` runs a script for the targets given, and `env.Report` runs
`build_report.py` for `<out>/my-report.limelight`, then proofs it with `LL
pdf`. Each step is a script given the path to write; `limelight.build.step`
moves to the script's folder and returns that path:

```py
# report/build_figure_trace.py
from limelight import mpl_subplots, read_dataset
from limelight.build import step

out = step(__file__)
readings = read_dataset("_build/data/readings.ssrec")
fig, ax = mpl_subplots()
ax.series(readings, "temperature")
fig.configure(id="trace", title="Temperature")
fig.write_pfig(out)
```

and the report adds what the other steps made:

```py
# report/build_report.py
from limelight import LimelightProject
from limelight.build import step

out = step(__file__)
project = LimelightProject(title="Readings", authors=["Me"])
project.add_dataset("_build/data/readings.ssrec")
project.add_figure_package("_build/figures/trace.pfig")
project.set_story_markdown_file("story.md")
project.write(out)
```

A figure package refers to the datasets it plots by id and digest, so the
data is held once, by the report. Every step also depends on the installed
limelight, seriessource, pfig and lightspeed, so upgrading one rebuilds
everything. `doc/design/incremental-building.md` is the design, and
`doc/design/capturing-figure-best-practices.md` how to write a figure's
script.

## Datasets

A package's data is seriessource recordings (seriessource is in the lightspeed repository):
each dataset is `datasets/<id>.ssrec` with its files beside it, and the
manifest lists their paths (`"datasets": ["datasets/<id>.ssrec", ...]`).
`csv_dataset` and `hdf_dataset` make one (`csv_dataset` writes its CSV with
`seriessource.RecordingWriter`); `project.add_dataset` also takes a
`seriessource.RecordingSpec`. Every array has block checks, so a package can
be moved, extracted or bundled without its data being taken on trust.

A `.limelight` zip holds every file its datasets name. A `.llf` folder may
name a build's files where they are (an HDF5 file the script wrote, say),
read with `confine="checked"`: nothing outside it is read unless its blocks
match. `LL bundle name.llf` copies those files in - each only up to the
extent its dataset checks - and writes `name.limelight`.

A dataset another build step uses is saved with `write_dataset(dataset,
"_build/data/name.ssrec")` and read with `read_dataset(path)`; a figure that
plots its columns refers to it, and the report adds it.

## Data on the web

A large HDF5 file need not travel inside its package. Given a `url`,
`hdf_dataset` leaves the file out and records the URL with the file's
SHA-256 and size in bytes instead (downloading and reading are
seriessource's):

```python
from limelight import hdf_column, hdf_dataset

project.add_dataset(hdf_dataset(
    id="recording",
    hdf5_path="recording.h5",  # checked against the columns, then left out
    columns=[hdf_column("voltage", "/v")],
    url="https://data.example.org/recording.h5",
))
```

The file at the URL must be byte for byte that local copy: a download is kept
only if its digest and size match. Only `https://` URLs are accepted. Without
`hdf5_path`, give `sha256=` and `size_bytes=`; the file is downloaded once to
be checked.

The app shows the window first, then asks before anything leaves the machine:
one row per host, with its files and sizes. The decision can be remembered
for that exact host (never its subdomains), as Allowed or Blocked, in
seriessource's `hosts.json` (shared with every program using seriessource);
File › Settings lists those hosts, and Blocked wins. A bar in the window says where
the data comes from for as long as the package is open. A file that isn't
downloaded leaves the figures and tables drawn from it saying so; reloading
asks again. Downloads are kept by digest in seriessource's download folder
(`$SERIESSOURCE_DOWNLOADS`, else the user's cache folder), so each file is
fetched once; Settings can delete them.

Private data needs no secret in the URL: a host that answers `401` with a
Bearer challenge (RFC 6750 / RFC 9728) is signed in to with the device flow
(RFC 8628) - Limelight shows a code and opens the site's page to type it in.
The sign-in server must be on the data's own registrable domain, and a token
goes only to the resource it was issued for. A sign-in can be remembered in
the OS keychain; without one it lasts until Limelight quits.

`LL verify` and `LL pdf` download only from Allowed hosts, or from any host
that isn't Blocked with `--allow-downloads`; `verify` reports a file it didn't
download as `UNCHECKED`. They use sign-ins made with `LL login <url>` (kept in
the keychain; `LL logout <resource>` revokes it), or, in CI, one token given
by seriessource's `SERIESSOURCE_BEARER_TOKEN` for the resource
`SERIESSOURCE_BEARER_RESOURCE`. A dataset's signatures are over its
seriessource `signing_digest()`, which covers its values through their block
checks, so they need no download.

## Sample status

An HDF5 dataset can say, sample by sample, why a value is or isn't there.
Each array names an integer status dataset beside its values (or a column of
a 2-D one), and the dataset declares what each code means:

```python
import seriessource as ss

project.add_dataset(hdf_dataset(
    id="channels",
    hdf5_path="recording.h5",
    status_codes=[
        ss.StatusCode(0, "valid", label="Valid"),
        ss.StatusCode(1, "absent", label="Bad read", marker="cross", color="#d62728"),
        ss.StatusCode(2, "skip", label="Not scheduled"),
        ss.StatusCode(3, "absent", label="Row gap", marker="none"),
    ],
    columns=[hdf_column(f"ch{j}", "/values", column=j, status="/status", status_column=j) for j in range(3)],
))
```

- `valid`: the sample is its value. A NaN is still drawn as missing.
- `skip`: no sample was expected, as with a channel read on every tenth tick.
  The line joins the samples either side, and nothing is marked.
- `absent`: a sample was expected and isn't there. The line breaks. Zoomed
  in, the gap gets the code's marker; zoomed out, a tick at the foot of the
  axes shows where. The label names it in the legend and in table cells.

Status decides: a value under a code that isn't `valid` is ignored. One table
of codes serves a whole dataset; a file whose status datasets give a code
different meanings is declared as two datasets over the same file. A code
the table doesn't declare fails when it is read, and so `LL verify`.

## Type

A document says how every kind of its text is set - body, headings, code,
captions, figure titles, axis and tick labels, legends, annotations, table
text - in the `typography` block of its story: a stack of fonts, a size in
points, a weight and a slant for each, so the document reads the same on
every machine, on screen and in its PDF. The block also sets two of the
figures' distances, in points: `axisLabelPadPt` between an axis and its
label and `figureTitlePadPt` between the axes and the title. Maths is set in
its own face, `mathsFont` - `new-computer-modern` (the default) or `fira`, a
sans-serif - at `mathsScale` times the size of the text around it; both
faces ship with Limelight, for the screen and the PDF, so a document's maths
is set the same way on every machine, with or without a network. The writer
fills the block in; `Typography` and `TextStyle` change it. File › Document
Information shows what a document is set in, and which face each style
really gets on this machine.

### Syntax styles

A tool that writes a document can label the names and words in its maths and
code, and the document says how each kind is set: the `syntax` list in its
typography gives a colour, a weight and a slant to a style name. Names are
dotted, general to particular, and are the labelling tool's own - LSP
semantic token types (`variable`, `function`, `variable.readonly`), TextMate
scopes (`keyword.control`), Pygments token types (`name.builtin`) - plus any
of its own, such as `symbol.velocity` for one name in particular. A label is
a list of names, general to particular; each name also stands for its dotted
prefixes, and each property comes from the last name in that order that sets
it, so `variable symbol.velocity` takes the variables' style unless
`symbol.velocity` sets its own. A label with no style is set plain.

Tokens are labelled in three places:

- in maths, `\llrole{variable symbol.velocity}{v}`;
- on inline code, `` `velocity`{role="variable symbol.velocity"} ``;
- in a code block, by a file of tokens beside the story, so the code stays as
  written. The fence names it after the code's language,
  ```` ```python {tokens=listing} ````, and the file,
  `story/code/listing.json`, is `{"tokens": [[line, start, length, label],
  ...]}`, lines and columns from 0 in Unicode code points. It is declared in
  the manifest's `codeTokens` list; `project.add_code_tokens` writes both,
  and any lexer can make them - `examples/example02_signal_filters/`
  uses Python's own `tokenize`. A fence without tokens is set plain on
  screen; in the PDF Typst highlights it by its language.

A reader can override any style by name in the `syntax` object of their
`limelight-setting.json` (in the user's config folder,
`~/.config/limelight/` or `%APPDATA%\limelight\`), for instance `{"syntax": {"keyword": {"colour":
"#d73a49", "weight": 700}}}`; File › Document Information lists every style
and where each property came from.

Fonts are declared in the manifest's `fonts` list. Limelight ships Ubuntu,
Ubuntu Mono, Noto Sans, and matplotlib's DejaVu Sans and DejaVu Sans Mono,
so a document that names only those (the default: Ubuntu, falling back to
Noto Sans) needs nothing installed. A `system` font is used where the
reader's machine has it and skipped where it does not, so it goes first in a
stack, never last. A `bundled` font travels in the package, one static file
per weight with its licence beside it (`project.add_bundled_font`); most
open licences allow this and ask for exactly that, while a font that came
with an operating system usually may not be redistributed. The fonts
Limelight ships are under the Ubuntu Font Licence and the SIL Open Font
Licence, in `src/limelight/fonts/` with their licence texts.

## Developing

```bash
uv sync --all-extras --all-groups
uv run pytest
```

The library's modules: `project` (`LimelightProject`), `builders` (`Figure`,
`Panel`, `FigureContext`), `assets` (the story's images, bundled fonts),
`datasets`, `manifest` (the model of `project.json`), `checks` (what writing
and reading refuse), `reader`, `runtime` (a package opened for reading,
without Qt), `pdf_export` and `cli`; the desktop app is `limelight.qt`.
