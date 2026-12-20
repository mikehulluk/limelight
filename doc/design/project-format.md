# The project format, version 1

Status: **built** (2026-12-19), in `src/limelight/manifest.py`. It
describes what a Limelight project package holds, and its manifest,
`project.json`, field by field. It replaces the Dhall language reference
(`language-reference/limelight-v1*.dhall`, deleted) as the description of a
project. A package made by an older Limelight, whose manifest was
`project.dhall`, is refused: "it was made by an older Limelight; rebuild it
with this one". Nothing reads it.

The manifest is designed as pfig's documents
(`lightspeed/pfig/doc/pfig-format.md`) and seriessource's
(`lightspeed/doc/seriessource.md` 4.1) are, so the three read alike.

## 1. Rules for every JSON object

- **Tagged.** An object that is one of several kinds has `"kind"`
  (`{"kind": "builtin"}`). No object is recognised by which fields it has.
- **camelCase** field names. A field's name is its Python name in the model
  (`limelight.manifest`) in camelCase: `margin_lr_mm` is `marginLrMm`. The
  one exception is a signature's `publicKey` and `signature`, which keep the
  names a recording's `.ssrec` gives them (`public_key_b64`, `signature_b64`
  in Python).
- **Closed.** Every object has exactly the fields listed here for it. An
  unknown field is refused, at every level.
- **Optional means absent.** A field marked optional below is left out when
  it is not set; `null` is never a value, and a field holding `null` is
  refused. Every other field is required and always written, even when it
  holds the default or is an empty list.
- **Strict text.** The manifest is read by `ss.read_json`, which refuses
  text that is not UTF-8, a byte order mark, a key given twice, `null`,
  `NaN` and the infinities, and an integer beyond ±(2^53 − 1).
- **Numbers.** A "number" is any finite JSON number; an "integer" a JSON
  integer. Lengths are in millimetres (`…Mm`) or points (`…Pt`).
- **Paths** name files inside the package: relative, written with `/`, with
  no empty, `.` or `..` part. No two of the manifest's paths name one file.
