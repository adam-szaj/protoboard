# SPDX-License-Identifier: MIT
"""Bundled SVG icons, painted with the current Qt palette at any size."""

from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import QByteArray, QRect, QRectF, QSize, Qt
from PySide6.QtGui import (
    QGuiApplication,
    QIcon,
    QIconEngine,
    QPainter,
    QPalette,
    QPixmap,
)
from PySide6.QtSvg import QSvgRenderer

_ICON_DIR = Path(__file__).parent / "assets" / "icons"


class _PaletteSvgEngine(QIconEngine):
    """Keep SVG geometry vector-based and resolve theme colour when painting."""

    def __init__(self, svg: bytes) -> None:
        super().__init__()
        self._svg = svg

    def clone(self) -> QIconEngine:
        return _PaletteSvgEngine(self._svg)

    def paint(
        self, painter: QPainter, rect: QRect, mode: QIcon.Mode, state: QIcon.State
    ) -> None:
        group, role = {
            QIcon.Mode.Disabled: (
                QPalette.ColorGroup.Disabled,
                QPalette.ColorRole.ButtonText,
            ),
            QIcon.Mode.Selected: (
                QPalette.ColorGroup.Active,
                QPalette.ColorRole.HighlightedText,
            ),
        }.get(mode, (QPalette.ColorGroup.Active, QPalette.ColorRole.ButtonText))
        color = QGuiApplication.palette().color(group, role).name().encode("ascii")
        renderer = QSvgRenderer(QByteArray(self._svg.replace(b"#202428", color)))
        renderer.render(painter, QRectF(rect))

    def pixmap(self, size: QSize, mode: QIcon.Mode, state: QIcon.State) -> QPixmap:
        pixmap = QPixmap(size)
        pixmap.fill(Qt.GlobalColor.transparent)
        painter = QPainter(pixmap)
        self.paint(painter, QRect(0, 0, size.width(), size.height()), mode, state)
        painter.end()
        return pixmap


def load_icon(name: str) -> QIcon:
    """Load a bundled icon, retaining desktop-theme support for other names."""
    path = _ICON_DIR / f"{name}.svg"
    if path.is_file():
        return QIcon(_PaletteSvgEngine(path.read_bytes()))
    return QIcon.fromTheme(name)


def application_icon() -> QIcon:
    """The full-colour application mark, including small window/taskbar sizes."""
    return QIcon(str(_ICON_DIR / "protoboard.svg"))
