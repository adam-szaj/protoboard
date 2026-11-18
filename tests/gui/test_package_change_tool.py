"""Properties starts a terminal floating operation on a colliding package."""

import pytest
from PySide6.QtCore import Qt

from protoboard.controller.app_settings import AppSettings
from protoboard.domain.components.instance import ComponentInstance
from protoboard.domain.layout.placement import ComponentPlacement
from protoboard.geometry import Point
from protoboard.gui import keybindings
from protoboard.gui.main_window import MainWindow
from protoboard.gui.session import EditorSession
from protoboard.gui.tools.gui_tools import SelectTool
from protoboard.gui.tools.package_change_tool import PackageChangeTool
from tests.gui.input_helpers import key_inp, pointer
from tests.unit.test_package_change_operation import make_package_session
from tests.unit.test_package_change_placement import make_flexible_session


@pytest.fixture
def window(qtbot, monkeypatch, tmp_path):
    original, cid, target = make_package_session(tmp_path)
    monkeypatch.setattr(keybindings, "_KEYBINDINGS_PATH", tmp_path / "keys.yaml")
    session = EditorSession(board=original.board, library=original.library)
    session.instances.update(original.instances)
    for comp_id, placement in original.layout.placements.local_items():
        session.layout.placements[comp_id] = placement.copy()
    session.invalidate_graph()
    window = MainWindow(session, AppSettings())
    qtbot.addWidget(window, before_close_func=lambda _widget: session.mark_clean())
    placed = session.placed_component(cid)
    window._props_panel.show_component(
        placed.instance,
        placed.placement,
        placed.definition,
        package_families=session.package_families,
    )
    yield window, cid, target
    session.mark_clean()


def collide(window):
    mw, cid, target = window
    session = mw._session
    other = ComponentInstance.new("U", "U2", "").bind(
        session.components["U"], session.package_families
    )
    session.instances[other.id] = other
    session.layout.placements[other.id] = ComponentPlacement(
        other.id, Point(5.5, 3.5), 0, "top"
    )
    session.invalidate_graph()
    return mw, cid, target


def test_clear_properties_change_commits_immediately(window):
    mw, cid, target = window
    mw._props_panel._body_variant_combo.setCurrentIndex(
        mw._props_panel._body_variant_addresses.index(target)
    )
    assert mw._session.instances[cid].package_variant == target
    assert mw._session.edit_controller.armed_transform is None
    assert isinstance(mw._board_view.active_tool, SelectTool)
    assert (
        mw._props_panel._body_variant_addresses[
            mw._props_panel._body_variant_combo.currentIndex()
        ]
        == target
    )


def test_collision_cancel_returns_to_select_and_resets_properties(window):
    mw, cid, target = collide(window)
    mw._on_package_variant_changed(cid, target)
    tool = mw._board_view.active_tool
    assert isinstance(tool, PackageChangeTool)
    assert mw._session.edit_controller.armed_transform is tool._operation
    assert mw._session.instances[cid].package_variant is None
    assert tool.on_key(key_inp(Qt.Key.Key_Escape))
    assert isinstance(mw._board_view.active_tool, SelectTool)
    assert mw._session.edit_controller.armed_transform is None
    assert mw._props_panel._body_variant_combo.currentIndex() == 0
    assert not mw._session.stack.can_undo()


def test_collision_confirm_stays_floating_then_click_move_accept(window):
    mw, cid, target = collide(window)
    mw._on_package_variant_changed(cid, target)
    tool = mw._board_view.active_tool
    assert isinstance(tool, PackageChangeTool)
    assert tool.on_key(key_inp(Qt.Key.Key_Return)) is False
    assert mw._board_view.active_tool is tool
    tool.on_press(pointer(3.5, 7.5))
    assert mw._session.layout.placements[cid].position == Point(3.5, 3.5)
    assert tool.on_key(key_inp(Qt.Key.Key_Return))
    assert isinstance(mw._board_view.active_tool, SelectTool)
    assert mw._session.instances[cid].package_variant == target
    assert mw._session.layout.placements[cid].position == Point(3.5, 7.5)
    mw._session.edit_controller.undo()
    assert mw._session.instances[cid].package_variant is None
    assert mw._session.layout.placements[cid].position == Point(3.5, 3.5)
    assert mw._props_panel._body_variant_combo.currentIndex() == 0
    mw._session.edit_controller.redo()
    addresses = mw._props_panel._body_variant_addresses
    assert addresses[mw._props_panel._body_variant_combo.currentIndex()] == target