- **Errors** name the place of what is wrong as a JSON path from the
  document, as pfig's do: `story.typography.body.weight: 950 is not a
  weight between 100 and 900`. They are `limelight.manifest.ManifestError`,
  a `LimelightError`, with `.path` and `.text`.

## 2. The package

A project comes as a zip (`.limelight`, always self-contained) or a folder
(`.llf`, which may name a build's data files where they are). Both hold:

| Entry | Holds |
|---|---|
| `project.json` | the manifest (section 3) |
| `datasets/<id>.ssrec` | each dataset, a seriessource recording, with its files beside it |
| `figures/<id>.json` | each figure, a pfig document (a `.pfig`'s `spec.json`) |
| `maps/<name>.geojson` | the GeoJSON files the figures' maps draw |
| `story/index.md` | the story, Markdown |
| `story/code/<id>.json` | a labelled code block's tokens |
| `assets/images/…` | the story's images (and an SVG one's SVG) |
| `assets/fonts/<id>/…` | a bundled font's files and licence |

## 3. The manifest

```json
{
  "assets": [],
  "authors": ["Limelight examples"],
  "codeTokens": [],
  "created": "2026-08-05",
  "datasets": ["datasets/daily-summary.ssrec"],
  "documentVersion": "0.1",
  "figures": ["figures/voltage-over-time.json"],
  "fonts": [
    {"family": "Ubuntu", "id": "ubuntu", "source": {"kind": "builtin"}},
    {"family": "Noto Sans", "id": "noto-sans", "source": {"kind": "builtin"}}
  ],
  "kind": "project",
  "limelight": 1,
  "metadata": [{"name": "pipeline", "type": "version", "value": "1.4.0"}],
  "story": {
    "documentPath": "story/index.md",
    "page": {"heightMm": 297, "marginLrMm": 10, "marginTbMm": 15, "widthMm": 210},
    "signatures": [],
    "spacing": {"blockGapMm": 3, "figureGapMm": 4.5, "headingGapAfterMm": 2, "headingGapBeforeMm": 5},
    "typography": {
      "lineHeight": 1.5, "axisLabelPadPt": 4, "figureTitlePadPt": 6,
      "mathsScale": 1, "mathsFont": "new-computer-modern", "syntax": [],
      "body": {"fonts": ["ubuntu", "noto-sans"], "italic": false, "sizePt": 10.5, "weight": 400},
      "…": "one text style for each of the 17 kinds of text (3.7)"
    }
  },
  "title": "Battery discharge check"
}
```

| Field | Type | Required | Rule |
|---|---|---|---|
| `limelight` | integer | yes | the format version, `1`. Any other is refused before anything else is read: "made by another version of Limelight; rebuild the package" |
| `kind` | `"project"` | yes | |
| `title` | text | yes | |
| `subtitle`, `description` | text | optional | |
| `authors` | list of text | yes, may be empty | |
| `created`, `updated` | text | optional | shown as written |
| `documentVersion` | text | optional | the version of the document (`LL pdf --rolling-build` names its PDF with it) |
| `frontMatter` | front matter (3.1) | optional | none: no cover and no contents |
| `metadata` | list of metadata (3.2) | yes, may be empty | each name once |
| `datasets` | list of paths | yes, may be empty | each `datasets/<id>.ssrec`, a seriessource recording, loaded confined; two with one `id` are refused |
| `figures` | list of paths | yes, may be empty | each `figures/<id>.json`, a pfig document read by `pfig.loads` and checked against the datasets by `pfig.check`; across figures, a view id and a parameter id each name one thing |
| `assets` | list of images (3.3) | yes, may be empty | each id once |
| `codeTokens` | list of code tokens (3.4) | yes, may be empty | each id once |
| `fonts` | list of fonts (3.5) | yes, may be empty | each id once |
| `story` | story (3.6) | yes | |

### 3.1 Front matter

The pages before the story, in the viewer and the PDF.

| Field | Type | Required | Rule |
|---|---|---|---|
| `coverPage`, `tableOfContents`, `tableOfFigures` | boolean | yes | each shown when true |
| `coverLabel` | text | optional | a line above the title, set in capitals |
| `coverDate` | text | optional | a line below the authors, as written |

### 3.2 Metadata

A named fact the author attaches to the package; `LL meta` prints them as
typed JSON.

| Field | Type | Required | Rule |
|---|---|---|---|
| `name` | text | yes | not blank |
| `type` | `"int"`, `"float"`, `"datetime"`, `"string"` or `"version"` | yes | |
| `value` | text | yes | reads as `type` says: a `datetime` is ISO 8601, a `version` semantic versioning |

### 3.3 Images

A story image, converted for the reader (PNG or JPEG) when the package was
written. An image standing alone in its paragraph is a figure, numbered from
the story; no number is stored.

| Field | Type | Required | Rule |
|---|---|---|---|
| `id` | text | yes | what a cross-reference names |
| `path` | path | yes | the image in the package |
| `format` | `"png"` or `"jpeg"` | yes | |
| `displayWidth` | `{"kind": "mm", "value": > 0}` or `{"kind": "percent", "value": 0 < v ≤ 100}` | optional | pfig's widths; how wide to draw it when the story does not say. None: its natural size, capped to the column |
| `svgPath` | path ending `.svg` | optional | the SVG it was drawn from, which the PDF places; checked for script and outside references when written and when placed |

### 3.4 Code tokens

A labelled code block's tokens, in a file of their own so the story's code
stays as written: the fence names them by id (```` ```python {tokens=listing} ````).

| Field | Type | Required | Rule |
|---|---|---|---|
| `id` | text | yes | |
| `path` | path | yes | a JSON file `{"tokens": [[line, start, length, label], ...]}` |

### 3.5 Fonts

A font the text can be set in, named by `id` in a text style's stack.
`family` is the face's name as its files declare it.

| Field | Type | Required | Rule |
|---|---|---|---|
| `id` | text | yes | |
| `family` | text | yes | for a builtin font, one Limelight ships: Ubuntu, Ubuntu Mono, Noto Sans, DejaVu Sans, DejaVu Sans Mono |
| `source` | a source, below | yes | |

The sources, by `kind`:

- `{"kind": "builtin"}`: a face Limelight ships, on every machine.
- `{"kind": "system"}`: whatever the reader's system has under `family`,
  and nothing if it has none; it may not end a stack.
- `{"kind": "bundled", "faces": [...], "licence": path}`: files the package
  carries, at least one, with the licence they came under. A face is
  `{"path": path, "sha256Prefix8": 8 lowercase hex digits, "weight":
  100–900, "italic": boolean}`, one static file each; `LL verify` checks
  each file's fingerprint and that it is not a variable font.

### 3.6 The story

