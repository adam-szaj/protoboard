# SPDX-License-Identifier: MIT
"""The wire-edit overlay draws a bright span polyline over the picked range."""

from __future__ import annotations

from protoboard.geometry import Point


def test_wire_edit_span_survives_board_layer_rebuild(board_view, session) -> None:
    from tests.gui.test_wire_edit_tool import _arm_range, _detour_wire

    wire = _detour_wire(session)
    tool = _arm_range(board_view, wire, 1, 3)

    assert tool.preview.wire_edit.items
    board_view.mark_board_layer_dirty()
    board_view.refresh()

    items = tool.preview.wire_edit.items
    assert items, "scene rebuild must restore the armed fragment overlay"
    assert all(item.scene() is board_view.scene() for item in items)


def test_show_wire_edit_wire_draws_span_items(qtbot) -> None:
    from PySide6.QtWidgets import QGraphicsScene

    from protoboard.gui.tools.select_preview import _WireEditOverlay

    scene = QGraphicsScene()
    ov = _WireEditOverlay(lambda: scene)
    path = [Point(0, 0), Point(1, 0), Point(2, 0), Point(3, 0)]
    # No span -> today's behavior: cyan segs (3) + dots (4) = 7 items.
    ov.show_wire(path, marked={0, 3})
    n_no_span = len(ov.items)
    ov.clear()
    # With a span over the middle two vertices -> extra bright polyline items.
    ov.show_wire(path, marked={1, 2}, span=[Point(1, 0), Point(2, 0)])
    assert len(ov.items) > n_no_span, "span should add bright polyline items"


def test_show_wire_edit_wire_empty_span_matches_legacy(qtbot) -> None:
    from PySide6.QtWidgets import QGraphicsScene

    from protoboard.gui.tools.select_preview import _WireEditOverlay

    scene = QGraphicsScene()
    ov = _WireEditOverlay(lambda: scene)
    path = [Point(0, 0), Point(1, 0)]
    ov.show_wire(path, marked=set())  # span defaults to []
    # 1 cyan seg + 2 dots = 3 items, no span polyline.
    assert len(ov.items) == 3
