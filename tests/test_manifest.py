"""The manifest, `project.json` (doc/design/project-format.md): read strictly,
written byte-stable, every refusal naming its place."""

from __future__ import annotations

import json
from dataclasses import replace
from pathlib import Path

import pfig
import pytest

from limelight import FrontMatter, ImageWidth, LimelightProject
from limelight import manifest as project_manifest
from limelight.manifest import ManifestError, dumps, loads
from limelight.errors import LimelightError
from limelight.reader import open_limelight

AWKWARD_TITLE = 'Results 😀 for "Q3" — cost ${total}\\n with \\ and \t tab \u2028'


def _project(tmp_path: Path) -> LimelightProject:
    project = LimelightProject(title=AWKWARD_TITLE, authors=["Tést ${author}"], subtitle="é ",
                               front_matter=FrontMatter(cover_page=True, cover_label="Draft"))
    project.add_metadata("run", 12)
    (tmp_path / "rig.png").write_bytes(_png())
    project.add_image(id="rig", source_path=tmp_path / "rig.png", display_width=ImageWidth.percent(60))
    project.set_story_markdown("# Story\n\n![The rig](rig.png)\n", base_dir=tmp_path)
    return project


def _png() -> bytes:
    import io

    from PIL import Image

    out = io.BytesIO()
    Image.new("RGB", (4, 3), "white").save(out, format="PNG")
    return out.getvalue()


def _document(tmp_path: Path) -> dict:
    folder = _project(tmp_path).write(tmp_path / "r.llf")
    return json.loads((folder / "project.json").read_text(encoding="utf-8"))


def test_the_manifest_reads_back_as_it_was_written(tmp_path: Path) -> None:
    folder = _project(tmp_path).write(tmp_path / "r.llf")
    with open_limelight(folder) as package:
        manifest = package.manifest()
    assert manifest.title == AWKWARD_TITLE
    assert manifest.authors == ("Tést ${author}",)
    assert manifest.subtitle == "é "
    assert manifest.front_matter == FrontMatter(cover_page=True, cover_label="Draft")
    (asset,) = manifest.assets
    assert asset.display_width == pfig.Percent(value=60)
    assert loads(dumps(manifest)) == manifest


def test_the_same_project_writes_the_same_bytes(tmp_path: Path) -> None:
    first = _project(tmp_path).write(tmp_path / "a.llf")
    second = _project(tmp_path).write(tmp_path / "b.llf")
    data = (first / "project.json").read_bytes()
    assert data == (second / "project.json").read_bytes()
    assert dumps(loads(data)) == data
    # Keys sorted, two-space indent, UTF-8 as it is, a final newline.
    text = data.decode("utf-8")
    assert text.endswith("}\n") and "😀" in text and '\n  "limelight": 1,' in text


def test_the_header_names_the_format_and_its_version(tmp_path: Path) -> None:
    document = _document(tmp_path)
    assert (document["limelight"], document["kind"]) == (1, "project")
    document["limelight"] = 2
    with pytest.raises(ManifestError, match="limelight: format version 2, made by another version of Limelight"):
        loads(json.dumps(document))
    del document["limelight"]
    with pytest.raises(ManifestError, match="not a Limelight project's manifest"):
        loads(json.dumps(document))


def test_an_optional_field_is_left_out_and_never_null(tmp_path: Path) -> None:
    document = _document(tmp_path)
    assert "description" not in document and "coverDate" not in document["frontMatter"]
    document["description"] = None
    with pytest.raises(ManifestError, match="description: null is never a value"):
        loads(json.dumps(document))


@pytest.mark.parametrize("edit, message", [
    (lambda d: d.update(colour="red"), r"^colour: is not a field of"),
    (lambda d: d["story"]["page"].update(widthMm="wide"), r"^story\.page\.widthMm: must be a number"),
    (lambda d: d["story"].pop("spacing"), r"^story\.spacing: is missing: it is required"),
    (lambda d: d["fonts"][0]["source"].update(kind="web"), r"^fonts\[0\]\.source\.kind: 'web' is not one of"),
    (lambda d: d["assets"][0].update(format="gif"), r"^assets\[0\]\.format: 'gif' is not one of 'png', 'jpeg'"),
    (lambda d: d["assets"][0]["displayWidth"].update(value=120), r"^assets\[0\]\.displayWidth\.value: 120.0 must"),
    (lambda d: d["story"]["typography"]["body"].update(weight=950),
     r"^story\.typography\.body\.weight: 950 is not a weight"),
    (lambda d: d["story"].update(documentPath="../story.md"), r"^story\.documentPath: '../story.md' must not escape"),
    (lambda d: d["datasets"].append("story/index.md"), r"^story\.documentPath: 'story/index.md' is also datasets"),
])
def test_a_broken_rule_is_refused_at_its_place(tmp_path: Path, edit, message: str) -> None:
    document = _document(tmp_path)
    edit(document)
    with pytest.raises(ManifestError, match=message):
        loads(json.dumps(document))


def test_a_manifest_made_in_python_is_checked_when_written(tmp_path: Path) -> None:
    folder = _project(tmp_path).write(tmp_path / "r.llf")
    with open_limelight(folder) as package:
        manifest = package.manifest()
    with pytest.raises(ManifestError, match="title: 3 is not a str"):
        dumps(replace(manifest, title=3))
    with pytest.raises(ManifestError, match=r"metadata\[1\]\.name: metadata 'run' is declared more than once"):
        dumps(replace(manifest, metadata=(project_manifest.MetadataEntry("run", "int", "1"),) * 2))


def test_a_package_from_an_older_limelight_is_refused_with_rebuild(tmp_path: Path) -> None:
    folder = _project(tmp_path).write(tmp_path / "r.llf")
    (folder / "project.json").rename(folder / "project.dhall")
    with pytest.raises(LimelightError, match="made by an older Limelight; rebuild it"):
        open_limelight(folder)
