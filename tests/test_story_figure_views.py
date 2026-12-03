"""A story's `@figure(...)` lines are checked against the figure views when the report is written and verified."""

from __future__ import annotations

from pathlib import Path

import pytest

from limelight import LimelightProject, array
from limelight import cli
from limelight.story_markdown import story_figure_view_ids, unknown_story_figure_views


def test_the_story_places_its_views_in_order() -> None:
    assert story_figure_view_ids("Prose.\n\n@figure(a)\n\n  @figure( b )\n@figure(a)\n") == ["a", "b", "a"]


def test_a_story_naming_only_known_views_has_no_problem() -> None:
    assert unknown_story_figure_views("@figure(a)\n", ["a"], ["f"]) is None


def test_naming_a_figure_instead_of_a_view_says_so() -> None:
    problem = unknown_story_figure_views("@figure(f)\n@figure(nonesuch)\n@figure(f)\n", ["a"], ["f"])
    assert problem is not None
    assert "no figure view 'f', 'nonesuch'" in problem
    assert "'f' is a figure, and @figure(...) names a view of one" in problem


def _project(story: str, tmp_path: Path) -> LimelightProject:
    project = LimelightProject(title="t", authors=["tests"])
    project.add_csv_dataset(id="d", arrays={"x": array([0.0, 1.0], dtype="double"), "y": array([0.0, 1.0], dtype="double")})
    project.add_line_figure(id="f", title="F", data="d", x="x", y=["y"])
    project.add_figure_view(id="f-view", ref="f")
    project.set_story_markdown(story, base_dir=tmp_path)
    return project


def test_writing_a_story_that_names_a_figure_is_refused_and_leaves_the_old_report(tmp_path: Path) -> None:
    good = _project("@figure(f-view)\n", tmp_path).write_folder(tmp_path / "r.llf")
    with pytest.raises(ValueError, match="'f' is a figure"):
        _project("@figure(f)\n", tmp_path).write_folder(tmp_path / "r.llf", overwrite=True)
    with pytest.raises(ValueError, match="no figure view 'nonesuch'"):
        _project("@figure(nonesuch)\n", tmp_path).write_archive(tmp_path / "r.limelight")
    assert (good / "project.dhall").exists()
    assert not (tmp_path / "r.limelight").exists()


def test_verify_refuses_a_package_whose_story_names_an_unknown_view(tmp_path: Path, capsys) -> None:
    package = _project("@figure(f-view)\n", tmp_path).write_folder(tmp_path / "r.llf")
    assert cli.main(["verify", str(package)]) == 0
    # A package changed by hand after it was written.
    (package / "story" / "index.md").write_text("@figure(f)\n", encoding="utf-8")
    assert cli.main(["verify", str(package)]) == 1
    assert "'f' is a figure" in capsys.readouterr().out
