from __future__ import annotations

import shutil
from pathlib import Path

import numpy as np
import seriessource as ss

from limelight.build import output_path
from limelight.bundle import bundle
from limelight.writer import LANGUAGE_REFERENCE_DIR


HERE = Path(__file__).resolve().parent

# The data, each dataset a seriessource recording: a CSV, and its spec beside
# it as an .ssrec, which the manifest names. The manifest is written by hand;
# a recording never is.
MEASUREMENTS = {
    "day": ["2026-08-01", "2026-08-01", "2026-08-02", "2026-08-02", "2026-08-03", "2026-08-03", "2026-08-04"],
    "voltage": [4.18, 4.16, 4.10, 4.08, 4.01, 3.98, 3.92],
    "temperature": [21.4, 21.7, 22.0, 22.2, 22.5, 22.8, 23.1],
}

DAILY_SUMMARY = {
    "day": ["2026-08-01", "2026-08-02", "2026-08-03", "2026-08-04"],
    "mean-voltage": [4.17, 4.09, 3.995, 3.92],
    "mean-temperature": [21.55, 22.10, 22.65, 23.10],
}

STORY_MARKDOWN = """# Overview

Measurements were collected once per minute over seven days.

@figure(figure-view-0)

# Daily data

The table below is the bundled daily aggregate used by the figure.
"""

