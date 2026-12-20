"""The document's type: fonts and typography, from the writer through verify to the renderers."""

from __future__ import annotations

import json
import shutil
from dataclasses import replace
from pathlib import Path

import pytest

from limelight.runtime import LimelightRuntime, story_typography_css
from limelight import manifest as project_manifest
from limelight.cli import main as cli_main
from limelight.errors import LimelightError
from limelight.reader import open_limelight
from limelight.checks import check_figures
from limelight.story_markdown import figure_caption_markup
from limelight.typography import (
    BOLD,
    FONTS_DIR,
    MATHS_FONTS,
    SyntaxStyle,
    figure_text,
    TextStyle,
    Typography,
    builtin_fonts,
    register_fonts_with_matplotlib,
    default_fonts,
    resolve_fonts,
    resolve_syntax_style,
    syntax_names,
    syntax_overrides_from_settings,
    verify_fonts,
)
from limelight.writer import LimelightProject

UBUNTU = FONTS_DIR / "ubuntu"


def _project(**kwargs: object) -> LimelightProject:
    project = LimelightProject(title="Type", authors=["Test"], **kwargs)
    project.set_story_markdown("# Heading\n\nBody text.\n", base_dir=Path("."))
    return project


def _written(tmp_path: Path, project: LimelightProject) -> Path:
    return project.write(tmp_path / "type.llf")


def _read_edited(package: Path, edit) -> project_manifest.Manifest:
    """The package's manifest, read after `edit` changes its JSON in place."""
    document = json.loads((package / "project.json").read_text(encoding="utf-8"))
    edit(document)
    return project_manifest.loads(json.dumps(document))


def _typography(document: dict) -> dict:
    return document["story"]["typography"]


# --- The shipped fonts ----------------------------------------------------


def test_every_builtin_font_ships_its_four_static_faces_and_a_licence() -> None:
    for font in builtin_fonts().values():
        assert font.licence.is_file(), font.id
        assert {(face.weight, face.italic) for face in font.faces} == {
            (400, False), (700, False), (400, True), (700, True)
        }
        for face in font.faces:
            assert face.path.is_file(), face.path


def test_the_defaults_name_only_builtin_fonts_and_end_every_stack_with_one() -> None:
    typography = Typography()
    for name, style in typography.styles().items():
        assert style.fonts[-1] in builtin_fonts(), name


# --- Writer to reader -----------------------------------------------------


def test_a_project_that_says_nothing_writes_the_full_block_and_it_reads_back(tmp_path: Path) -> None:
    package = _written(tmp_path, _project())
    with open_limelight(package) as opened:
        manifest = opened.manifest()
        check_figures(opened.figures(), opened.datasets())
        verify_fonts(opened, manifest.fonts)
        assert [font.id for font in manifest.fonts] == ["ubuntu", "noto-sans", "ubuntu-mono", "dejavu-sans-mono"]
        assert manifest.story.typography == Typography()


def test_a_custom_typography_round_trips(tmp_path: Path) -> None:
    typography = replace(
        Typography(),
        line_height=1.35,
        axis_label_pad_pt=9.0,
        figure_title_pad_pt=12.0,
        maths_scale=0.85,
        maths_font="fira",
        heading1=TextStyle(fonts=("noto-sans",), size_pt=24.0, weight=800, italic=True),
        code=TextStyle(fonts=("dejavu-sans-mono",), size_pt=9.0),
    )
    package = _written(tmp_path, _project(typography=typography))
    with open_limelight(package) as opened:
        manifest = opened.manifest()
        check_figures(opened.figures(), opened.datasets())
    assert manifest.story.typography == typography
    # Only the fonts the typography names are declared.
    assert {font.id for font in manifest.fonts} == set(typography.font_ids())


def test_a_maths_scale_must_be_positive(tmp_path: Path) -> None:
    package = _written(tmp_path, _project())
    with pytest.raises(LimelightError, match="story.typography.mathsScale: 0.0 must be greater than 0"):
        _read_edited(package, lambda document: _typography(document).update(mathsScale=0))


def test_a_maths_font_must_be_one_limelight_knows(tmp_path: Path) -> None:
    package = _written(tmp_path, _project())
    with pytest.raises(LimelightError, match="mathsFont: 'comic-sans' is not one of new-computer-modern, fira"):
        _read_edited(package, lambda document: _typography(document).update(mathsFont="comic-sans"))


