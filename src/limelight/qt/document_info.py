"""File > Document Information: the document, its typography and its spacing."""

from __future__ import annotations

import html
from typing import Any, Mapping

from PySide6.QtCore import (
    Qt,
)
from PySide6.QtGui import (
    QFontDatabase,
    QFontInfo,
)
from PySide6.QtWidgets import (
    QAbstractItemView,
    QDialog,
    QDialogButtonBox,
    QFormLayout,
    QLabel,
    QTableWidget,
    QTableWidgetItem,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)

from ..manifest import FORMAT_VERSION as MANIFEST_FORMAT_VERSION
from ..metadata import metadata_entries
from ..runtime import (
    LimelightRuntime,
)
from ..typography import (
    MATHS_FONTS,
    ResolvedFont,
    TextStyle,
    figure_face_in_use,
    figure_font_file,
)
from .common import qfont_for, section_label


def _read_only_table(headers: list[str], rows: list[list[str]], *, fit_rows: bool = False) -> QTableWidget:
    """A table of text; ``fit_rows`` makes it exactly as tall as its rows, for one that should not scroll."""

    table = QTableWidget(len(rows), len(headers))
    table.setHorizontalHeaderLabels(headers)
    table.setEditTriggers(QAbstractItemView.NoEditTriggers)
    table.verticalHeader().setVisible(False)
    table.horizontalHeader().setStretchLastSection(True)
    for row_index, row in enumerate(rows):
        for column_index, text in enumerate(row):
            table.setItem(row_index, column_index, QTableWidgetItem(text))
    table.resizeColumnsToContents()
    if fit_rows:
        height = table.horizontalHeader().height() + 2 * table.frameWidth()
        height += sum(table.rowHeight(row_index) for row_index in range(len(rows)))
        table.setFixedHeight(height)
        table.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
    return table


def _screen_face_in_use(style: TextStyle, fonts: Mapping[str, ResolvedFont]) -> str:
    """The family Qt sets a style in on this machine, marked when it is none the style asked for."""

    info = QFontInfo(qfont_for(style, fonts))
    family = info.family()
    if family in style.families(fonts):
        return family
    return f"{family} - substitute"


def typography_page(runtime: LimelightRuntime) -> QWidget:
    """The document's fonts and text styles, with the face each really gets here.

    A stack names fonts in order of preference; which one a reader sees
    depends on their machine. "On screen" is the family Qt lands on, which
    the widgets use and the story's web view matches from the same files;
    "In figures" is the file matplotlib draws from.
    """

    typography = runtime.typography
    fonts = runtime.fonts
    page = QWidget()
    layout = QVBoxLayout(page)

    style_rows: list[list[str]] = []
    screen_families: dict[str, None] = {}
    figure_families: dict[str, None] = {}
    for name, style in typography.styles().items():
        screen = _screen_face_in_use(style, fonts)
        figure = figure_face_in_use(style, fonts)
        screen_families.setdefault(screen, None)
        figure_families.setdefault(figure.family, None)
        weight = str(style.weight) + (" italic" if style.italic else "")
        style_rows.append([
            name,
            ", ".join(style.fonts),
            f"{style.size_pt:g}pt ({round(style.size_px, 2):g}px)",
            weight,
            screen,
            figure.describe(),
        ])

    summary = QLabel(
        f"Line height: {typography.line_height:g} × the body size. "
        f"Axis labels sit {typography.axis_label_pad_pt:g}pt from the axis, "
        f"figure titles {typography.figure_title_pad_pt:g}pt above the axes. "
        f"Maths is set in {MATHS_FONTS[typography.maths_font].family}, "
        f"at {typography.maths_scale:g} × the size of the text around it.\n"
        f"In use on screen: {', '.join(screen_families)}.\n"
        f"In use in figures: {', '.join(figure_families)}."
    )
    summary.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
    layout.addWidget(summary)

    layout.addWidget(section_label("Fonts"))
    font_rows: list[list[str]] = []
    for font in fonts.values():
        on_screen = "Available" if QFontDatabase.hasFamily(font.family) else "Not installed"
        figure_file = figure_font_file(font)
        in_figures = figure_file.name if figure_file is not None else "Not found"
        font_rows.append([font.id, font.family, font.source, on_screen, in_figures])
    layout.addWidget(_read_only_table(["Id", "Family", "Source", "On screen", "In figures"], font_rows, fit_rows=True))

    layout.addWidget(section_label("Text styles"))
    layout.addWidget(
        _read_only_table(["Style", "Fonts", "Size", "Weight", "On screen", "In figures"], style_rows),
        stretch=1,
    )

    # Each syntax style as it is set: the reader's settings over the document's, property by property.
    document_syntax = {style.name: style for style in typography.syntax}
    override_syntax = {style.name: style for style in runtime.syntax_overrides}
    if document_syntax or override_syntax:
        syntax_rows: list[list[str]] = []
        for name in {**document_syntax, **override_syntax}:
            layers = [layer[name] for layer in (override_syntax, document_syntax) if name in layer]
            def setting(prop: str) -> Any:
                return next((getattr(style, prop) for style in layers if getattr(style, prop) is not None), None)
            colour, weight, italic = setting("colour"), setting("weight"), setting("italic")
            source = ("Document, overridden by your settings" if name in document_syntax else "Your settings") \
                if name in override_syntax else "Document"
            syntax_rows.append([
                name,
                colour or "",
                "" if weight is None else str(weight),
                "" if italic is None else ("Italic" if italic else "Upright"),
                source,
            ])
        layout.addWidget(section_label("Syntax styles"))
        layout.addWidget(
            _read_only_table(["Style", "Colour", "Weight", "Slant", "From"], syntax_rows, fit_rows=True)
        )
    return page


