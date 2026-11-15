"""DRC inspection gives keyboard control back and ends on board interaction."""

import pytest
from PySide6.QtCore import Qt

from protoboard.controller.app_settings import AppSettings
from protoboard.controller.highlight_entry import HighlightEntry
from protoboard.controller.ports.drc import DRCIssue
from protoboard.domain.components.instance import ComponentInstance
from protoboard.domain.layout.placement import ComponentPlacement
from protoboard.geometry import Point
from protoboard.gui.main_window import MainWindow


@pytest.fixture
def drc_window(session, qtbot):
    components = []
    for number in (1, 2):
        instance = ComponentInstance.new("R", f"R{number}", "1k").bind(
            session.components["R"], session.package_families
        )
        session.instances[instance.id] = instance
        session.layout.placements[instance.id] = ComponentPlacement(
            instance.id, Point(number + 0.5, 1.5), 0, "top"
        )
        components.append(instance.id)
    window = MainWindow(session, AppSettings())
    qtbot.addWidget(window)
    window.resize(1400, 1000)
    window.show()
    window._drc_timer.stop()
    issue = DRCIssue(
        severity="error",
        code="OVERLAP",
        message="Test issue",
        locations=[Point(1.5, 1.5)],
        affected_nets=[],
        affected_components=[components[0]],
    )
    panel = window._drc_panel
    panel.update_issues([issue])
    from PySide6.QtWidgets import QTabWidget

    tabs = next(t for t in window.findChildren(QTabWidget) if t.indexOf(panel) >= 0)
    tabs.setCurrentWidget(panel)
    qtbot.waitExposed(window)
    return window, components


def _click_issue(window, qtbot):
    listing = window._drc_panel._drc_list
    listing.scrollToItem(listing.item(0))
    qtbot.mouseClick(
        listing.viewport(),
        Qt.MouseButton.LeftButton,
        pos=listing.visualItemRect(listing.item(0)).center(),
    )
    assert window._drc_panel._active_drc_row == 0
    assert window._session.highlight_stack.active().source_id == "drc_panel"


def test_drc_click_returns_keyboard_focus_to_board(drc_window, qtbot):
    window, _ = drc_window
    _click_issue(window, qtbot)
    assert window._board_view.hasFocus()


@pytest.mark.parametrize("interaction", ["escape", "component", "empty"])
def test_board_interaction_dismisses_drc_and_allows_reselect(
    drc_window, qtbot, interaction
):
    window, components = drc_window
    _click_issue(window, qtbot)
    view = window._board_view
    view.setFocus()  # Isolate stale highlight from the separate focus bug.
    if interaction == "escape":
        qtbot.keyClick(view, Qt.Key.Key_Escape)
    else:
        point = Point(1.5, 1.5) if interaction == "component" else Point(4.5, 4.5)
        from protoboard.services.rendering.qt_geometry import to_qpointf

        qtbot.mouseClick(
            view.viewport(),
            Qt.MouseButton.LeftButton,
            pos=view.mapFromScene(to_qpointf(point)),
        )
    active = window._session.highlight_stack.active()
    assert active is None or active.source_id != "drc_panel"
    assert window._drc_panel._active_drc_row == -1
    assert not window._drc_panel._drc_list.selectedItems()
    _click_issue(window, qtbot)
    assert window._board_view.composer._comp_groups[components[1]].opacity() < 1


def test_escape_restores_body_opacity(drc_window, qtbot):
    window, components = drc_window
    view = window._board_view
    normal = view.composer._comp_groups[components[1]].opacity()
    _click_issue(window, qtbot)
    assert view.composer._comp_groups[components[1]].opacity() < normal
    view.setFocus()
    qtbot.keyClick(view, Qt.Key.Key_Escape)
    assert view.composer._comp_groups[components[1]].opacity() == normal


def test_dismissing_drc_keeps_persistent_highlight(drc_window, qtbot):
    window, components = drc_window
    _click_issue(window, qtbot)
    stack = window._session.highlight_stack
    stack.push(HighlightEntry(comp_ids=frozenset([components[1]]), label="user"))
    window._board_view.setFocus()
    qtbot.keyClick(window._board_view, Qt.Key.Key_Escape)
    assert stack.active().label == "user"
    assert window._drc_panel._active_drc_row == -1


def test_panning_keeps_drc_inspection(drc_window, qtbot):
    window, _ = drc_window
    _click_issue(window, qtbot)
    qtbot.mouseClick(window._board_view.viewport(), Qt.MouseButton.MiddleButton)
    assert window._drc_panel._active_drc_row == 0
    assert window._session.highlight_stack.active().source_id == "drc_panel"


def test_clicking_issue_again_turns_highlight_off(drc_window, qtbot):
    window, _ = drc_window
    _click_issue(window, qtbot)
    listing = window._drc_panel._drc_list
    qtbot.mouseClick(
        listing.viewport(),
        Qt.MouseButton.LeftButton,
        pos=listing.visualItemRect(listing.item(0)).center(),
    )
    assert window._drc_panel._active_drc_row == -1
    assert window._session.highlight_stack.active() is None
    assert window._board_view.hasFocus()


def test_background_drc_refresh_does_not_steal_field_focus(drc_window, qtbot):
    window, _ = drc_window
    _click_issue(window, qtbot)
    field = window._props_panel._value_edit
    from PySide6.QtWidgets import QTabWidget

    tabs = next(
        t
        for t in window.findChildren(QTabWidget)
        if t.indexOf(window._props_panel) >= 0
    )
    tabs.setCurrentWidget(window._props_panel)
    field.setFocus()
    assert field.hasFocus()
    window._drc_panel.update_issues([])
    assert field.hasFocus()


def test_board_click_takes_focus_back_from_property_field(drc_window, qtbot):
    window, _ = drc_window
    field = window._props_panel._value_edit
    from PySide6.QtWidgets import QTabWidget

    tabs = next(
        t
        for t in window.findChildren(QTabWidget)
        if t.indexOf(window._props_panel) >= 0
    )
    tabs.setCurrentWidget(window._props_panel)
    field.setFocus()
    assert field.hasFocus()
    view = window._board_view
    qtbot.mouseClick(
        view.viewport(), Qt.MouseButton.LeftButton, pos=view.viewport().rect().center()
    )
    assert view.hasFocus()
