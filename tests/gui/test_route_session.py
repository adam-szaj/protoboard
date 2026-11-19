# SPDX-License-Identifier: MIT
"""Interactive routing keeps click history independently of generated vertices."""

import uuid
from types import SimpleNamespace

import pytest

from protoboard.controller.tools.route_tool import ACT_SIDE_BOTTOM, ACT_SIDE_TOP
from protoboard.geometry import Point
from protoboard.gui.tools.gui_tools import RouteTool
from tests.gui.input_helpers import pointer


def _place_pins(session):
    from tests.unit._autoroute_invariants import sil_families
    from tests.unit.test_wire_net_resolver import _defn, _inst, _placement

    session.components["R"] = _defn()
    session.package_families.update(sil_families(_defn()))
    for x in (0.5, 2.5):
        instance = _inst(f"R{x}")
        session.instances[instance.id] = instance
        session.layout.placements[instance.id] = _placement(instance.id, x, 0.5)
    session.invalidate_graph()


@pytest.mark.parametrize("autoroute", [False, True])
def test_crossing_changes_side_and_returns_at_first_safe_pad(
    board_view, session, monkeypatch, autoroute
) -> None:
    session.edit_controller.add_wire(
        [Point(0.5, 1.5), Point(1.5, 0.5)], insulated=False, side="bottom"
    )
    target = Point(2.5, 2.5) if autoroute else Point(1.5, 1.5)
    if autoroute:
        monkeypatch.setattr(
            session.edit_controller,
            "find_paths",
            lambda **kwargs: [
                SimpleNamespace(path=[(Point(n, n), "top") for n in (0.5, 1.5, 2.5)])
            ],
        )
    else:
        monkeypatch.setattr(
            session.edit_controller,
            "find_paths",
            lambda **kwargs: pytest.fail("adjacent click must not run A*"),
        )
    tool = RouteTool()
    board_view.set_tool(tool)
    tool.on_press(pointer(0.5, 0.5))
    tool.on_press(pointer(target.x, target.y))
    assert tool._legs[0].path[:4] == [
        (Point(0.5, 0.5), "bottom"),
        (Point(0.5, 0.5), "top"),
        (Point(1.5, 1.5), "top"),
        (Point(1.5, 1.5), "bottom"),
    ]
    assert tool.commit_op()
    routed = session.layout.wires[-1]
    assert routed.fragments[0].side == "top"
    if autoroute:
        assert routed.fragments[-1].side == "bottom"


def test_pin_pads_split_wires_but_commit_and_undo_are_atomic(
    board_view, session
) -> None:
    _place_pins(session)
    tool = RouteTool()
    board_view.set_tool(tool)
    for x in (0.5, 1.5, 2.5, 3.5):
        tool.on_press(pointer(x, 0.5))
    assert not session.layout.wires
    assert tool.commit_op()
    assert len(session.layout.wires) == 3
    assert len(session.schematic.nets) == 1
    assert len(next(iter(session.schematic.nets.values())).pins) == 4
    session.edit_controller.undo()
    assert not session.layout.wires
    assert not session.schematic.nets
    session.edit_controller.redo()
    assert len(session.layout.wires) == 3
    assert len(session.schematic.nets) == 1


def test_cancel_discards_all_pin_to_pin_sections(board_view, session) -> None:
    _place_pins(session)
    tool = RouteTool()
    board_view.set_tool(tool)
    for x in (0.5, 1.5, 2.5, 3.5):
        tool.on_press(pointer(x, 0.5))
    tool.cancel_op()
    assert not tool._points
    assert not session.layout.wires
    assert not session.schematic.nets
    assert not session.stack.can_undo()


def test_altback_returns_to_previous_pin_and_crosses_wire_boundary(
    board_view, session
) -> None:
    _place_pins(session)
    tool = RouteTool()
    board_view.set_tool(tool)
    for x, y in ((0.5, 0.5), (1.5, 0.5), (1.5, 1.5), (2.5, 1.5)):
        tool.on_press(pointer(x, y))
    tool.command_table()["route-tool.action.altback"]()
    assert tool._points == [Point(0.5, 0.5), Point(1.5, 0.5)]
    tool.command_table()["route-tool.action.altback"]()
    assert tool._points == [Point(0.5, 0.5)]