def spacing_page(runtime: LimelightRuntime) -> QWidget:
    """The page the story is laid out on and the vertical rhythm of its column, as declared."""

    page_geometry = runtime.declared_page_geometry
    spacing = runtime.story_spacing
    page = QWidget()
    layout = QVBoxLayout(page)

    def millimetres(value: float | None, absent: str) -> str:
        return absent if value is None else f"{value:g} mm"

    form = QFormLayout()
    form.addRow(section_label("Page"))
    form.addRow("Width:", QLabel(millimetres(page_geometry.width_mm, "Fills the window")))
    form.addRow("Height:", QLabel(millimetres(page_geometry.height_mm, "Continuous")))
    form.addRow("Side margins:", QLabel(millimetres(page_geometry.margin_lr_mm, "")))
    form.addRow("Top and bottom margins:", QLabel(millimetres(page_geometry.margin_tb_mm, "")))
    form.addRow("Text column:", QLabel(millimetres(page_geometry.content_width_mm, "Fills the window")))
    form.addRow(section_label("Spacing"))
    form.addRow("Between blocks:", QLabel(millimetres(spacing.block_gap_mm, "")))
    form.addRow(
        "Figure gaps (before / after):",
        QLabel(f"{millimetres(spacing.figure_gap_mm, '')} / {millimetres(spacing.effective_figure_gap_after_mm, '')}"),
    )
    form.addRow("Before a heading:", QLabel(millimetres(spacing.heading_gap_before_mm, "")))
    form.addRow("After a heading:", QLabel(millimetres(spacing.heading_gap_after_mm, "")))
    layout.addLayout(form)
    layout.addStretch(1)
    return page


def show_document_information(parent: QWidget, runtime: LimelightRuntime) -> None:
    """File > Document Information, a dialog of three tabs."""
    dialog = QDialog(parent)
    dialog.setWindowTitle("Document Information")
    layout = QVBoxLayout(dialog)

    tabs = QTabWidget()
    tabs.addTab(document_page(runtime), "Document")
    tabs.addTab(typography_page(runtime), "Typography")
    tabs.addTab(spacing_page(runtime), "Spacing")
    layout.addWidget(tabs, stretch=1)

    buttons = QDialogButtonBox(QDialogButtonBox.Ok)
    buttons.accepted.connect(dialog.accept)
    layout.addWidget(buttons)

    dialog.resize(780, 640)
    dialog.exec()


def document_page(runtime: LimelightRuntime) -> QWidget:
    manifest = runtime.manifest
    authors = manifest.authors
    lines = [
        f"Title: {manifest.title}",
    ]
    if manifest.subtitle:
        lines.append(f"Subtitle: {manifest.subtitle}")
    if manifest.description:
        lines.append(f"Description: {manifest.description}")
    lines.append(f"Authors: {', '.join(authors) if authors else '(none)'}")
    lines.append(f"Created: {manifest.created or '(unknown)'}")
    lines.append(f"Updated: {manifest.updated or '(unknown)'}")
    document_version = manifest.document_version
    lines.append(f"Document version: {f'v{document_version}' if document_version else '(unversioned)'}")
    lines.append(f"Project format: limelight {MANIFEST_FORMAT_VERSION}")
    lines.append(f"Manifest SHA: {runtime.manifest_sha8}")
    metadata = metadata_entries(runtime.manifest)
    if metadata:
        lines.append("")
        lines.append("Metadata:")
        lines.extend(f"  {entry['name']} ({entry['type']}): {entry['value']}" for entry in metadata)

    page = QWidget()
    layout = QVBoxLayout(page)

    info_label = QLabel("\n".join(lines))
    info_label.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
    layout.addWidget(info_label)

    provenance_rows = []
    for dataset_id, spec in runtime.datasets.items():
        provenance = spec.provenance
        if not provenance:
            continue
        provenance_rows.append(
            (
                spec.title or dataset_id,
                provenance.get("origin") or "",
                provenance.get("releaseDate") or "",
                provenance.get("url") or "",
            )
        )

    if provenance_rows:
        layout.addWidget(section_label("Datasets"))

        table = QTableWidget(len(provenance_rows), 4)
        table.setHorizontalHeaderLabels(["Dataset", "Origin", "Release date", "URL"])
        table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        for row_index, (title, origin, release_date, url) in enumerate(provenance_rows):
            table.setItem(row_index, 0, QTableWidgetItem(title))
            table.setItem(row_index, 1, QTableWidgetItem(origin))
            table.setItem(row_index, 2, QTableWidgetItem(release_date))
            if url:
                link_label = QLabel(f'<a href="{html.escape(url)}">{html.escape(url)}</a>')
                link_label.setOpenExternalLinks(True)
                table.setCellWidget(row_index, 3, link_label)
            else:
                table.setItem(row_index, 3, QTableWidgetItem(""))
        table.resizeColumnsToContents()
        layout.addWidget(table, stretch=1)
    else:
        layout.addStretch(1)
    return page
