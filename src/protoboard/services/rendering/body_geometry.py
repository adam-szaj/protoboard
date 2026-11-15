# SPDX-License-Identifier: MIT
"""Vector fills of rendered bodies, without strokes, leads or text.

This Qt adapter owns the knowledge of graphics primitive types. It is shared
by the renderer's collision interface; no Qt types enter the domain model.
"""

from PySide6.QtCore import Qt
from PySide6.QtGui import QPainterPath
from PySide6.QtWidgets import (
    QAbstractGraphicsShapeItem,
    QGraphicsEllipseItem,
    QGraphicsItem,
    QGraphicsPathItem,
    QGraphicsRectItem,
)


def filled_body_path(items: list[QGraphicsItem]) -> QPainterPath:
    """Union un-stroked fills in world coordinates (never item.shape())."""
    result = QPainterPath()
    for item in items:
        if children := item.childItems():
            result = result.united(filled_body_path(children))
        if not isinstance(item, QAbstractGraphicsShapeItem):
            continue
        if item.brush().style() == Qt.BrushStyle.NoBrush:
            continue
        path = QPainterPath()
        if isinstance(item, QGraphicsPathItem):
            path = item.path()
        elif isinstance(item, QGraphicsEllipseItem):
            path.addEllipse(item.rect())
        elif isinstance(item, QGraphicsRectItem):
            path.addRect(item.rect())
        result = result.united(item.mapToScene(path))
    return result