PROJECT_DHALL_TEMPLATE = """-- Example Limelight v1 project manifest.
--
-- This is the `project.dhall` file for a folder-form Limelight package.

let Limelight = ./language-reference/limelight-v1.dhall

in    { limelightVersion = "1.0"
      , project =
        { title = "Battery discharge check"
        , subtitle = Some "Seven day Arduino logger sample"
        , description =
            Some
              "A small Limelight project showing raw voltage readings, a daily aggregate, and a guided story."
        , authors = [ "Limelight examples" ]
        , created = Some "2026-08-05"
        , updated = None Text
        , documentVersion = Some "0.1"
        , frontMatter = None Limelight.FrontMatter
        }
      , metadata =
        [ { name = "publishdate", type = Limelight.MetadataType.datetime, value = "2026-08-08T09:30:00+01:00" }
        , { name = "campaign", type = Limelight.MetadataType.string, value = "bench-discharge-2026" }
        , { name = "sensor-count", type = Limelight.MetadataType.int, value = "4" }
        , { name = "pipeline", type = Limelight.MetadataType.version, value = "1.4.0" }
        ]
      , controlParameters =
        [ { id = "sensor-site"
          , label = "Sensor site"
          , dataType =
              Limelight.ControlParameterDataType.discrete
                { options =
                  [ { value = "workbench", label = "Workbench" }
                  , { value = "window-sill", label = "Window sill" }
                  ]
                , default = Some "workbench"
                }
          }
        ]
      -- Each dataset is a seriessource recording, its spec an .ssrec beside
      -- its CSV, written by this example's build script.
      , datasets = [ "datasets/raw-measurements.ssrec", "datasets/daily-summary.ssrec" ]
      , figures =
        [ { id = "voltage-over-time"
          , title = "Mean voltage over time"
          , caption =
              Some
                "Daily averaging removes individual sensor jitter while preserving the discharge trend."
          , listCaption = None Limelight.DisplayText
          -- Drawn at two thirds of the column, a little squarer than the
          -- default; the size a figure is drawn at is the figure's to say.
          , size =
              Some
                { width = Some { value = 66.0, unit = Limelight.ImageWidthUnit.percent }
                , aspect = Some 0.7
                }
          , axesSpecs =
            [ { id = "voltage-plot"
              -- No frame: the panel is laid out by the renderer.
              , frame = None Limelight.Frame
              , heightRatio = None Double
              , legend = None Bool
              , title = None Text
              , caption = None Limelight.DisplayText
              , xAxis =
                { id = "day-axis"
                , label = Some "Day"
                , shareGroup = Some "time"
                , inverted = None Bool
                , dataType = Limelight.AxisDataType.timeSeries
                    { calendar = Some "CalendarDay" }
                }
              , yAxis =
                { id = "mean-voltage-axis"
                , label = Some "Mean voltage"
                , shareGroup = None Limelight.AxisGroupId
                , inverted = None Bool
                , dataType = Limelight.AxisDataType.continuous
                    { unit = Some "V", scale = Limelight.AxisScale.Linear }
                }
              , actions =
                [ Limelight.AxesAction.AxesActionAddData
                    ( Limelight.PlotArtist.line
                        { id = "mean-voltage-line"
                        , y = "daily-summary['mean-voltage']"
                        , label = Some "Mean voltage"
                        , alpha = None Double
                        , xOverride = None Text
                        , color = None Text
                        , linestyle = None Text
                        , linewidth = None Double
                        , drawStyle = None Limelight.DrawStyle
                        , marker = None Text
                        , missingMarker = None Limelight.MissingMarker
                        , fillColor = None Text
                        , fillAlpha = None Double
                        , fillBaseline = None Double
                        , visibleWhen = None Limelight.TextControlParameterMatch
                        }
                    )
                ]
              }
            ]
          , mapSpecs =
            [] : List Limelight.MapSpec
          , formSpecs =
            [ { id = "voltage-controls"
              , frame = None Limelight.Frame
              , title = None Text
              , caption = None Limelight.DisplayText
              , controls =
                [ Limelight.FormCtrlSpec.dropdown
                    { id = "sensor-site-control"
                    , controlParameter = "sensor-site"
                    , label = None Text
                    }
                ]
              }
            ]
          , tableViewSpecs =
            [] : List Limelight.TableViewSpec
          }
        ]
      , figureViews =
        [ { id = "figure-view-0"
          , ref = "voltage-over-time"
          , actions =
            [ { ref = "voltage-plot"
              , action =
                  Limelight.AxesAction.AxesActionSetLimits
                    ( Limelight.AxisLimit.AxisLimitXUtcTime
                        { xStart = "2026-08-01T00:00:00Z"
                        , xEnd = "2026-08-04T00:00:00Z"
                        }
                    )
              }
            , { ref = "voltage-plot"
              , action =
                  Limelight.AxesAction.AxesActionAddDecorator
                    ( Limelight.AxesDecorator.AxesDecoratorVSpan
                        { xLimit =
                            Limelight.AxisLimit.AxisLimitXUtcTime
                              { xStart = "2026-08-01T00:00:00Z"
                              , xEnd = "2026-08-04T00:00:00Z"
                              }
                        , floatingLabel = Some "Collection period"
                        , color = None Text
                        , alpha = None Double
                        , linewidth = None Double
                        }
                    )
              }
            ]
          }
        ]
      , assets = [] : List Limelight.ImageAsset
      , codeTokens = [] : List Limelight.CodeTokens
      -- The faces the text below names. `builtin` fonts ship with Limelight,
      -- so a reader has them whatever their machine has installed; the
      -- typography's stacks fall back from Ubuntu to Noto Sans where a glyph
      -- is missing.
      , fonts =
        [ { id = "ubuntu", family = "Ubuntu", source = Limelight.FontSource.builtin }
        , { id = "noto-sans", family = "Noto Sans", source = Limelight.FontSource.builtin }
        , { id = "ubuntu-mono", family = "Ubuntu Mono", source = Limelight.FontSource.builtin }
        , { id = "dejavu-sans-mono", family = "DejaVu Sans Mono", source = Limelight.FontSource.builtin }
        ]
      , story =
        { documentPath = "story/index.md"
        , format = Limelight.StoryFormat.markdown
        , page =
          { width = Limelight.PageWidth.millimetres 210.0
          , height = Limelight.PageHeight.millimetres 297.0
          , marginLR = 10.0
          , marginTB = 15.0
          }
        , spacing =
          { blockGap = 3.0
          , figureGap = 4.5
          , figureGapAfter = None Double
          , headingGapBefore = 5.0
          , headingGapAfter = 2.0
          }
        -- Every kind of text, set in full: the stack of fonts tried in order,
        -- the size in points, the weight and the slant, plus the figures'
        -- own distances in points. These are the defaults the writer would
        -- emit; a manifest written by hand says them itself.
        , typography =
          { lineHeight = 1.5
          , axisLabelPadPt = 4.0
          , figureTitlePadPt = 6.0
          , mathsScale = 1.0
          , mathsFont = "new-computer-modern"
          , syntax = [] : List Limelight.SyntaxStyle
          , body = { fonts = [ "ubuntu", "noto-sans" ], sizePt = 10.5, weight = 400, italic = False }
          , heading1 = { fonts = [ "ubuntu", "noto-sans" ], sizePt = 17.85, weight = 700, italic = False }
          , heading2 = { fonts = [ "ubuntu", "noto-sans" ], sizePt = 13.86, weight = 700, italic = False }
          , heading3 = { fonts = [ "ubuntu", "noto-sans" ], sizePt = 11.76, weight = 700, italic = False }
          , code = { fonts = [ "ubuntu-mono", "dejavu-sans-mono" ], sizePt = 9.66, weight = 400, italic = False }
          , caption = { fonts = [ "ubuntu", "noto-sans" ], sizePt = 9.03, weight = 400, italic = False }
          , captionLabel = { fonts = [ "ubuntu", "noto-sans" ], sizePt = 9.03, weight = 700, italic = False }
          , figureTitle = { fonts = [ "ubuntu", "noto-sans" ], sizePt = 10.5, weight = 700, italic = False }
          , axisLabel = { fonts = [ "ubuntu", "noto-sans" ], sizePt = 8.75, weight = 400, italic = False }
          , tickLabel = { fonts = [ "ubuntu", "noto-sans" ], sizePt = 8.75, weight = 400, italic = False }
          , legend = { fonts = [ "ubuntu", "noto-sans" ], sizePt = 8.75, weight = 400, italic = False }
          , annotation = { fonts = [ "ubuntu", "noto-sans" ], sizePt = 8.75, weight = 400, italic = False }
          , badge = { fonts = [ "ubuntu", "noto-sans" ], sizePt = 7.29, weight = 400, italic = False }
          , tableHeading = { fonts = [ "ubuntu", "noto-sans" ], sizePt = 9.75, weight = 700, italic = False }
          , tableHeader = { fonts = [ "ubuntu", "noto-sans" ], sizePt = 9.03, weight = 700, italic = False }
          , tableCell = { fonts = [ "ubuntu", "noto-sans" ], sizePt = 9.03, weight = 400, italic = False }
          , tableNote = { fonts = [ "ubuntu", "noto-sans" ], sizePt = 8.93, weight = 400, italic = False }
          }
        , signatures = [] : List Limelight.DocumentSignature
        }
      }
    : Limelight.Manifest
"""