def test_distant_click_uses_pathfinder_and_back_removes_whole_leg(
    board_view, session, monkeypatch
) -> None:
    calls = []

    def find_paths(**kwargs):
        calls.append(kwargs)
        return [
            SimpleNamespace(path=[(Point(x, 0.5), "bottom") for x in (0.5, 1.5, 2.5)])
        ]

    monkeypatch.setattr(session.edit_controller, "find_paths", find_paths)
    tool = RouteTool()
    board_view.set_tool(tool)
    tool.on_press(pointer(0.5, 0.5))
    tool.on_press(pointer(2.5, 0.5))
    assert len(calls) == 1
    assert calls[0]["targets"] == [Point(2.5, 0.5)]
    assert len(tool.preview._segments) == 2
    tool.command_table()["route-tool.action.back"]()
    assert tool._points == [Point(0.5, 0.5)]
    assert not tool.preview._segments


def test_failed_path_does_not_accept_click(board_view, session, monkeypatch) -> None:
    monkeypatch.setattr(session.edit_controller, "find_paths", lambda **kwargs: [])
    tool = RouteTool()
    board_view.set_tool(tool)
    tool.on_press(pointer(0.5, 0.5))
    tool.on_press(pointer(3.5, 0.5))
    assert tool._points == [Point(0.5, 0.5)]
    assert not session.layout.wires


def test_crossing_blocked_on_both_sides_rejects_click(board_view, session) -> None:
    for side in ("top", "bottom"):
        session.edit_controller.add_wire(
            [Point(0.5, 1.5), Point(1.5, 0.5)], insulated=False, side=side
        )
    tool = RouteTool()
    board_view.set_tool(tool)
    tool.on_press(pointer(0.5, 0.5))
    tool.on_press(pointer(1.5, 1.5))
    assert tool._points == [Point(0.5, 0.5)]
    assert not tool._legs


def test_altback_can_stop_at_pin_inside_autorouted_leg(
    board_view, session, monkeypatch
) -> None:
    from protoboard.domain.schematic.net import Net, PinRef

    _place_pins(session)
    net_id = uuid.uuid4()
    session.schematic.nets[net_id] = Net(
        id=net_id,
        name="Route",
        pins={
            PinRef(cid, number)
            for cid in session.layout.placements
            for number, _ in session.iter_pin_positions(cid)
        },
    )
    session.invalidate_graph()
    monkeypatch.setattr(
        session.edit_controller,
        "find_paths",
        lambda **kwargs: [
            SimpleNamespace(
                path=[(Point(x, 0.5), "bottom") for x in (0.5, 1.5, 2.5, 3.5)]
            )
        ],
    )
    tool = RouteTool()
    board_view.set_tool(tool)
    tool.on_press(pointer(0.5, 0.5))
    tool.on_press(pointer(3.5, 0.5))
    tool.command_table()["route-tool.action.altback"]()
    assert tool._points == [Point(0.5, 0.5), Point(2.5, 0.5)]
    tool.command_table()["route-tool.action.back"]()
    assert tool._points == [Point(0.5, 0.5)]


def test_back_binding_can_be_changed(board_view, session) -> None:
    from PySide6.QtCore import Qt

    from tests.gui.input_helpers import key_inp

    tool = RouteTool()
    board_view.set_tool(tool)
    board_view.keymap.set_override("route-tool.action.back", "Q")
    tool.on_press(pointer(0.5, 0.5))
    tool.on_press(pointer(1.5, 0.5))
    assert not tool.wants_key(key_inp(Qt.Key.Key_Backspace))
    assert tool.wants_key(key_inp(Qt.Key.Key_Q))
    assert not tool.on_key(key_inp(Qt.Key.Key_Backspace))
    assert tool.on_key(key_inp(Qt.Key.Key_Q))
    assert tool._points == [Point(0.5, 0.5)]