def test_every_maths_font_limelight_ships_is_there_with_its_licence() -> None:
    for font in MATHS_FONTS.values():
        if font.path is not None:
            assert font.path.is_file() and font.licence is not None and font.licence.is_file()


def test_the_stylesheet_scales_maths_from_the_text_around_it() -> None:
    fonts = default_fonts()
    assert ".math {\n  font-size: 100%;\n}" in story_typography_css(Typography(), fonts)
    assert ".math {\n  font-size: 85%;\n}" in story_typography_css(replace(Typography(), maths_scale=0.85), fonts)


# --- Syntax styles ---------------------------------------------------------


def test_syntax_styles_round_trip(tmp_path: Path) -> None:
    syntax = (
        SyntaxStyle("variable", colour="#1f4e79", italic=True),
        SyntaxStyle("variable.readonly", italic=False),
        SyntaxStyle("keyword", weight=700),
        SyntaxStyle("symbol.cash", colour="#b5651d"),
    )
    package = _written(tmp_path, _project(typography=Typography(syntax=syntax)))
    with open_limelight(package) as opened:
        assert opened.manifest().story.typography.syntax == syntax


@pytest.mark.parametrize("record, message", [
    ({"name": "variable state"}, "not a syntax style name"),
    ({"name": "variable", "colour": "blue"}, "not #rrggbb"),
    ({"name": "variable", "weight": 1000}, "not a weight between"),
    ({"name": "variable", "italic": "yes"}, "italic: must be true or false"),
    ({"name": "variable", "underline": True}, "underline: is not a field of"),
])
def test_a_syntax_style_is_checked(tmp_path: Path, record: dict, message: str) -> None:
    package = _written(tmp_path, _project())
    with pytest.raises(LimelightError, match=message):
        _read_edited(package, lambda document: _typography(document).update(syntax=[record]))


def test_a_syntax_style_is_named_once(tmp_path: Path) -> None:
    package = _written(tmp_path, _project())
    syntax = [{"name": "keyword", "weight": 700}, {"name": "keyword", "italic": True}]
    with pytest.raises(LimelightError, match=r"syntax\[1\]\.name: syntax style 'keyword' is given twice"):
        _read_edited(package, lambda document: _typography(document).update(syntax=syntax))


def test_a_label_stands_for_its_names_and_their_prefixes_general_to_particular() -> None:
    assert syntax_names("variable.state symbol.cash") == ["variable", "variable.state", "symbol", "symbol.cash"]
    # A prefix keeps its first, most general place:
    assert syntax_names("variable.state variable.derived") == ["variable", "variable.state", "variable.derived"]


def test_each_property_comes_from_the_most_particular_name_that_sets_it() -> None:
    document = (
        SyntaxStyle("variable", colour="#111111", weight=400, italic=True),
        SyntaxStyle("variable.readonly", italic=False),
        SyntaxStyle("symbol.rate", colour="#222222"),
    )
    style = resolve_syntax_style("variable.readonly symbol.rate", document)
    assert (style.colour, style.weight, style.italic) == ("#222222", 400, False)
    assert dict(style.sources) == {"colour": "symbol.rate", "italic": "variable.readonly", "weight": "variable"}
    # A token nothing styles is left to the text around it:
    assert resolve_syntax_style("comment", document) == resolve_syntax_style("comment")


def test_an_override_wins_for_its_own_name_but_not_over_a_more_particular_one() -> None:
    document = (SyntaxStyle("variable", colour="#111111"), SyntaxStyle("symbol.cash", colour="#222222"))
    overrides = (SyntaxStyle("variable", colour="#333333", weight=700),)
    assert resolve_syntax_style("variable.state", overrides, document).colour == "#333333"
    cash = resolve_syntax_style("variable.state symbol.cash", overrides, document)
    assert (cash.colour, cash.weight) == ("#222222", 700)
    overrides += (SyntaxStyle("symbol.cash", colour="#444444"),)
    assert resolve_syntax_style("variable.state symbol.cash", overrides, document).colour == "#444444"


