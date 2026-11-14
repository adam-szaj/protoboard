# SPDX-License-Identifier: MIT
"""``QtRoutePreview`` — RouteTool's transient overlay as a semantic object.

The qt-ports §3 pattern (like ``DragConflictOverlay`` / ``DragCornerText``):
the tool states *what the user sees* — committed segments, the live dashed
segment, routing hints, the background dim — and this object owns the
``QGraphicsItem`` mechanism.  A test injects a recorder and asserts the
semantic calls; the tool body stays scene-free.

``on_scene_cleared`` only drops the (already deleted) item references — the
*tool* re-renders from its own state, because the path points are tool
state, not preview state.

The ``RoutePreview`` Protocol RouteTool depends on lives in
:mod:`protoboard.controller.tools.route_preview` (Qt-free); re-exported here
for existing GUI importers.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from PySide6.QtCore import Qt
from PySide6.QtGui import QBrush, QColor, QPen
from PySide6.QtWidgets import QGraphicsLineItem, QGraphicsRectItem, QGraphicsScene

from protoboard.controller.tools.route_preview import RoutePreview as RoutePreview
from protoboard.gui.renderers.routing_overlay import render_routing_hints
from protoboard.gui.scene_items import remove_scene_items

if TYPE_CHECKING:
    from collections.abc import Callable, Sequence

    from protoboard.controller.ports.routing import RoutePath
    from protoboard.controller.view_options.theme import Theme
    from protoboard.geometry import Point

_PREVIEW_WIDTH = 0.12


class QtRoutePreview:
    """RoutePreview over ``QGraphicsScene`` items (built by RouteTool)."""

    def __init__(
        self,
        scene: Callable[[], QGraphicsScene],
        theme: Callable[[], Theme],
        camera_side: Callable[[], str] = lambda: "top",
    ) -> None:
        self._scene = scene
        self._theme = theme
        self._camera_side = camera_side
        self._segments: list[QGraphicsLineItem] = []
        self._live: QGraphicsLineItem | None = None
        self._hints: list[QGraphicsLineItem] = []
        self._dim: object | None = None

    # -- committed segments ---------------------------------------------------

    def add_segment(self, a: Point, b: Point, *, side: str) -> None:
        line = self._add_line(a, b, dashed=False)
        if side != self._camera_side():
            line.setOpacity(self._theme().wire_back_alpha)
        self._segments.append(line)

    def clear_segments(self) -> None:
        remove_scene_items(self._scene(), self._segments)
        self._segments.clear()

    # -- live segment -----------------------------------------------------------

    def show_live(self, a: Point, b: Point) -> None:
        self.clear_live()
        self._live = self._add_line(a, b, dashed=True)

    def clear_live(self) -> None:
        remove_scene_items(self._scene(), (self._live,))
        self._live = None

    # -- routing hints -----------------------------------------------------------

    def show_hints(self, results: Sequence[RoutePath]) -> None:
        self.clear_hints()
        self._hints = render_routing_hints(self._scene(), results, theme=self._theme())

    def clear_hints(self) -> None:
        remove_scene_items(self._scene(), self._hints)
        self._hints = []

    # -- background dim ------------------------------------------------------------

    def show_dim(self) -> None:
        """Semi-transparent dark rectangle covering the whole scene.

        Sits below the components/wires but above the board background
        (z = -0.5 vs board z = -10), so unrelated items dim further while
        the routed items (higher z + bold highlight) remain visible.
        """
        if self._dim is not None:
            return
        scene = self._scene()
        if scene is None:
            return
        rect_item = QGraphicsRectItem(scene.sceneRect())
        # 50% black overlay — strong enough to push the background away
        # while the bold routed pads (z >> 0) stay legible above it.
        rect_item.setBrush(QBrush(QColor(0, 0, 0, 128)))
        rect_item.setPen(Qt.PenStyle.NoPen)
        rect_item.setZValue(-0.5)
        scene.addItem(rect_item)
        self._dim = rect_item

    def clear_dim(self) -> None:
        remove_scene_items(self._scene(), (self._dim,))
        self._dim = None

    # -- lifecycle ---------------------------------------------------------------

    def on_scene_cleared(self) -> None:
        self._segments.clear()
        self._live = None
        self._hints.clear()
        self._dim = None

    # -- helpers -----------------------------------------------------------------

    def _add_line(self, a: Point, b: Point, *, dashed: bool) -> QGraphicsLineItem:
        pen = QPen(QColor(self._theme().routing_preview_color), _PREVIEW_WIDTH)
        if dashed:
            pen.setStyle(Qt.PenStyle.DashLine)
        line = QGraphicsLineItem(a.x, a.y, b.x, b.y)
        line.setPen(pen)
        line.setZValue(20.0)
        self._scene().addItem(line)
        return line