def test_toggle_side_claims_its_rebound_shortcut(board_view) -> None:
    from PySide6.QtCore import Qt

    from tests.gui.input_helpers import key_inp

    tool = RouteTool()
    board_view.set_tool(tool)
    assert tool.wants_key(key_inp(Qt.Key.Key_F))
    assert tool.on_key(key_inp(Qt.Key.Key_F))
    assert tool._side == "top"
    assert tool.on_key(key_inp(Qt.Key.Key_B))
    board_view.keymap.set_override("route-tool.action.side_toggle", "V")
    assert tool.wants_key(key_inp(Qt.Key.Key_V))
    assert tool.on_key(key_inp(Qt.Key.Key_V))
    assert tool._side == "top"


def test_real_autorouter_routes_a_distant_click(board_view, session) -> None:
    tool = RouteTool()
    board_view.set_tool(tool)
    tool.on_press(pointer(0.5, 0.5))
    tool.on_press(pointer(4.5, 3.5))
    assert len(tool._points) == 2
    assert len(tool._legs[0].path) > 2
    assert tool.commit_op()
    assert session.layout.wires[0].path[-1] == Point(4.5, 3.5)


def test_rejected_net_merge_rolls_back_all_session_wires_and_net_changes(
    board_view, session
) -> None:
    from protoboard.domain.layout.wire_utils import find_pin_at
    from protoboard.domain.schematic.net import Net, PinRef

    _place_pins(session)
    pin = find_pin_at(
        Point(3.5, 0.5),
        layout=session.layout,
        instances=session.instances,
        components=session.components,
    )
    assert pin is not None
    net_id = uuid.uuid4()
    pins = {PinRef(pin.component_id, pin.pin_number)}
    session.schematic.nets[net_id] = Net(id=net_id, name="Existing", pins=pins)
    session.invalidate_graph()
    tool = RouteTool(merge_prompt=lambda a, b: None)
    board_view.set_tool(tool)
    for x in (0.5, 1.5, 2.5, 3.5):
        tool.on_press(pointer(x, 0.5))
    assert not tool.commit_op()
    assert tool.has_pending_op()
    assert not session.layout.wires
    assert set(session.schematic.nets) == {net_id}
    assert session.schematic.nets[net_id].pins == pins
    assert not session.stack.can_undo()


def test_manual_side_changes_apply_only_to_future_segments(board_view, session) -> None:
    tool = RouteTool()
    board_view.set_tool(tool)
    tool.on_press(pointer(0.5, 0.5))
    tool.on_press(pointer(1.5, 0.5))
    tool.command_table()[ACT_SIDE_TOP]()
    tool.on_press(pointer(2.5, 0.5))
    tool.command_table()[ACT_SIDE_BOTTOM]()
    assert tool.commit_op()
    assert len(session.layout.wires) == 1
    assert [f.side for f in session.layout.wires[0].fragments] == ["bottom", "top"]
    session.edit_controller.undo()
    assert not session.layout.wires
    session.edit_controller.redo()
    assert len(session.layout.wires) == 1
    assert [f.side for f in session.layout.wires[0].fragments] == ["bottom", "top"]


def test_session_with_pin_boundaries_remains_recordable(board_view, session) -> None:
    from protoboard.services.recording.serialization import (
        deserialize_command,
        serialize_command,
    )

    _place_pins(session)
    tool = RouteTool()
    board_view.set_tool(tool)
    for x in (0.5, 1.5, 2.5, 3.5):
        tool.on_press(pointer(x, 0.5))
    assert tool.commit_op()
    record = serialize_command(session.stack._undo[-1])
    assert record["type"] == "macro"
    command = deserialize_command(record)
    session.edit_controller.undo()
    command.apply(session)
    assert len(session.layout.wires) == 3
