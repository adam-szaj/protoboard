# SPDX-License-Identifier: MIT
"""Tests for axis-label rendering on the BoardView."""

from __future__ import annotations

from pathlib import Path

import pytest
from PySide6.QtCore import QPointF
from PySide6.QtWidgets import QGraphicsItem, QGraphicsPathItem, QGraphicsTextItem
from pytestqt.qtbot import QtBot

from protoboard.controller.view_options.layers import LayerVisibility
from protoboard.controller.view_options.theme import DEFAULT_THEME
from protoboard.domain.axis_labels_settings import (
    AxisLabelFormat,
    AxisLabelSettings,
)
from protoboard.domain.board.board import Board
from protoboard.domain.board.boxes import BoardGrid, PadAtom, SizePolicy
from protoboard.domain.board.pads import PadLayers
from protoboard.gui.board_view import BoardView
from protoboard.gui.renderers.axis_labels_renderer import render_axis_labels
from protoboard.gui.session import EditorSession
from protoboard.services.library.loader import load_library

_LIBRARY_DIR = Path(__file__).parent.parent / "fixtures" / "library"


def _perfboard(rows: int = 4, cols: int = 4) -> Board:
    grid = BoardGrid(
        width_policy=SizePolicy.HUG,
        height_policy=SizePolicy.HUG,
        cell=PadAtom(
            width_policy=SizePolicy.HUG,
            height_policy=SizePolicy.HUG,
            layers=PadLayers(top=True, bottom=True, plated_through=True),
        ),
        rows=rows,
        cols=cols,
        row_gap=0.0,
        col_gap=0.0,
    )
    return Board(root=grid)


@pytest.fixture()
def view(qtbot: QtBot) -> tuple[BoardView, EditorSession]:
    library = load_library([_LIBRARY_DIR])
    sess = EditorSession(board=_perfboard(), library=library)
    bv = BoardView(sess)
    qtbot.addWidget(bv)
    return bv, sess


def _text_items(bv: BoardView) -> list[str]:
    return [
        it.toPlainText()
        for it in bv.scene().items()
        if isinstance(it, QGraphicsTextItem)
    ]