def test_overrides_come_from_the_settings_files_syntax_object() -> None:
    settings = {"syntax": {"variable.readonly": {"colour": "#7A3E9D"}, "keyword": {"weight": 700}}}
    assert syntax_overrides_from_settings(settings) == (
        SyntaxStyle("variable.readonly", colour="#7a3e9d"),
        SyntaxStyle("keyword", weight=700),
    )
    assert syntax_overrides_from_settings({}) == ()
    with pytest.raises(LimelightError, match="not #rrggbb"):
        syntax_overrides_from_settings({"syntax": {"keyword": {"colour": "red"}}})


def test_the_runtime_resolves_a_token_from_the_settings_then_the_document(tmp_path: Path, monkeypatch) -> None:
    from limelight import runtime as runtime_module

    monkeypatch.setattr(runtime_module, "load_settings", lambda: {"syntax": {"keyword": {"colour": "#7a3e9d"}}})
    syntax = (SyntaxStyle("keyword", colour="#111111", weight=700),)
    package = _written(tmp_path, _project(typography=Typography(syntax=syntax)))
    with open_limelight(package) as opened:
        runtime = runtime_module.LimelightRuntime(opened, opened.manifest())
    style = runtime.syntax_style("keyword")
    assert (style.colour, style.weight) == ("#7a3e9d", 700)


def test_unusable_settings_syntax_is_refused(tmp_path: Path, monkeypatch) -> None:
    from limelight import runtime as runtime_module

    monkeypatch.setattr(runtime_module, "load_settings", lambda: {"syntax": {"keyword": {"colour": "red"}}})
    package = _written(tmp_path, _project())
    with open_limelight(package) as opened:
        with pytest.raises(LimelightError, match="limelight-setting.json"):
            runtime_module.LimelightRuntime(opened, opened.manifest())


def test_settings_are_read_from_the_config_folder_only(tmp_path: Path, monkeypatch) -> None:
    from limelight import settings

    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "config"))
    monkeypatch.setenv("APPDATA", str(tmp_path / "config"))
    monkeypatch.chdir(tmp_path)
    (tmp_path / "limelight-setting.json").write_text('{"pdf": {"rollingBuild": true}}', encoding="utf-8")
    assert settings.load_settings() == {}
    settings.settings_path().parent.mkdir(parents=True)
    settings.settings_path().write_text("[]", encoding="utf-8")
    with pytest.raises(LimelightError, match="not an object of settings"):
        settings.load_settings()


# --- System and bundled fonts ---------------------------------------------


def test_a_system_font_goes_first_in_a_stack_never_last(tmp_path: Path) -> None:
    project = _project()
    project.add_system_font("segoe", "Segoe UI")
    project.typography = replace(project.typography, body=TextStyle(fonts=("segoe", "ubuntu"), size_pt=10.5))
    package = _written(tmp_path, project)
    with open_limelight(package) as opened:
        manifest = opened.manifest()
        check_figures(opened.figures(), opened.datasets())
        fonts = resolve_fonts(manifest.fonts, opened)
    assert fonts["segoe"].source == "system" and fonts["segoe"].faces == ()

    with pytest.raises(LimelightError, match="body.fonts: ends its font stack with 'segoe'"):
        _read_edited(package, lambda document: _typography(document)["body"].update(fonts=["ubuntu", "segoe"]))


def test_a_bundled_font_is_copied_in_with_its_licence_and_fingerprinted(tmp_path: Path) -> None:
    project = _project()
    project.add_bundled_font(
        "my-ubuntu",
        "Ubuntu",
        [(UBUNTU / "Ubuntu-Regular.ttf", 400, False), (UBUNTU / "Ubuntu-Bold.ttf", 700, False)],
        licence=UBUNTU / "LICENCE.txt",
    )
    project.typography = replace(project.typography, body=TextStyle(fonts=("my-ubuntu",), size_pt=11.0))
    package = _written(tmp_path, project)
    assert (package / "assets" / "fonts" / "my-ubuntu" / "Ubuntu-Bold.ttf").is_file()
    assert (package / "assets" / "fonts" / "my-ubuntu" / "LICENCE.txt").is_file()

    with open_limelight(package) as opened:
        manifest = opened.manifest()
        check_figures(opened.figures(), opened.datasets())
        verify_fonts(opened, manifest.fonts)
        fonts = resolve_fonts(manifest.fonts, opened)
        assert fonts["my-ubuntu"].source == "bundled"
        assert [face.weight for face in fonts["my-ubuntu"].faces] == [400, 700]

        # A swapped file is caught by its fingerprint.
        shutil.copyfile(UBUNTU / "Ubuntu-Italic.ttf", package / "assets" / "fonts" / "my-ubuntu" / "Ubuntu-Bold.ttf")
        with pytest.raises(LimelightError, match="fingerprint"):
            verify_fonts(opened, manifest.fonts)


