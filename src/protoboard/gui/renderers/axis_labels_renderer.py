# SPDX-License-Identifier: MIT
"""Board-scaled row and column labels on a continuous surrounding band."""

from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtGui import QColor, QFont, QPainterPath, QPen
from PySide6.QtWidgets import (
    QGraphicsItem,
    QGraphicsPathItem,
    QGraphicsScene,
    QGraphicsTextItem,
)

from protoboard.controller.view_options.layer_state import Z_OVERLAY
from protoboard.controller.view_options.theme import Theme
from protoboard.domain.axis_labels_settings import (
    AxisLabelFormat,
    AxisLabelSettings,
    format_index,
)
from protoboard.domain.board.board import Board

_EDGE_MARGIN = 0.2
_LABEL_SPACE = 0.8
_FONT_SCALE = 2 / 3
_BAND_WIDTH = (_LABEL_SPACE + 2 * _EDGE_MARGIN) * _FONT_SCALE


def render_axis_labels(
    scene: QGraphicsScene,
    board: Board,
    settings: AxisLabelSettings,
    *,
    theme: Theme,
    alpha: float,
) -> list[QGraphicsItem]:
    """Fit each axis's labels into raster cells and centre on pad lines."""
    if alpha <= 0.0 or not settings.any_enabled():
        return []
    bounds = board.bounds
    background = QColor(theme.board_bg)
    background.setAlphaF(background.alphaF() * alpha)
    path = QPainterPath()
    path.addRect(
        bounds.x - _BAND_WIDTH,
        bounds.y - _BAND_WIDTH,
        bounds.lx + 2 * _BAND_WIDTH,
        bounds.ly + 2 * _BAND_WIDTH,
    )
    path.addRect(bounds.x, bounds.y, bounds.lx, bounds.ly)
    band = QGraphicsPathItem(path)
    band.setBrush(background)
    band.setPen(QPen(Qt.PenStyle.NoPen))
    band.setZValue(Z_OVERLAY - 0.01)
    items: list[QGraphicsItem] = [band]

    font = QFont("monospace")
    font.setPixelSize(64)
    for columns, fmt, count in (
        (True, settings.columns, int(round(bounds.lx))),
        (False, settings.rows, int(round(bounds.ly))),
    ):
        if fmt == AxisLabelFormat.DISABLED:
            continue
        labels = [QGraphicsTextItem(format_index(fmt, i)) for i in range(count)]
        if not labels:
            continue
        for label in labels:
            label.setFont(font)
            label.document().setDocumentMargin(0)
            label.setDefaultTextColor(QColor(theme.axis_label_color))
            label.setZValue(Z_OVERLAY)
        scale = (
            min(
                _LABEL_SPACE / max(label.boundingRect().width() for label in labels),
                _LABEL_SPACE / max(label.boundingRect().height() for label in labels),
            )
            * _FONT_SCALE
        )
        for i, label in enumerate(labels):
            label.setScale(scale)
            rect = label.boundingRect()
            width, height = rect.width() * scale, rect.height() * scale
            if columns:
                x = bounds.x + i + 0.5 - width / 2
                positions = (
                    (x, bounds.y - _EDGE_MARGIN - height),
                    (x, bounds.y + bounds.ly + _EDGE_MARGIN),
                )
            else:
                y = bounds.y + i + 0.5 - height / 2
                positions = (
                    (bounds.x - _EDGE_MARGIN - width, y),
                    (bounds.x + bounds.lx + _EDGE_MARGIN, y),
                )
            opposite = QGraphicsTextItem(label.toPlainText())
            opposite.setFont(font)
            opposite.document().setDocumentMargin(0)
            opposite.setDefaultTextColor(label.defaultTextColor())
            opposite.setScale(scale)
            opposite.setZValue(Z_OVERLAY)
            for item, (x, y) in zip((label, opposite), positions, strict=True):
                item.setPos(x, y)
                items.append(item)

    for scene_item in items:
        scene.addItem(scene_item)
    return items


__all__ = ["render_axis_labels"]
