# SPDX-License-Identifier: MIT
"""Floating side changes keep one provisional placement until confirmation."""

from dataclasses import replace
from uuid import uuid4

import pytest

from protoboard.controller.app_settings import AppSettings
from protoboard.controller.tools.place_tool import PhaseEnum
from protoboard.domain.components.instance import ComponentInstance
from protoboard.domain.layout.placement import pin_world_position
from protoboard.domain.schematic.net import Net, PinRef
from protoboard.gui.board_view import BoardView
from protoboard.gui.session import EditorSession
from protoboard.gui.tools.gui_tools import PlaceTool
from protoboard.paths import BUILTIN_LIBRARY_DIR
from protoboard.services.library.loader import load_library
from tests.gui.input_helpers import pointer


@pytest.fixture
def manual_accept(monkeypatch):
    monkeypatch.setattr(
        "protoboard.controller.tools.place_tool.load_app_settings",
        lambda: AppSettings(auto_accept_placement=False),
    )


def test_floating_side_revalidates_at_pin_one(board_view, session, manual_accept):
    tool = PlaceTool("LM358")
    board_view.set_tool(tool)
    tool.on_press(pointer(4.5, 4.5))
    old = tool._pending
    assert old is not None
    fp = old.instance.resolved_footprint()
    anchor = pin_world_position(fp, old.placement, 1)
    assert tool._set_side("bottom")
    new = tool._pending
    assert new is not None
    assert new.instance.id == old.instance.id
    assert new.placement.side == tool._side == "bottom"
    assert new.placement.position != old.placement.position
    assert pin_world_position(fp, new.placement, 1) == anchor
    assert session.layout.placements[new.instance.id] == new.placement
    assert tool._phase == PhaseEnum.FLOATING
    assert not session.stack.can_undo()
    assert tool._confirm_cmd()
    session.stack.undo(session)
    assert not session.layout.placements


def test_floating_wire_decisions(board_view, session, manual_accept, monkeypatch):
    tool = PlaceTool("R")
    board_view.set_tool(tool)
    controller = session.edit_controller
    resolve = controller.resolve_placement
    old_cmd, new_cmd = object(), object()
    reject = False
    net_id = uuid4()

    def resolve_with_conflict(*args, **kwargs):
        if reject:
            # Pad sharing can create a net before the wire prompt rejects.
            session.schematic.nets[net_id] = Net(net_id, "shared")
            return None
        result = resolve(*args, **kwargs)
        assert result is not None
        cmd = new_cmd if kwargs["side"] == "bottom" else old_cmd
        return replace(result, wire_cmds=(cmd,))

    monkeypatch.setattr(controller, "resolve_placement", resolve_with_conflict)
    tool.on_press(pointer(3.5, 3.5))
    old = tool._pending
    assert old is not None
    reject = True
    assert not tool._set_side("bottom")
    assert tool._pending is old
    assert old.wire_cmds == (old_cmd,)
    assert session.layout.placements[old.instance.id] == old.placement
    assert tool._side == old.placement.side == "top"
    assert net_id not in session.schematic.nets
    reject = False
    assert tool._set_side("bottom")
    assert tool._pending.wire_cmds == (new_cmd,)
    assert tool._cancel_cmd()
    assert not session.instances
    assert not session.layout.placements
    assert not session.stack.can_undo()


def test_last_drag_click_keeps_floating(session, qtbot, manual_accept):
    library = load_library([BUILTIN_LIBRARY_DIR])
    session = EditorSession(board=session.board, library=library)
    view = BoardView(session)
    qtbot.addWidget(view)
    tool = PlaceTool("R", package_variant="chip-smd/imperial/0805")
    view.set_tool(tool)
    tool.on_press(pointer(3.5, 3.5))
    assert tool._phase == PhaseEnum.DRAG_PIN
    tool.on_press(pointer(4.5, 4.5))
    assert tool._phase == PhaseEnum.FLOATING
    assert tool._pending is not None
    assert not session.stack.can_undo()


def test_imported_floating_connections_restart_from_baseline(
    board_view, session, manual_accept, monkeypatch
):
    imported = ComponentInstance.new("R", "R42", "10k")
    session.instances[imported.id] = imported
    original_pin = PinRef(imported.id, 1)
    other_pin = PinRef(imported.id, 2)
    existing = Net(uuid4(), "existing", {original_pin})
    session.schematic.nets[existing.id] = existing
    tool = PlaceTool("R", existing_instance=imported)
    board_view.set_tool(tool)
    controller = session.edit_controller
    resolve = controller.resolve_placement
    preview_net = uuid4()
    reject = False

    def resolve_with_pad_decision(*args, **kwargs):
        assert imported.id not in session.layout.placements
        assert set(session.schematic.nets) == {existing.id}
        assert existing.pins == {original_pin}
        result = resolve(*args, **kwargs)
        if kwargs["side"] == "top":
            session.schematic.add_pin_to_net(other_pin, existing.id)
        else:
            session.schematic.nets[preview_net] = Net(
                preview_net, "preview", {other_pin}
            )
        return None if reject else result

    monkeypatch.setattr(controller, "resolve_placement", resolve_with_pad_decision)
    tool.on_press(pointer(3.5, 3.5))
    assert other_pin in existing.pins
    reject = True
    assert not tool._set_side("bottom")
    assert other_pin in existing.pins
    assert preview_net not in session.schematic.nets
    reject = False
    assert tool._set_side("bottom")
    assert existing.pins == {original_pin}
    assert other_pin in session.schematic.nets[preview_net].pins
    assert tool._cancel_cmd()
    assert session.instances[imported.id] is imported
    assert imported.id not in session.layout.placements
    assert set(session.schematic.nets) == {existing.id}
    assert existing.pins == {original_pin}
    assert not session.stack.can_undo()


def test_unrelated_net_edits_survive_side_switch_and_cancel(
    board_view, session, manual_accept, monkeypatch
):
    tool = PlaceTool("R")
    board_view.set_tool(tool)
    controller = session.edit_controller
    resolve = controller.resolve_placement
    nets = session.schematic.nets
    preview_nets = []

    def resolve_with_new_net(*args, **kwargs):
        result = resolve(*args, **kwargs)
        net = Net(uuid4(), "placement", {PinRef(result.instance.id, 1)})
        nets[net.id] = net
        preview_nets.append(net)
        return result

    monkeypatch.setattr(controller, "resolve_placement", resolve_with_new_net)
    tool.on_press(pointer(3.5, 3.5))
    unrelated = Net(uuid4(), "from Nets panel")
    nets[unrelated.id] = unrelated
    added_pin = PinRef(uuid4(), 1)
    nets[preview_nets[0].id].pins.add(added_pin)
    assert tool._set_side("bottom")
    assert nets[unrelated.id] is unrelated
    assert nets[preview_nets[0].id].pins == {added_pin}
    another = Net(uuid4(), "also from Nets panel")
    nets[another.id] = another
    assert tool._cancel_cmd()
    assert set(nets) == {unrelated.id, another.id, preview_nets[0].id}
    assert nets[preview_nets[0].id].pins == {added_pin}
