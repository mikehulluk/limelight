# Cover, contents and footer

A report can open with a cover, a table of contents and a table of figures, in
the viewer and in the PDF. They are made from what the project already says, not
written into the story, so the story's Markdown stays the story.

```python
LimelightProject(
    title="Battery discharge check",
    subtitle="Seven day logger sample",
    authors=["A. Author"],
    front_matter=FrontMatter(
        cover_page=True,
        table_of_contents=True,
        table_of_figures=True,
        cover_label="Technical report",
        cover_date="June 2026",
    ),
)
```

Each page is off unless asked for, and a report with no `front_matter` looks as
it did before, in both.

## In the manifest

`Project` has `frontMatter : Optional Limelight.FrontMatter`:

| Field | Meaning |
| --- | --- |
| `coverPage`, `tableOfContents`, `tableOfFigures` | whether each page is shown |
| `coverLabel` | a line above the title, set in capitals |
| `coverDate` | a line below the authors, as written |

The title, subtitle and authors are the project's own. `coverDate` is text
rather than a date, since a cover may say "June 2026" or "Draft, week 23".

A figure's `listCaption`, or `{list_caption="..."}` on a story image, is what the
table of figures says in place of a long caption. Without one it is the caption,
and without that the figure's title.

## In the PDF

- The pages come in the order cover, contents, figures. Each is the story's page
  size; a continuous story, which has no page height, gets A4's. The cover's text
  is placed by shares of the page, so it suits any size.
- The contents are Typst's outline, three heading levels deep. The table of
  figures has the viewer's lines; Typst gives only each one's page, from a
  marker first inside the figure's block, so a table that runs over pages is
  listed where it starts. Each line links to its figure. A figure shown twice is
  listed once, where it first appears.
- A story with no headings has no contents page, and one with no figures no
  table of figures, here as in the viewer.
- The cover carries the title, so the story is not given a second one.
- With any of the three on, the story's pages have a footer: a rule, the
  project's title and the page number. Numbering starts at 1 on the story's first
  page, and the pages before it have no number and no footer.

## In the viewer

The same pages are panels above the story, each at least a page high, in the
story's column. They zoom with it. Lines in the two lists scroll to what they
name. The viewer does not divide a story into pages, so its lists have no page
numbers, and there is no footer.

## SVG images

A story image may be an SVG. It is refused if it holds script or refers to
anything outside itself. Typst then draws it to a PNG, a pixel to a CSS pixel,
which the viewer shows; the PNG is cached by the source's digest, the width, the
Typst version and the converter's version. The SVG itself ships beside the PNG,
and the PDF export, checking it again, has Typst place it. Both are in the
package and fingerprinted in the manifest. Typst both draws and places it, so
the two agree on its size.

## Not done

- No header, and nothing in the footer can be changed.
- The cover's layout and colours are fixed; it cannot hold an image.