class TestAxisLabelsRender:
    def test_background_surrounds_board_and_contains_long_labels(
        self, view: tuple[BoardView, EditorSession]
    ) -> None:
        bv, _ = view
        items = render_axis_labels(
            bv.scene(),
            _perfboard(rows=120, cols=120),
            AxisLabelSettings(
                columns=AxisLabelFormat.NUMERIC_1, rows=AxisLabelFormat.NUMERIC_1
            ),
            theme=DEFAULT_THEME,
            alpha=1.0,
        )
        band = items[0]
        assert isinstance(band, QGraphicsPathItem)
        assert not band.path().contains(QPointF(60, 60))
        for point in (
            QPointF(-0.5, 60),
            QPointF(120.5, 60),
            QPointF(60, -0.5),
            QPointF(60, 120.5),
        ):
            assert band.path().contains(point)
        for item in items[1:]:
            rect = item.sceneBoundingRect()
            assert rect.width() <= 0.8 + 1e-6
            assert rect.height() <= 0.8 + 1e-6
            assert band.path().contains(rect)

    def test_axis_labels_remain_visible_below_overlay_zoom_threshold(
        self, view: tuple[BoardView, EditorSession]
    ) -> None:
        bv, _ = view
        bv.refresh()
        bv.scale(0.001, 0.001)
        bv.apply_label_visibility()
        assert all(
            it.isVisible()
            for it in bv.scene().items()
            if isinstance(it, QGraphicsTextItem)
        )

    @pytest.mark.parametrize("columns", [False, True])
    def test_labels_fit_and_center_on_pad_lines(
        self, view: tuple[BoardView, EditorSession], columns: bool
    ) -> None:
        bv, sess = view
        sess.axis_label_settings = AxisLabelSettings(
            columns=AxisLabelFormat.NUMERIC_1 if columns else AxisLabelFormat.DISABLED,
            rows=AxisLabelFormat.DISABLED if columns else AxisLabelFormat.NUMERIC_1,
        )
        bv.refresh()
        labels = [it for it in bv.scene().items() if isinstance(it, QGraphicsTextItem)]
        assert max(
            max(label.sceneBoundingRect().width(), label.sceneBoundingRect().height())
            for label in labels
        ) == pytest.approx(0.8 * 2 / 3)
        for label in labels:
            rect = label.sceneBoundingRect()
            expected = int(label.toPlainText()) - 0.5
            actual = rect.center().x() if columns else rect.center().y()
            assert actual == pytest.approx(expected)
            assert rect.width() <= 0.8 + 1e-6
            assert rect.height() <= 0.8 + 1e-6
            assert (
                not label.flags()
                & QGraphicsItem.GraphicsItemFlag.ItemIgnoresTransformations
            )

    def test_label_screen_size_scales_with_zoom(
        self, view: tuple[BoardView, EditorSession]
    ) -> None:
        bv, _ = view
        bv.refresh()
        label = next(
            it for it in bv.scene().items() if isinstance(it, QGraphicsTextItem)
        )
        before = label.deviceTransform(bv.viewportTransform()).mapRect(
            label.boundingRect()
        )
        bv.zoom_by(1.5)
        after = label.deviceTransform(bv.viewportTransform()).mapRect(
            label.boundingRect()
        )
        assert after.width() / before.width() == pytest.approx(1.5)
        assert after.height() / before.height() == pytest.approx(1.5)

    def test_no_labels_when_both_disabled(
        self, view: tuple[BoardView, EditorSession]
    ) -> None:
        bv, sess = view
        sess.axis_label_settings = AxisLabelSettings(
            columns=AxisLabelFormat.DISABLED,
            rows=AxisLabelFormat.DISABLED,
        )
        bv.refresh()
        # An empty session has no component refdes labels either, so any text
        # at all would have to come from axis labels.
        assert _text_items(bv) == []

    def test_columns_numeric_zero(self, view: tuple[BoardView, EditorSession]) -> None:
        bv, sess = view
        sess.axis_label_settings = AxisLabelSettings(
            columns=AxisLabelFormat.NUMERIC_0,
            rows=AxisLabelFormat.DISABLED,
        )
        bv.refresh()
        texts = _text_items(bv)
        # 4 columns × 2 sides (top + bottom) → 8 labels.
        assert sorted(texts) == sorted(["0", "1", "2", "3"] * 2)

    def test_rows_alphabetic(self, view: tuple[BoardView, EditorSession]) -> None:
        bv, sess = view
        sess.axis_label_settings = AxisLabelSettings(
            columns=AxisLabelFormat.DISABLED,
            rows=AxisLabelFormat.ALPHABETIC,
        )
        bv.refresh()
        texts = _text_items(bv)
        # 4 rows × 2 sides (left + right) → 8 labels.
        assert sorted(texts) == sorted(["a", "b", "c", "d"] * 2)

    def test_default_settings_render_numeric1_columns_alphabetic_rows(
        self, view: tuple[BoardView, EditorSession]
    ) -> None:
        bv, sess = view
        # Don't touch axis_label_settings — defaults are (NUMERIC_1, ALPHABETIC).
        bv.refresh()
        texts = _text_items(bv)
        # 4 cols × 2 + 4 rows × 2 = 16 labels.
        expected = ["1", "2", "3", "4"] * 2 + ["a", "b", "c", "d"] * 2
        assert sorted(texts) == sorted(expected)

    def test_hidden_layer_suppresses_labels(
        self, view: tuple[BoardView, EditorSession]
    ) -> None:
        bv, sess = view
        sess.axis_label_settings = AxisLabelSettings(
            columns=AxisLabelFormat.NUMERIC_0,
            rows=AxisLabelFormat.DISABLED,
        )
        sess.layer_overrides.axis_labels = LayerVisibility.HIDDEN
        bv._layer_overrides = sess.layer_overrides
        bv.refresh()
        assert _text_items(bv) == []

    def test_alphabetic_cycles_after_z(self, qtbot: QtBot) -> None:
        library = load_library([_LIBRARY_DIR])
        sess = EditorSession(board=_perfboard(rows=2, cols=30), library=library)
        sess.axis_label_settings = AxisLabelSettings(
            columns=AxisLabelFormat.ALPHABETIC,
            rows=AxisLabelFormat.DISABLED,
        )
        bv = BoardView(sess)
        qtbot.addWidget(bv)
        bv.refresh()
        texts = _text_items(bv)
        # 30 columns × 2 sides; entries 0..25 are a..z, 26..29 cycle back
        # to a..d.
        expected_one_side = [
            "a",
            "b",
            "c",
            "d",
            "e",
            "f",
            "g",
            "h",
            "i",
            "j",
            "k",
            "l",
            "m",
            "n",
            "o",
            "p",
            "q",
            "r",
            "s",
            "t",
            "u",
            "v",
            "w",
            "x",
            "y",
            "z",
            "a",
            "b",
            "c",
            "d",
        ]
        assert sorted(texts) == sorted(expected_one_side * 2)
