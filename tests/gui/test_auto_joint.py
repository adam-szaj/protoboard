from dataclasses import replace

import pytest
from PySide6.QtCore import Qt
from PySide6.QtWidgets import QGraphicsPathItem, QGraphicsScene

from protoboard.controller.editing.interactive_route import (
    InteractiveRoutePlanner,
    pin_positions,
)
from protoboard.domain.commands.component_cmds import (
    DropWiresCommand,
    RemoveWireCommand,
)
from protoboard.domain.commands.wire_pin_cmds import SetWirePinPropertiesCommand
from protoboard.domain.layout.knot import JointKnot
from protoboard.geometry import Point
from protoboard.gui.panels.properties_panel import PropertiesPanel
from protoboard.gui.tools.gui_tools import RouteTool
from protoboard.services.persistence.project_yaml import load_project, save_project
from protoboard.services.rendering.wire_renderer import render_wire_pins
from tests.gui.input_helpers import pointer
from tests.gui.test_route_junctions import _through_wire


def _branch(board_view, session, insulated=True):
    _through_wire(session, insulated, "bottom")
    tool = RouteTool(insulated=insulated)
    board_view.set_tool(tool)
    tool.on_press(pointer(2.5, 0.5))
    tool.on_press(pointer(2.5, 1.5))
    assert tool.commit_op()
    hub = next(
        k
        for k in session.layout.knots.values()
        if isinstance(k, JointKnot) and len(k.wire_ids) == 3
    )
    branch = next(w for w in session.layout.wires if Point(2.5, 1.5) in w.path)
    return hub, branch


@pytest.mark.parametrize("drop", [False, True])
@pytest.mark.parametrize("auto", [False, True])
@pytest.mark.parametrize("insulated", [False, True])
def test_removing_branch_reduces_only_auto_joint(
    board_view, session, drop, auto, insulated
):
    hub, branch = _branch(board_view, session, insulated)
    assert session.edit_controller.execute_command(
        SetWirePinPropertiesCommand(hub.id, "joint", auto)
    )
    original_ids = {w.id for w in session.layout.wires}
    cmd = (
        DropWiresCommand(frozenset({branch.id}))
        if drop
        else RemoveWireCommand(branch.id)
    )
    assert session.edit_controller.execute_command(cmd)
    assert len(session.layout.wires) == (1 if auto else 2)
    assert (hub.id in session.layout.knots) is not auto
    for _ in range(2):
        assert session.edit_controller.undo()
        assert {w.id for w in session.layout.wires} == original_ids
        assert session.layout.knots[hub.id].auto is auto
        assert len(session.layout.knots[hub.id].wire_ids) == 3
        assert session.edit_controller.redo()
        assert len(session.layout.wires) == (1 if auto else 2)


def test_joint_auto_does_not_change_pin_or_routing_semantics(board_view, session):
    hub, _ = _branch(board_view, session)
    from protoboard.services.drc.engine import DRCEngine

    def issues():
        return DRCEngine().check(
            session.board,
            session.schematic,
            session.layout,
            session.components,
            session.instances,
        )

    before_issues = issues()
    before = pin_positions(session)
    net = session.cached_wire_net_map()[next(iter(hub.wire_ids))]
    planner = InteractiveRoutePlanner(session, net)
    assert hub.position not in before
    decisions = [
        planner._pad_safe(hub.position, side, ins)
        for side in ("top", "bottom")
        for ins in (False, True)
    ]
    assert session.edit_controller.execute_command(
        SetWirePinPropertiesCommand(hub.id, "joint", False)
    )
    assert pin_positions(session) == before
    after = InteractiveRoutePlanner(session, net)
    assert after.vias == planner.vias
    assert decisions == [
        after._pad_safe(hub.position, side, ins)
        for side in ("top", "bottom")
        for ins in (False, True)
    ]

    assert issues() == before_issues


def test_properties_edits_joint_with_enter_and_undo(qtbot, board_view, session):
    hub, branch = _branch(board_view, session)
    panel = PropertiesPanel()
    qtbot.addWidget(panel)
    panel.set_session(session)
    panel.show()
    panel.activateWindow()
    panel._on_session_selection(set(), {branch.id}, None)
    panel._wire_pin_point.setCurrentIndex(panel._wire_pin_point.findData(hub.id))
    assert panel._wire_pin_type.currentText() == "joint"
    assert panel._wire_pin_auto.isChecked()
    panel._wire_pin_auto.setChecked(False)
    panel._wire_pin_auto.setFocus()
    qtbot.keyClick(panel._wire_pin_auto, Qt.Key.Key_Return)
    assert session.layout.knots[hub.id].auto is False
    assert session.edit_controller.undo()
    assert panel._wire_pin_auto.isChecked()


@pytest.mark.parametrize("auto", [False, True])
def test_joint_attributes_persist(board_view, session, tmp_path, auto):
    hub, _ = _branch(board_view, session)
    session.layout.knots[hub.id] = replace(hub, auto=auto)
    save_project(
        tmp_path,
        session.board,
        session.layout,
        session.schematic,
        instances=session.instances,
    )
    project = load_project(tmp_path)
    restored = project[1].knots[hub.id]
    assert isinstance(restored, JointKnot)
    assert restored.auto is auto
    assert restored.type == "joint"


def test_joint_marker_is_centered_triangle(qtbot):
    scene = QGraphicsScene()
    point = Point(2.5, 3.5)
    items = render_wire_pins(scene, [(point, None)], joint_positions=frozenset({point}))
    assert len(items) == 1
    assert isinstance(items[0], QGraphicsPathItem)
    path = items[0].path()
    assert path.elementCount() == 4
    assert path.boundingRect().center().x() == point.x