def test_switching_tool_discards_package_preview(window):
    mw, cid, target = collide(window)
    combo = mw._props_panel._body_variant_combo
    combo.setCurrentIndex(mw._props_panel._body_variant_addresses.index(target))
    mw._tool_select()
    assert combo.currentIndex() == 0
    assert mw._session.edit_controller.armed_transform is None
    assert mw._session.instances[cid].package_variant is None
    assert not mw._session.stack.can_undo()


def test_selecting_committed_package_cancels_pending_replacement(window):
    mw, cid, target = collide(window)
    combo = mw._props_panel._body_variant_combo
    combo.setCurrentIndex(mw._props_panel._body_variant_addresses.index(target))
    assert isinstance(mw._board_view.active_tool, PackageChangeTool)
    combo.setCurrentIndex(0)
    assert isinstance(mw._board_view.active_tool, SelectTool)
    assert mw._session.edit_controller.armed_transform is None
    assert not mw._session.stack.can_undo()


def test_floating_move_uses_symbolic_keybinding_override(window):
    mw, cid, target = collide(window)
    mw._on_package_variant_changed(cid, target)
    tool = mw._board_view.active_tool
    mw._board_view.keymap.set_override("armed-transform.action.step_down", "X")
    assert tool.on_key(key_inp(Qt.Key.Key_X))
    assert tool._operation.preview_layout().placements[cid].position == Point(3.5, 4.5)
    assert mw._session.layout.placements[cid].position == Point(3.5, 3.5)
    tool.command_table()["global.action.cancel"]()


@pytest.mark.parametrize("cancel", [False, True])
def test_unfittable_flexible_package_uses_anchor_and_lead_placement(
    qtbot, monkeypatch, tmp_path, cancel
):
    from uuid import uuid4

    from protoboard.domain.layout.knot import PinKnot, WirePinKnot
    from protoboard.domain.layout.wire import KnotRef, Wire

    original, cid, target = make_flexible_session(tmp_path)
    monkeypatch.setattr(keybindings, "_KEYBINDINGS_PATH", tmp_path / "keys.yaml")
    session = EditorSession(board=original.board, library=original.library)
    session.instances.update(original.instances)
    session.layout.placements[cid] = original.layout.placements[cid].copy()
    pin = PinKnot(uuid4(), session.instances[cid].pin_ref(2))
    end = WirePinKnot(uuid4(), Point(8.5, 3.5), None)
    session.layout.knots.update({pin.id: pin, end.id: end})
    wire = Wire(
        id=uuid4(),
        path=[Point(4.5, 3.5), end.position],
        side="bottom",
        a=KnotRef(pin.id),
        b=KnotRef(end.id),
    )
    session.layout.add_wire(wire)
    session.invalidate_graph()
    mw = MainWindow(session, AppSettings())
    qtbot.addWidget(mw, before_close_func=lambda _widget: session.mark_clean())
    mw._on_package_variant_changed(cid, target)
    tool = mw._board_view.active_tool
    assert isinstance(tool, PackageChangeTool)
    assert tool._operation.placement_pending
    assert wire.id not in mw._board_view.composer._wire_groups
    tool.on_move(pointer(5.5, 7.5))
    assert tool._operation.placement_pin is None
    assert tool._operation.preview_layout().placements[cid].position == Point(5.5, 7.5)
    assert not tool.on_key(key_inp(Qt.Key.Key_Return))
    tool.on_press(pointer(3.5, 7.5))
    assert tool._operation.placement_pin == 2
    tool.on_press(pointer(4.5, 7.5))  # Outside the legal spacing ring.
    assert tool._operation.placement_pin == 2
    tool.on_move(pointer(6.5, 7.5))
    assert tool._operation.placement_pin == 2  # Hover is only a preview.
    assert wire.id not in mw._board_view.composer._wire_groups
    assert session.layout.wires[wire.id].path == [Point(4.5, 3.5), end.position]
    if cancel:
        tool.on_key(key_inp(Qt.Key.Key_Escape))
        assert session.instances[cid].package_variant is None
        assert session.layout.placements[cid].pin_offsets == {}
        assert not session.stack.can_undo()
        assert wire.id in mw._board_view.composer._wire_groups
    else:
        tool.on_press(pointer(6.5, 7.5))
        assert not tool._operation.placement_pending
        assert tool.on_key(key_inp(Qt.Key.Key_Return))
        assert session.instances[cid].package_variant == target
        assert wire.id not in session.layout.wires
        session.edit_controller.undo()
        assert session.instances[cid].package_variant is None
        qtbot.waitUntil(lambda: wire.id in mw._board_view.composer._wire_groups)
    assert isinstance(mw._board_view.active_tool, SelectTool)
