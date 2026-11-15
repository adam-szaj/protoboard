# SPDX-License-Identifier: MIT
"""Bundled icons render without a desktop icon theme."""

from __future__ import annotations

from pathlib import Path

import pytest
from PySide6.QtCore import QSize
from PySide6.QtGui import QColor, QIcon, QPalette
from PySide6.QtSvg import QSvgRenderer
from PySide6.QtWidgets import QApplication, QMainWindow
from pytestqt.qtbot import QtBot

from protoboard.gui.action_builder import build_actions
from protoboard.gui.actions import ALL_ACTIONS, ActionSpec
from protoboard.gui.icons import application_icon, load_icon
from protoboard.gui.keybindings import KeyBindings
from protoboard.gui.toolbar_config import load_toolbar_config


def test_default_toolbar_actions_have_bundled_icons(
    qapp: QApplication, tmp_path: Path
) -> None:
    layout = load_toolbar_config(
        user_path=tmp_path / "toolbars.yaml",
        default_path=Path(__file__).parents[2] / "src/protoboard/default_toolbars.yaml",
    )
    specs = {spec.id: spec for spec in ALL_ACTIONS}
    for action_ids in layout.values():
        for action_id in action_ids:
            name = specs[action_id].icon
            assert name is not None, action_id
            assert name.startswith("pb-"), action_id
            assert not load_icon(name).pixmap(24, 24).isNull(), action_id


@pytest.mark.parametrize("foreground", ["#202428", "#eef2f6"])
def test_icon_uses_current_palette(qapp: QApplication, foreground: str) -> None:
    original = qapp.palette()
    palette = QPalette(original)
    icon = load_icon("pb-route")
    palette.setColor(QPalette.ColorRole.ButtonText, QColor(foreground))
    try:
        qapp.setPalette(palette)
        image = icon.pixmap(48, 48).toImage()
        opaque = [
            image.pixelColor(x, y)
            for x in range(image.width())
            for y in range(image.height())
            if image.pixelColor(x, y).alpha() == 255
        ]
        assert opaque
        assert all(color.rgb() == QColor(foreground).rgb() for color in opaque)
    finally:
        qapp.setPalette(original)


def test_application_icon_and_disabled_tool_render(qapp: QApplication) -> None:
    for size in (16, 24, 32, 64, 128, 256):
        assert not application_icon().pixmap(size, size).isNull()
    assert not load_icon("pb-route").pixmap(24, 24, QIcon.Mode.Disabled).isNull()


def test_bundled_svgs_have_visible_artwork(qapp: QApplication) -> None:
    directory = Path(__file__).parents[2] / "src/protoboard/gui/assets/icons"
    for path in directory.glob("pb-*.svg"):
        assert QSvgRenderer(str(path)).isValid(), path.name
        image = load_icon(path.stem).pixmap(24, 24).toImage()
        assert any(
            image.pixelColor(x, y).alpha() > 0
            for x in range(image.width())
            for y in range(image.height())
        ), path.name


def test_icon_supports_high_dpi(qapp: QApplication) -> None:
    pixmap = load_icon("pb-route").pixmap(QSize(24, 24), 2.0)
    assert pixmap.size() == QSize(48, 48)
    assert pixmap.devicePixelRatio() == 2.0


def test_action_builder_loads_bundled_icon(qtbot: QtBot) -> None:
    window = QMainWindow()
    qtbot.addWidget(window)
    registry = build_actions(
        window,
        [ActionSpec("route", "Route", "close", None, icon="pb-route")],
        KeyBindings(_bindings={}),
        slot_owners={"mw": window},
    )
    assert not registry.actions["route"].icon().pixmap(24, 24).isNull()