| Field | Type | Required | Rule |
|---|---|---|---|
| `documentPath` | path | yes | the Markdown document (the writer's is `story/index.md`) |
| `page` | page | yes | see below |
| `spacing` | spacing | yes | see below |
| `typography` | typography (3.7) | yes | |
| `signatures` | list of signatures | yes, may be empty | over the document's SHA-256 |

**Page.** The whole page in millimetres, with the margins inside it: A4 is
`{"widthMm": 210, "heightMm": 297, "marginLrMm": 15, "marginTbMm": 15}`, a
text column of 180mm. `widthMm` and `heightMm` (numbers > 0) are optional:
with no width the document fills whatever it is shown in; with no height it
runs as one page as long as its content. `marginLrMm` and `marginTbMm`
(numbers) are required.

**Spacing.** The column's rhythm, each the whole distance between two
blocks, in millimetres: `blockGapMm` between blocks of prose, `figureGapMm`
above a figure (a view or a story image), `headingGapBeforeMm` and
`headingGapAfterMm` either side of a heading, all required; and
`figureGapAfterMm` below a figure, optional (none: `figureGapMm`).

**Signatures.** `{"signer": text, "algorithm": "ed25519", "publicKey":
base64, "signature": base64, "signedDigest": hex, "signedAt"?: text}`, the
shape a recording's `.ssrec` gives its own.

### 3.7 Typography

Every kind of text, each set in full.

| Field | Type | Required | Rule |
|---|---|---|---|
| `lineHeight` | number > 0 | yes | the body's line spacing, a multiple of its size |
| `axisLabelPadPt`, `figureTitlePadPt` | number | yes | points between an axis's ticks and its label, and between the axes and the title |
| `mathsScale` | number > 0 | yes | maths at this multiple of the text around it |
| `mathsFont` | `"new-computer-modern"` or `"fira"` | yes | |
| `syntax` | list of syntax styles | yes, may be empty | each name once |
| `body`, `heading1`, `heading2`, `heading3`, `code`, `caption`, `captionLabel`, `figureTitle`, `axisLabel`, `tickLabel`, `legend`, `annotation`, `badge`, `tableHeading`, `tableHeader`, `tableCell`, `tableNote` | text style | yes | |

A **text style** is `{"fonts": [font id, ...], "sizePt": number > 0,
"weight": 100–900, "italic": boolean}`. `fonts` is a stack tried in order;
every id is one of the manifest's fonts, and the last a builtin or bundled
one, so the stack always has a face.

A **syntax style** sets how a kind of name in the story's maths and code is
set: `{"name": dotted words, general to particular ("variable.readonly"),
"colour"?: "#rrggbb", "weight"?: 100–900, "italic"?: boolean}`. A property
left out is left to a more general name. A reader's `limelight-setting.json`
can override any style by name.

## 4. Reading and writing

- **Reading** is `LimelightPackage.manifest()`, which reads `project.json`
  once with `limelight.manifest.loads`: the header first, then every object
  by the model's annotations (closed, typed, `kind`s), then every rule the
  manifest alone can break (ids once, paths inside the package and named
  once, values in range, fonts and the typography naming them). The result
  is the typed model, `limelight.manifest.Manifest`, which every renderer
  reads. `checked()` then loads the datasets and checks the figures against
  them (`semantic.check_figures`).
- **Writing** is `LimelightProject.write`, which builds the model
  (`LimelightProject.manifest()`) and writes `manifest.dumps(manifest)`:
  the same rules checked first, then keys sorted, two-space indent, UTF-8
  as it is (not escaped), a whole number written as one (`15`, not `15.0`)
  and a final newline. The same project is always the same bytes. The
  package takes the target's place only once written whole
  (`package_io.replacing`).
- A program writing a package without the writer builds the model and
  writes it with `manifest.dumps`, as
  `tests/test_package_written_by_hand.py` does.

## 5. Decisions

1. **The header is `"limelight": 1` with `"kind": "project"`.** pfig heads
   its documents `"pfig": 3`, seriessource `"seriessource": 1`, each with a
   `kind`: the format's name as the key and an integer version is the
   simplest form that says which format and which version before anything
   else is read, and reads alike across the three. The version starts at 1:
   this is the first JSON form, and the Dhall `limelightVersion: "1.0"`
   text is gone with Dhall.
2. **The project's fields are the document's own.** Dhall's `project`
   record (title, authors and the rest) is flattened into the top level:
   the document is the project, so a `project` inside a `"kind":
   "project"` said it twice.
3. **A page's absent width or height is its unmeasured form.** Dhall's
   `PageWidth.viewport` and `PageHeight.continuous` become an absent
   `widthMm` and `heightMm`: the optional-means-absent rule already says
   "no measurement", and it is what the model's `None` means.
4. **No story format field.** Dhall's `format = markdown` had one value; a
   story is Markdown.
5. **An image's width is pfig's.** `displayWidth` is the same object as a
   figure's `size.width` (`{"kind": "mm"}` or `{"kind": "percent"}`), not a
   record of a value and a unit.
6. **A package written by hand builds its manifest in Python**
   (`tests/test_package_written_by_hand.py`), from the model, rather
   than holding it as JSON text: shorter (the typography is the default's,
   not seventeen styles spelled out), and it cannot drift from the format.
