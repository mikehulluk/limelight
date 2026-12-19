"""A story's `@figure(...)` lines are checked against the figure views when the report is written and verified."""

from __future__ import annotations

from pathlib import Path

import pytest

from limelight import array, cli, csv_dataset, Figure, LimelightProject
from limelight.story_markdown import (
    numbered_story_items,
    parse_story_blocks,
    story_figure_view_ids,
    unknown_story_figure_views,
)


def test_the_story_places_its_views_in_order() -> None:
    assert story_figure_view_ids("Prose.\n\n@figure(a)\n\n  @figure( b )\n@figure(a)\n") == ["a", "b", "a"]


FENCED = """# Story

Prose.

```markdown
@figure(x)
# not a heading
```

@figure(a)

## After
"""


def test_a_figure_or_heading_in_fenced_code_is_code() -> None:
    assert story_figure_view_ids(FENCED) == ["a"]
    assert [(item.kind, item.key) for item in numbered_story_items(FENCED)] == [("figureView", "a")]
    blocks, sections = parse_story_blocks(FENCED)
    assert [section.title for section in sections] == ["Story", "After"]
    assert blocks[1] == {"figureView": "a"}
    # The fence stays whole, in the text it is part of.
    assert "```markdown\n@figure(x)\n# not a heading\n```" in blocks[0]["markdown"]
    assert len(blocks) == 3


def test_a_figure_in_a_list_or_a_quote_is_text() -> None:
    assert story_figure_view_ids("- @figure(a)\n\n> @figure(b)\n\n    @figure(c)\n") == []


def test_a_figure_right_after_prose_ends_the_paragraph() -> None:
    blocks, _ = parse_story_blocks("Prose.\n@figure(a)\nMore.\n")
    assert blocks == [{"markdown": "Prose."}, {"figureView": "a"}, {"markdown": "More."}]


def test_a_story_naming_only_known_views_has_no_problem() -> None:
    assert unknown_story_figure_views("@figure(a)\n", ["a"], ["f"]) is None


def test_naming_a_figure_instead_of_a_view_says_so() -> None:
    problem = unknown_story_figure_views("@figure(f)\n@figure(nonesuch)\n@figure(f)\n", ["a"], ["f"])
    assert problem is not None
    assert "no figure view 'f', 'nonesuch'" in problem
    assert "'f' is a figure, and @figure(...) names a view of one" in problem


def _project(story: str, tmp_path: Path) -> LimelightProject:
    project = LimelightProject(title="t", authors=["tests"])
    project.add_dataset(csv_dataset(id="d", arrays={"x": array([0.0, 1.0], dtype="double"), "y": array([0.0, 1.0], dtype="double")}))
    project.add_figure(Figure.line(id="f", title="F", data="d", x="x", artists=["y"]))
    project.add_figure_view(id="f-view", ref="f")
    project.set_story_markdown(story, base_dir=tmp_path)
    return project


def test_writing_a_story_that_names_a_figure_is_refused_and_leaves_the_old_report(tmp_path: Path) -> None:
    good = _project("@figure(f-view)\n", tmp_path).write(tmp_path / "r.llf")
    with pytest.raises(ValueError, match="'f' is a figure"):
        _project("@figure(f)\n", tmp_path).write(tmp_path / "r.llf", overwrite=True)
    with pytest.raises(ValueError, match="no figure view 'nonesuch'"):
        _project("@figure(nonesuch)\n", tmp_path).write(tmp_path / "r.limelight")
    assert (good / "project.dhall").exists()
    assert not (tmp_path / "r.limelight").exists()


def test_verify_refuses_a_package_whose_story_names_an_unknown_view(tmp_path: Path, capsys) -> None:
    package = _project("@figure(f-view)\n", tmp_path).write(tmp_path / "r.llf")
    assert cli.main(["verify", str(package)]) == 0
    # A package changed by hand after it was written.
    (package / "story" / "index.md").write_text("@figure(f)\n", encoding="utf-8")
    assert cli.main(["verify", str(package)]) == 1
    assert "'f' is a figure" in capsys.readouterr().out


# --- where views come from ------------------------------------------------------


def test_a_figure_package_written_without_views_brings_one_with_the_figures_id(tmp_path: Path) -> None:
    from limelight import mpl_subplots
    from limelight.figure_package import read_figure_package

    fig, ax = mpl_subplots()
    ax.plot([0.0, 1.0], [1.0, 3.0])
    fig.configure(id="line", title="Line")
    package = fig.write_pfig(tmp_path / "line.pfig")
    assert [(view.id, view.actions) for view in read_figure_package(package).package.views] == [("line", ())]

    project = LimelightProject(title="t", authors=["tests"])
    project.add_figure_package(package)
    project.set_story_markdown("@figure(line)\n", base_dir=tmp_path)
    assert cli.main(["verify", str(project.write(tmp_path / "r.llf"))]) == 0


def test_a_figure_package_given_views_holds_only_those(tmp_path: Path) -> None:
    from limelight import mpl_subplots
    from limelight.figure_package import read_figure_package

    fig, ax = mpl_subplots()
    ax.plot([0.0, 1.0], [1.0, 3.0])
    fig.configure(id="line", title="Line")
    package = fig.write_pfig(tmp_path / "line.pfig", views=[fig.view(id="zoom").xlim(0.0, 0.5)])
    assert [view.id for view in read_figure_package(package).package.views] == ["zoom"]


def test_add_figure_view_takes_a_built_view_and_refuses_a_taken_id(tmp_path: Path) -> None:
    from limelight import figure_view_builder

    project = _project("@figure(f-view)\n", tmp_path)
    added = project.add_figure_view(figure_view_builder("f", id="zoom").xlim(0.0, 0.5))
    assert (added.id, added.ref, len(added.actions)) == ("zoom", "f", 1)
    with pytest.raises(ValueError, match="already has a figure view 'zoom'"):
        project.add_figure_view(id="zoom", ref="f")
    with pytest.raises(TypeError, match="not both"):
        project.add_figure_view(figure_view_builder("f", id="other"), ref="f")


def test_a_view_that_adds_an_artist_is_refused(tmp_path: Path) -> None:
    from limelight.reader import LimelightError, open_limelight
    from limelight.writer import AxesAction, FigureView, FigureViewAction

    project = _project("@figure(marked)\n", tmp_path)
    figure = project.figures[0]
    (panel,) = figure.panel_ids()
    (add_line,) = figure._artist_actions(figure.panels[0])
    project.add_figure_view(FigureView(id="marked", ref="f", actions=[FigureViewAction(ref=panel, action=AxesAction(add_line))]))
    with open_limelight(project.write(tmp_path / "r.llf")) as package:
        with pytest.raises(LimelightError, match="adds an artist"):
            package.checked()