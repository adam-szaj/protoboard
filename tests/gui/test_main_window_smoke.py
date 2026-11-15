# SPDX-License-Identifier: MIT
"""Small GUI smoke tests asserting public action outcomes."""

from __future__ import annotations

import uuid

import pytest
from PySide6.QtCore import QSize
from PySide6.QtGui import QAction
from PySide6.QtWidgets import QToolBar
from pytestqt.qtbot import QtBot

from protoboard.controller.app_settings import AppSettings
from protoboard.domain.commands.component_cmds import AddWireCommand
from protoboard.domain.layout.wire import Wire
from protoboard.geometry import Point
from protoboard.gui.main_window import MainWindow
from protoboard.gui.session import EditorSession


@pytest.fixture
def main_window_with_session(
    session: EditorSession, qtbot: QtBot
) -> tuple[MainWindow, EditorSession]:
    window = MainWindow(session, AppSettings())
    qtbot.addWidget(window)
    return window, session


def _action(window: MainWindow, label: str) -> QAction:
    for action in window.findChildren(QAction):
        if action.text().replace("&", "").startswith(label):
            return action
    raise AssertionError(f"no public QAction labelled {label!r}")


@pytest.mark.parametrize(
    "ratsnest_mode, replace_permanent", [("closest", False), ("full", True)]
)
def test_early_scene_rebuild_preserves_components(
    session, qtbot, ratsnest_mode, replace_permanent
) -> None:
    from protoboard.controller.view_options.layers import LayerVisibility
    from protoboard.domain.components.instance import ComponentInstance
    from protoboard.domain.layout.placement import ComponentPlacement
    from protoboard.gui.tools.gui_tools import SelectTool

    session.layer_overrides.board = LayerVisibility.GHOST
    instance = ComponentInstance.new(definition_ref="R", refdes="R1", value="1k")
    session.instances[instance.id] = instance.bind(
        session.components["R"], session.package_families
    )
    session.layout.placements[instance.id] = ComponentPlacement(
        component_id=instance.id, position=Point(0.5, 0.5), rotation=0, side="top"
    )
    window = MainWindow(session, AppSettings(ratsnest_mode=ratsnest_mode))
    qtbot.addWidget(window)
    view = window._board_view
    if replace_permanent:
        view.tools.permanent_tools = [SelectTool()]
        view.mark_board_layer_dirty()
        view.refresh()
    assert instance.id in view.composer._comp_groups
    assert view.composer._comp_groups[instance.id].isVisible()


def test_toolbar_icon_size_at_start_and_after_preferences(session, qtbot) -> None:
    settings = AppSettings(toolbar_icon_size=40)
    window = MainWindow(session, settings)
    qtbot.addWidget(window)
    assert all(tb.iconSize() == QSize(40, 40) for tb in window.findChildren(QToolBar))
    settings.toolbar_icon_size = 48
    window._on_paths_applied(settings)
    assert all(tb.iconSize() == QSize(48, 48) for tb in window.findChildren(QToolBar))
    later = window.addToolBar("Later")
    assert later.iconSize() == QSize(48, 48)


def test_preferences_reload_preserves_inline_packages(session, qtbot, monkeypatch):
    from pathlib import Path

    from protoboard import paths
    from protoboard.domain.components.instance import ComponentInstance
    from protoboard.domain.layout.placement import ComponentPlacement

    library_dir = Path(__file__).parents[1] / "fixtures" / "library"
    monkeypatch.setattr(paths, "BUILTIN_LIBRARY_DIR", library_dir)
    instance = ComponentInstance.new(definition_ref="LM358", refdes="U1", value="")
    session.instances[instance.id] = instance.bind(
        session.components["LM358"], session.package_families
    )
    session.layout.placements[instance.id] = ComponentPlacement(
        component_id=instance.id, position=Point(0.5, 0.5), rotation=0, side="top"
    )
    settings = AppSettings()
    window = MainWindow(session, settings)
    qtbot.addWidget(window)
    for _ in range(2):
        window._on_paths_applied(settings)
        definition = session.components.get("LM358")
        assert definition is not None
        assert session.instances[instance.id].definition is definition
        session.instances[instance.id].resolved_footprint()
        window._board_view.mark_board_layer_dirty()
        window._board_view.refresh()
        assert instance.id in window._board_view.composer._comp_groups


def test_undo_and_redo_actions_change_session_state(
    main_window_with_session: tuple[MainWindow, EditorSession],
    qtbot: QtBot,
) -> None:
    window, session = main_window_with_session
    wire = Wire(
        id=uuid.uuid4(),
        path=[Point(0.5, 0.5), Point(1.5, 0.5)],
        side="top",
    )
    assert session.edit_controller.execute_command(AddWireCommand(wire=wire))
    assert len(session.layout.wires) == 1

    undo = _action(window, "Undo")
    qtbot.waitUntil(undo.isEnabled)
    undo.trigger()
    assert len(session.layout.wires) == 0

    redo = _action(window, "Redo")
    qtbot.waitUntil(redo.isEnabled)
    redo.trigger()
    assert len(session.layout.wires) == 1
    session.mark_clean()


def test_autoroute_gate_disables_mutating_actions(
    main_window_with_session: tuple[MainWindow, EditorSession],
    qtbot: QtBot,
) -> None:
    window, session = main_window_with_session
    wire = Wire(
        id=uuid.uuid4(),
        path=[Point(0.5, 0.5), Point(1.5, 0.5)],
        side="top",
    )
    assert session.edit_controller.execute_command(AddWireCommand(wire=wire))
    undo = _action(window, "Undo")
    qtbot.waitUntil(undo.isEnabled)

    session.set_autoroute_active(True)
    qtbot.waitUntil(lambda: not undo.isEnabled())
    assert _action(window, "Save").isEnabled()

    session.set_autoroute_active(False)
    qtbot.waitUntil(undo.isEnabled)
    session.mark_clean()