def test_the_writer_refuses_a_variable_font_and_a_missing_licence(tmp_path: Path) -> None:
    project = _project()
    variable = Path("/usr/share/fonts/truetype/ubuntu/Ubuntu[wdth,wght].ttf")
    if variable.is_file():
        with pytest.raises(ValueError, match="variable font"):
            project.add_bundled_font("v", "Ubuntu", [(variable, 400, False)], licence=UBUNTU / "LICENCE.txt")
    with pytest.raises(FileNotFoundError):
        project.add_bundled_font(
            "u", "Ubuntu", [(UBUNTU / "Ubuntu-Regular.ttf", 400, False)], licence=tmp_path / "none.txt"
        )


def test_verify_refuses_an_unknown_font_and_an_unknown_builtin(tmp_path: Path) -> None:
    package = _written(tmp_path, _project())
    with pytest.raises(LimelightError, match="legend.fonts: names unknown font 'comic-sans'"):
        _read_edited(package, lambda document: _typography(document)["legend"].update(fonts=["comic-sans", "ubuntu"]))
    with pytest.raises(LimelightError, match=r"fonts\[0\]\.family: no builtin font is called 'Comic Sans'"):
        _read_edited(package, lambda document: document["fonts"][0].update(family="Comic Sans"))


def test_ll_verify_reports_a_bad_bundled_font(tmp_path: Path, capsys) -> None:
    project = _project()
    project.add_bundled_font(
        "u", "Ubuntu", [(UBUNTU / "Ubuntu-Regular.ttf", 400, False)], licence=UBUNTU / "LICENCE.txt"
    )
    package = _written(tmp_path, project)
    (package / "assets" / "fonts" / "u" / "LICENCE.txt").unlink()
    assert cli_main(["verify", str(package)]) == 1
    assert "licence file" in capsys.readouterr().out


# --- What the renderers are given -----------------------------------------


def test_the_stylesheet_names_every_face_and_sets_every_kind_of_text() -> None:
    typography = Typography()
    fonts = default_fonts()
    css = story_typography_css(typography, fonts)
    assert css.count("@font-face") == 16  # four faces of four fonts
    assert 'font-family: "Ubuntu";' in css
    assert "Ubuntu-BoldItalic.ttf" in css
    assert 'body {\n  font-family: "Ubuntu", "Noto Sans";\n  font-size: 10.5pt;\n  font-weight: 400;' in css
    assert "line-height: 1.5;" in css
    assert 'code, pre {\n  font-family: "Ubuntu Mono", "DejaVu Sans Mono";' in css
    assert ".limelight-caption-label {" in css and "font-weight: 700;" in css


def test_the_caption_label_is_its_own_style() -> None:
    assert figure_caption_markup(3, "a < b") == '<span class="limelight-caption-label">Figure 3.</span> a &lt; b'
    inline = figure_caption_markup(3, "x", label_style='font-weight: 700; font-family: "Ubuntu";')
    assert 'style="font-weight: 700; font-family: &quot;Ubuntu&quot;;"' in inline


def test_figure_text_sets_labels_and_titles_the_pads_apart() -> None:
    from matplotlib.figure import Figure

    fonts = default_fonts()
    text = figure_text(replace(Typography(), axis_label_pad_pt=11.0, figure_title_pad_pt=13.0), fonts)
    axes = Figure().add_subplot(111)
    text.set_title(axes, "T")
    text.set_xlabel(axes, "x")
    text.set_ylabel(axes, "y")
    assert axes.xaxis.labelpad == 11.0 and axes.yaxis.labelpad == 11.0
    assert axes.title.get_fontproperties().get_weight() == BOLD
    # matplotlib keeps the title pad only as an offset in inches.
    assert axes.titleOffsetTrans._t[1] * 72 == pytest.approx(13.0)  # noqa: SLF001