def test_incompatible_wires_keep_auto_joint(board_view, session):
    hub, branch = _branch(board_view, session)
    remaining = [session.layout.wires[wid] for wid in hub.wire_ids if wid != branch.id]
    remaining[0].insulated = False
    assert session.edit_controller.execute_command(RemoveWireCommand(branch.id))
    assert len(session.layout.wires) == 2
    assert len(session.layout.knots[hub.id].wire_ids) == 2
    assert session.layout.knots[hub.id].auto is True


def test_enabling_auto_reduces_durable_two_wire_joint(board_view, session):
    hub, branch = _branch(board_view, session)
    assert session.edit_controller.execute_command(
        SetWirePinPropertiesCommand(hub.id, "joint", False)
    )
    assert session.edit_controller.execute_command(RemoveWireCommand(branch.id))
    assert session.edit_controller.execute_command(
        SetWirePinPropertiesCommand(hub.id, "joint", True)
    )
    assert len(session.layout.wires) == 1
    assert hub.id not in session.layout.knots
    assert session.edit_controller.undo()
    assert session.layout.knots[hub.id].auto is False
    assert len(session.layout.knots[hub.id].wire_ids) == 2
    assert session.edit_controller.redo()
    assert hub.id not in session.layout.knots


def test_type_conversion_preserves_identity_and_roundtrips(board_view, session):
    hub, _ = _branch(board_view, session)
    assert session.edit_controller.execute_command(
        SetWirePinPropertiesCommand(hub.id, "terminal", False)
    )
    terminal = session.layout.knots[hub.id]
    assert terminal.type == "terminal"
    assert terminal.wire_ids == hub.wire_ids
    assert hub.position in pin_positions(session)
    assert session.edit_controller.undo()
    assert session.layout.knots[hub.id].type == "joint"
    assert hub.position not in pin_positions(session)
    assert session.edit_controller.redo()
    assert session.layout.knots[hub.id].type == "terminal"
    assert session.edit_controller.execute_command(
        SetWirePinPropertiesCommand(hub.id, "joint", True)
    )
    assert hub.position not in pin_positions(session)


def test_invalid_terminal_conversion_is_atomic(board_view, session, monkeypatch):
    hub, _ = _branch(board_view, session)
    monkeypatch.setattr(
        "protoboard.domain.commands.wire_pin_cmds.plated_through_pads",
        lambda board: set(),
    )
    assert not session.edit_controller.execute_command(
        SetWirePinPropertiesCommand(hub.id, "terminal", False)
    )
    assert session.layout.knots[hub.id] is hub


def test_command_recording_roundtrip(board_view, session):
    from protoboard.services.recording.serialization import codec_for_command_type

    hub, _ = _branch(board_view, session)
    command = SetWirePinPropertiesCommand(hub.id, "joint", False)
    codec = codec_for_command_type(type(command))
    restored = codec.decode(codec.encode(command))
    assert restored.knot_id == hub.id
    assert restored.type == "joint"
    assert restored.auto is False


def test_macro_removal_reduces_only_after_all_deletions(board_view, session):
    from protoboard.domain.commands.base import MacroCommand

    hub, branch = _branch(board_view, session)
    halves = sorted(hub.wire_ids - {branch.id})
    survivor = session.layout.wires[halves[0]]
    expected_path = list(survivor.path)
    command = MacroCommand(
        [
            RemoveWireCommand(branch.id),
            MacroCommand([RemoveWireCommand(halves[1])]),
        ]
    )
    before_ids = {w.id for w in session.layout.wires}
    assert session.edit_controller.execute_command(command)
    assert len(session.layout.wires) == 1
    assert session.layout.wires[halves[0]].path == expected_path
    assert len(session.layout.knots[hub.id].wire_ids) == 1
    for _ in range(2):
        assert session.edit_controller.undo()
        assert {w.id for w in session.layout.wires} == before_ids
        assert len(session.layout.knots[hub.id].wire_ids) == 3
        assert session.edit_controller.redo()
        assert session.layout.wires[halves[0]].path == expected_path


def test_failed_macro_does_not_reduce_or_leak_pending_joint_cleanup(
    board_view, session
):
    from protoboard.domain.commands.base import (
        Command,
        CommandRejectedError,
        MacroCommand,
    )

    class Reject(Command):
        def apply(self, state):
            raise CommandRejectedError("test rejection")

        def revert(self, state):
            raise AssertionError("Rejected command must not be reverted")

    hub, branch = _branch(board_view, session)
    before = {w.id for w in session.layout.wires}
    assert not session.edit_controller.execute_command(
        MacroCommand([RemoveWireCommand(branch.id), Reject()])
    )
    assert {w.id for w in session.layout.wires} == before
    assert len(session.layout.knots[hub.id].wire_ids) == 3
    assert session.edit_controller.execute_command(RemoveWireCommand(branch.id))
    assert len(session.layout.wires) == 1
    assert session.edit_controller.undo()
    assert {w.id for w in session.layout.wires} == before


def test_persistent_two_wire_joint_survives_loading(board_view, session, tmp_path):
    hub, branch = _branch(board_view, session)
    assert session.edit_controller.execute_command(
        SetWirePinPropertiesCommand(hub.id, "joint", False)
    )
    assert session.edit_controller.execute_command(RemoveWireCommand(branch.id))
    save_project(
        tmp_path,
        session.board,
        session.layout,
        session.schematic,
        instances=session.instances,
    )
    layout = load_project(tmp_path)[1]
    assert len(layout.wires) == 2
    assert layout.knots[hub.id].auto is False
    assert len(layout.knots[hub.id].wire_ids) == 2