def write_text(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8", newline="\n")


def write_recording(path: Path, *, id: str, title: str, x: str | None, columns: list[ss.Column],
                    values: dict[str, list[object]], provenance: dict[str, str] | None = None) -> None:
    """One dataset: its CSV, and the .ssrec that reads it, beside it."""
    with ss.RecordingWriter(path, id=id, title=title, provenance=provenance) as out:
        out.table(id, columns=columns, x=x)
        out.write(id, {
            name: np.array(column, dtype="datetime64[D]") if name == "day" else np.array(column, dtype=float)
            for name, column in values.items()
        })


def write_package(output: Path) -> Path:
    if output.exists():
        if output.is_file():
            output.unlink()
        elif output.suffix in (".llf", ".limelight"):
            shutil.rmtree(output)
        else:
            raise ValueError(f"Refusing to overwrite a folder that is not a package: {output}")

    output.mkdir(parents=True, exist_ok=True)
    datasets = output / "datasets"
    datasets.mkdir()
    write_recording(
        datasets / "raw-measurements.csv",
        id="raw-measurements",
        title="Raw measurements",
        x=None,
        columns=[
            ss.Column("day", "date", label="Day", description="Collection day"),
            ss.Column("voltage", "double", label="Voltage", unit="V", description="Measured battery voltage"),
            ss.Column("temperature", "double", label="Temperature", unit="C",
                      description="Ambient temperature near the logger"),
        ],
        values=MEASUREMENTS,
        provenance={"origin": "Synthetic sensor readings generated for this example.", "releaseDate": "2026-08-05"},
    )
    write_recording(
        datasets / "daily-summary.csv",
        id="daily-summary",
        title="Daily summary",
        # One row per day from 2026-08-01: the days are what the figure's
        # calendar axis draws against.
        x="day",
        columns=[
            ss.Column("day", "date", label="Day", description="Collection day"),
            ss.Column("mean-voltage", "double", label="Mean voltage", unit="V", description="Daily mean voltage"),
            ss.Column("mean-temperature", "double", label="Mean temperature", unit="C",
                      description="Daily mean temperature"),
        ],
        values=DAILY_SUMMARY,
    )
    write_text(output / "story" / "index.md", STORY_MARKDOWN)

    shutil.copytree(LANGUAGE_REFERENCE_DIR, output / "language-reference")
    write_text(output / "project.dhall", PROJECT_DHALL_TEMPLATE)
    return output


def main() -> None:
    # Written as a folder, by hand, then zipped: to the path the build gives, else beside it.
    folder = write_package(HERE / "_build" / "report.llf")
    output = output_path(HERE / "_build" / "report.limelight")
    output = bundle(folder, output, overwrite=True)
    print(output)


if __name__ == "__main__":
    main()