def test_figure_text_carries_the_styles_to_matplotlib() -> None:
    typography = replace(Typography(), tick_label=TextStyle(fonts=("noto-sans",), size_pt=7.0, weight=BOLD))
    fonts = default_fonts()
    text = figure_text(typography, fonts)
    assert text.tick_label.get_size() == 7.0
    assert text.tick_label.get_weight() == BOLD
    assert text.tick_families == ("Noto Sans",)
    assert text.title.get_weight() == BOLD and text.title.get_family() == ["Ubuntu", "Noto Sans"]


def test_matplotlib_finds_the_shipped_faces_at_their_weights() -> None:
    from matplotlib import font_manager

    fonts = default_fonts()
    register_fonts_with_matplotlib(fonts, Typography())
    bold = font_manager.findfont(font_manager.FontProperties(family="Ubuntu", weight=700), fallback_to_default=False)
    assert Path(bold).name == "Ubuntu-Bold.ttf"
    italic = font_manager.findfont(
        font_manager.FontProperties(family="Noto Sans", style="italic"), fallback_to_default=False
    )
    assert Path(italic).name == "NotoSans-Italic.ttf"


def test_the_runtime_reads_typography_and_resolves_fonts(tmp_path: Path) -> None:
    package = _written(tmp_path, _project())
    with open_limelight(package) as opened:
        runtime = LimelightRuntime(opened, opened.manifest())
        assert runtime.typography == Typography()
        assert runtime.fonts["ubuntu"].faces[0].path.is_file()
        assert "Ubuntu" in runtime.figure_view_caption_markup(next(iter(runtime.figures)), number=1) if runtime.figures else True


def test_the_face_in_use_is_the_first_of_the_stack_this_machine_has() -> None:
    from limelight.typography import ResolvedFont, figure_face_in_use, figure_font_file

    fonts = default_fonts()
    fonts["absent"] = ResolvedFont("absent", "No Such Family", "system", ())
    register_fonts_with_matplotlib(fonts, Typography())

    # The system font is not here, so the stack falls through to the builtin behind it.
    face = figure_face_in_use(TextStyle(fonts=("absent", "ubuntu"), size_pt=10.5, weight=BOLD), fonts)
    assert face.family == "Ubuntu" and face.path is not None and face.path.name == "Ubuntu-Bold.ttf"
    assert not face.substitute
    assert figure_font_file(fonts["absent"]) is None
    assert figure_font_file(fonts["ubuntu"]).name == "Ubuntu-Regular.ttf"

    # A stack with nothing on this machine is drawn in matplotlib's own default, and says so.
    face = figure_face_in_use(TextStyle(fonts=("absent",), size_pt=10.5), fonts)
    assert face.substitute and face.family not in ("No Such Family",)
    assert face.describe().endswith("- substitute")


# --- typography set after the project is made ------------------------------


def _dejavu_body() -> Typography:
    return replace(Typography(), body=TextStyle(fonts=("dejavu-sans",), size_pt=10.0))


def test_a_typography_assigned_later_declares_its_builtin_fonts_as_one_given_at_first(tmp_path: Path) -> None:
    given = _project(typography=_dejavu_body())
    assigned = _project()
    assigned.typography = _dejavu_body()
    assert [font.id for font in assigned.fonts] == [font.id for font in given.fonts]
    assert "dejavu-sans" in [font.id for font in assigned.fonts]
    with open_limelight(assigned.write(tmp_path / "assigned.llf")) as package:
        assert "dejavu-sans" in [font.id for font in package.checked()[0].fonts]


def test_a_builtin_font_the_typography_names_may_still_be_declared_once(tmp_path: Path) -> None:
    project = _project()
    project.add_builtin_font("dejavu-sans")
    project.typography = _dejavu_body()
    assert [font.id for font in project.fonts].count("dejavu-sans") == 1
    _written(tmp_path, project)
    with pytest.raises(ValueError, match="already declared"):
        project.add_builtin_font("dejavu-sans")


def test_write_pfig_previews_with_a_context_naming_another_builtin_font(tmp_path: Path) -> None:
    from limelight import FigureContext, mpl_subplots

    fig, ax = mpl_subplots()
    ax.plot([0.0, 1.0], [1.0, 3.0])
    fig.configure(id="line", title="Line")
    written = fig.write_pfig(tmp_path / "line.pfig", preview=FigureContext(typography=_dejavu_body()).preview())
    assert written.is_file()
