"""A figure's forms: the controls beside it, each form a whole FormSpec."""

from __future__ import annotations

from pathlib import Path

import pytest

from conftest import package_figure
from limelight import csv_dataset, Figure
from limelight.app import LimelightRuntime, figure_controls
from limelight.reader import LimelightError, open_limelight
from limelight.semantic import validate_manifest_semantics
from limelight.writer import ControlParameter, DropdownCtrlSpec, FormSpec, LimelightProject, Panel, SliderCtrlSpec


def _project() -> LimelightProject:
    project = LimelightProject(title="Forms", authors=["Test"])
    project.add_dataset(csv_dataset(id="src", arrays={"t": [0.0, 1.0], "a": [1.0, 2.0]}))
    project.add_control_parameter(
        ControlParameter.discrete(id="pick", label="Pick", options=[("one", "One"), ("two", "Two")], default="one")
    )
    project.add_control_parameter(ControlParameter.float(id="level", label="Level", default=1.0, min=0.0, max=2.0))
    return project


def test_a_figure_carries_more_than_one_form(tmp_path: Path) -> None:
    project = _project()
    project.add_figure(Figure(
        id="fig",
        title="Fig",
        panels=[Panel(artists=["a"], data="src", x="t")],
        forms=[
            FormSpec(controls=[DropdownCtrlSpec(control_parameter="pick")], title="Series"),
            FormSpec(
                controls=[SliderCtrlSpec(control_parameter="level")],
                title="Display",
                caption="How it is drawn.",
            ),
        ],
    ))
    folder = tmp_path / "pkg.llf"
    project.write(folder)

    with open_limelight(folder) as package:
        manifest = package.manifest_json()
        validate_manifest_semantics(manifest, package.datasets(), package.figures())
        runtime = LimelightRuntime(package, manifest)

    first, second = package_figure(folder).forms
    assert first.title == "Series" and second.caption == "How it is drawn."

    # And the app reads both, in order.
    forms = figure_controls(runtime.figures["fig"].figure)
    assert [form.title for form in forms] == ["Series", "Display"]
    assert [control.parameter for form in forms for control in form.controls] == ["pick", "level"]


def test_the_builders_controls_are_one_form_and_no_controls_is_none(tmp_path: Path) -> None:
    project = _project()
    project.add_figure(Figure.line(
        id="with",
        title="With",
        data="src",
        x="t",
        artists=["a"],
        forms=[FormSpec(controls=[DropdownCtrlSpec(control_parameter="pick")], title="Controls")],
    ))
    project.add_figure(Figure.line(id="without", title="Without", data="src", x="t", artists=["a"]))
    folder = tmp_path / "pkg.llf"
    project.write(folder)

    with open_limelight(folder) as package:
        manifest = package.manifest_json()
        validate_manifest_semantics(manifest, package.datasets(), package.figures())

    [form_spec] = package_figure(folder, "with").forms
    assert form_spec.title == "Controls"
    assert package_figure(folder, "without").forms == ()


# --- the parameters' one check ---------------------------------------------------


def test_a_slider_parameter_says_its_default_min_and_max() -> None:
    with pytest.raises(TypeError):
        ControlParameter.integer(id="n", label="N", default=1)  # type: ignore[call-arg]


@pytest.mark.parametrize(
    ("make", "message"),
    [
        (lambda: ControlParameter.integer(id="n", label="N", default=1, min=5, max=2), "min 5 is greater than max 2"),
        (lambda: ControlParameter.float(id="g", label="G", default=3.0, min=0.0, max=2.0), "outside min..max"),
        (lambda: ControlParameter.discrete(id="p", label="P", options=[]), "at least one option"),
        (lambda: ControlParameter.discrete(id="p", label="P", options=[("a", "A"), ("a", "B")]), "repeats option value 'a'"),
        (lambda: ControlParameter.discrete(id="p", label="P", options=[("a", "A")], default="b"), "'b' is not an option"),
    ],
)
def test_the_writer_refuses_a_parameter_by_the_rule_the_reader_checks(make, message: str) -> None:
    with pytest.raises(LimelightError, match=message):
        make()


def test_the_reader_refuses_a_hand_written_parameter_by_the_same_rule(tmp_path: Path) -> None:
    import json

    project = _project()
    project.add_figure(Figure.line(id="fig", title="Fig", data="src", x="t", artists=["a"],
                                   forms=[FormSpec(controls=[SliderCtrlSpec(control_parameter="level")])]))
    folder = project.write(tmp_path / "pkg.llf")
    document = folder / "figures" / "fig.json"
    spec = json.loads(document.read_text())
    [level] = spec["parameters"]
    level["default"] = 5.0
    document.write_text(json.dumps(spec))
    with open_limelight(folder) as package:
        with pytest.raises(LimelightError, match="outside min..max"):
            package.figures()
