# SPDX-License-Identifier: MIT
"""Routing to/from existing conductors must create structural T-junctions."""

import pytest

from protoboard.domain.layout.knot import JointKnot, WirePinKnot
from protoboard.domain.layout.wire import Fragment
from protoboard.geometry import Point
from protoboard.gui.tools.gui_tools import RouteTool
from tests.gui.input_helpers import pointer
from tests.unit.test_add_wire_endpoint_merge import _net_with, _place_pin_at


def _through_wire(session, insulated, side, sparse=False):
    _place_pin_at(session, "J1", Point(0.5, 0.5))
    _place_pin_at(session, "J2", Point(4.5, 0.5))
    session.invalidate_graph()
    wire_id = session.edit_controller.add_wire(
        [Point(0.5, 0.5), Point(4.5, 0.5)], insulated=insulated, side=side
    )
    assert wire_id is not None
    if sparse:
        session.layout.replace_wire_fragments(
            wire_id, [Fragment([Point(0.5, 0.5), Point(4.5, 0.5)], side)]
        )
        session.invalidate_graph()
    return session.layout.wires[wire_id]


def _assert_hub(session, point, degree):
    hubs = [
        knot
        for knot in session.layout.knots.values()
        if isinstance(knot, (JointKnot, WirePinKnot)) and knot.position == point
    ]
    assert len(hubs) == 1
    assert len(hubs[0].wire_ids) == degree
    for knot in session.layout.knots.values():
        assert knot.wire_ids == frozenset(
            wire.id
            for wire in session.layout.wires
            if knot.id in (wire.a.id, wire.b.id)
        )


@pytest.mark.parametrize("through_insulated", [False, True])
@pytest.mark.parametrize("incoming_insulated", [False, True])
@pytest.mark.parametrize("start_at_join", [False, True])
@pytest.mark.parametrize("side", ["top", "bottom"])
@pytest.mark.parametrize("sparse", [False, True])
def test_routing_at_existing_wire_pad_splits_and_roundtrips(
    board_view,
    session,
    through_insulated,
    incoming_insulated,
    start_at_join,
    side,
    sparse,
) -> None:
    original = _through_wire(session, through_insulated, side, sparse)
    original_path = list(original.path)
    join = Point(2.5, 0.5)
    free = Point(2.5, 1.5)
    points = [join, free] if start_at_join else [free, join]
    tool = RouteTool(insulated=incoming_insulated, side=side)
    board_view.set_tool(tool)
    for point in points:
        tool.on_press(pointer(point.x, point.y))
    assert tool.commit_op()
    assert len(session.layout.wires) == 3
    _assert_hub(session, join, 3)
    hub = next(
        k
        for k in session.layout.knots.values()
        if isinstance(k, JointKnot) and k.position == join
    )
    assert hub.auto is True
    expected_ids = {wire.id for wire in session.layout.wires}
    assert set(session.cached_wire_net_map().values()) == set(session.schematic.nets)
    for _ in range(2):
        assert session.edit_controller.undo()
        assert len(session.layout.wires) == 1
        assert session.layout.wires[original.id].path == original_path
        assert session.edit_controller.redo()
        assert {wire.id for wire in session.layout.wires} == expected_ids
        _assert_hub(session, join, 3)


@pytest.mark.parametrize("start_at_join", [False, True])
def test_autorouted_leg_attaches_at_existing_wire_pad(
    board_view, session, start_at_join
) -> None:
    _through_wire(session, True, "bottom")
    join, free = Point(2.5, 0.5), Point(2.5, 3.5)
    tool = RouteTool(insulated=True)
    board_view.set_tool(tool)
    for point in ([join, free] if start_at_join else [free, join]):
        tool.on_press(pointer(point.x, point.y))
    assert tool.commit_op()
    assert len(session.layout.wires) == 3
    _assert_hub(session, join, 3)


@pytest.mark.parametrize("join_x", [1.5, 2.5, 3.5])
@pytest.mark.parametrize("side", ["top", "bottom"])
def test_join_uses_local_fragment_side_and_preserves_other_fragments(
    board_view, session, join_x, side
) -> None:
    original = _through_wire(session, True, "top")
    fragments = [
        Fragment([Point(0.5, 0.5), Point(1.5, 0.5)], "top"),
        Fragment([Point(1.5, 0.5), Point(2.5, 0.5), Point(3.5, 0.5)], "bottom"),
        Fragment([Point(3.5, 0.5), Point(4.5, 0.5)], "top"),
    ]
    session.layout.replace_wire_fragments(original.id, fragments)
    session.invalidate_graph()
    tool = RouteTool(insulated=True, side=side)
    board_view.set_tool(tool)
    tool.on_press(pointer(join_x, 1.5))
    tool.on_press(pointer(join_x, 0.5))
    assert tool.commit_op()
    assert len(session.layout.wires) == 3
    _assert_hub(session, Point(join_x, 0.5), 3)
    assert session.edit_controller.undo()
    restored = session.layout.wires[original.id]
    assert [(f.path, f.side) for f in restored.fragments] == [
        (f.path, f.side) for f in fragments
    ]
    assert session.edit_controller.redo()
    assert len(session.layout.wires) == 3
    _assert_hub(session, Point(join_x, 0.5), 3)


def test_both_endpoints_split_the_same_existing_wire(board_view, session) -> None:
    original = _through_wire(session, False, "bottom", sparse=True)
    tool = RouteTool(insulated=True)
    board_view.set_tool(tool)
    for x, y in [(1.5, 0.5), (1.5, 1.5), (2.5, 1.5), (3.5, 1.5), (3.5, 0.5)]:
        tool.on_press(pointer(x, y))
    assert tool.commit_op()
    assert len(session.layout.wires) == 4
    _assert_hub(session, Point(1.5, 0.5), 3)
    _assert_hub(session, Point(3.5, 0.5), 3)
    for _ in range(2):
        assert session.edit_controller.undo()
        assert len(session.layout.wires) == 1
        assert session.layout.wires[original.id].path == [
            Point(0.5, 0.5),
            Point(4.5, 0.5),
        ]
        assert session.edit_controller.redo()
        assert len(session.layout.wires) == 4
        _assert_hub(session, Point(1.5, 0.5), 3)
        _assert_hub(session, Point(3.5, 0.5), 3)


def test_incoming_wire_uses_its_last_fragment_side_at_join(board_view, session) -> None:
    _through_wire(session, True, "bottom")
    tool = RouteTool(insulated=True, side="top")
    board_view.set_tool(tool)
    tool.on_press(pointer(2.5, 2.5))
    tool.on_press(pointer(2.5, 1.5))
    tool._set_side("bottom")
    tool.on_press(pointer(2.5, 0.5))
    assert tool.commit_op()
    assert len(session.layout.wires) == 3
    _assert_hub(session, Point(2.5, 0.5), 3)
    assert any(
        [f.side for f in w.fragments] == ["top", "bottom"] for w in session.layout.wires
    )


def test_another_branch_reuses_hub_without_splitting_again(board_view, session) -> None:
    _through_wire(session, True, "bottom")
    tool = RouteTool(insulated=True)
    board_view.set_tool(tool)
    for free in [Point(2.5, 1.5), Point(3.5, 1.5)]:
        tool.on_press(pointer(free.x, free.y))
        tool.on_press(pointer(2.5, 0.5))
        assert tool.commit_op()
    assert len(session.layout.wires) == 4
    _assert_hub(session, Point(2.5, 0.5), 4)
    assert session.edit_controller.undo()
    assert len(session.layout.wires) == 3
    _assert_hub(session, Point(2.5, 0.5), 3)
    assert session.edit_controller.redo()
    _assert_hub(session, Point(2.5, 0.5), 4)


def test_cancel_leaves_original_wire_and_topology_intact(board_view, session) -> None:
    original = _through_wire(session, False, "bottom", sparse=True)
    knots = dict(session.layout.knots)
    tool = RouteTool()
    board_view.set_tool(tool)
    tool.on_press(pointer(2.5, 0.5))
    tool.on_press(pointer(2.5, 1.5))
    assert tool.cancel_op()
    assert list(session.layout.wires) == [original]
    assert original.path == [Point(0.5, 0.5), Point(4.5, 0.5)]
    assert session.layout.knots == knots


@pytest.mark.parametrize("side", ["top", "bottom"])
@pytest.mark.parametrize("insulated", [False, True])
def test_commit_creates_terminal_wire_pin_and_roundtrips(
    board_view, session, side, insulated
) -> None:
    start, end = Point(0.5, 0.5), Point(1.5, 0.5)
    pin = _place_pin_at(session, "J1", start)
    _net_with(session, "signal", (pin, 1))
    session.invalidate_graph()
    tool = RouteTool(insulated=insulated, side=side)
    board_view.set_tool(tool)
    for point in (start, end):
        tool.on_press(pointer(point.x, point.y))
    assert not any(isinstance(k, WirePinKnot) for k in session.layout.knots.values())
    assert tool.commit_op()
    wire = session.layout.wires[-1]
    terminal = session.layout.knots[wire.b.id]
    assert isinstance(terminal, WirePinKnot)
    assert terminal.position == end
    assert terminal.net_id == session.cached_wire_net_map()[wire.id]
    for _ in range(2):
        assert session.edit_controller.undo()
        assert not session.layout.wires
        assert terminal.id not in session.layout.knots
        assert session.edit_controller.redo()
        restored = session.layout.knots[terminal.id]
        assert isinstance(restored, WirePinKnot)
        assert restored.net_id == terminal.net_id


def test_commit_on_existing_wire_creates_auto_joint_at_hub(board_view, session) -> None:
    original = _through_wire(session, True, "bottom")
    tool = RouteTool(insulated=True)
    board_view.set_tool(tool)
    tool.on_press(pointer(2.5, 1.5))
    tool.on_press(pointer(2.5, 0.5))
    assert tool.commit_op()
    terminals = [
        k
        for k in session.layout.knots.values()
        if isinstance(k, JointKnot) and k.position == Point(2.5, 0.5)
    ]
    assert len(terminals) == 1
    assert terminals[0].auto is True
    assert terminals[0].position == Point(2.5, 0.5)
    assert len(terminals[0].wire_ids) == 3
    for _ in range(2):
        assert session.edit_controller.undo()
        assert list(session.layout.wires) == [original]
        assert not any(
            isinstance(k, WirePinKnot) for k in session.layout.knots.values()
        )
        assert session.edit_controller.redo()
        assert isinstance(session.layout.knots[terminals[0].id], JointKnot)


def test_commit_on_component_pin_does_not_create_wire_pin(board_view, session) -> None:
    _place_pin_at(session, "J1", Point(1.5, 0.5))
    session.invalidate_graph()
    tool = RouteTool()
    board_view.set_tool(tool)
    tool.on_press(pointer(0.5, 0.5))
    tool.on_press(pointer(1.5, 0.5))
    assert tool.commit_op()
    assert not any(isinstance(k, WirePinKnot) for k in session.layout.knots.values())


def test_orphan_autoroute_creates_only_last_clicked_wire_pin(
    board_view, session
) -> None:
    tool = RouteTool(insulated=True)
    board_view.set_tool(tool)
    for x, y in [(0.5, 0.5), (0.5, 3.5), (1.5, 3.5)]:
        tool.on_press(pointer(x, y))
    tool.command_table()["route-tool.action.back"]()
    assert tool.commit_op()
    terminals = [k for k in session.layout.knots.values() if isinstance(k, WirePinKnot)]
    assert len(terminals) == 1
    assert terminals[0].position == Point(0.5, 3.5)
    assert terminals[0].net_id is None
    assert session.edit_controller.undo()
    assert not session.layout.wires
    assert not session.layout.knots
    assert session.edit_controller.redo()
    assert isinstance(session.layout.knots[terminals[0].id], WirePinKnot)


def test_routing_to_existing_wire_pin_preserves_it(board_view, session) -> None:
    tool = RouteTool()
    board_view.set_tool(tool)
    for x, y in [(0.5, 0.5), (1.5, 0.5)]:
        tool.on_press(pointer(x, y))
    assert tool.commit_op()
    original = next(
        k for k in session.layout.knots.values() if isinstance(k, WirePinKnot)
    )
    for x, y in [(1.5, 1.5), (1.5, 0.5)]:
        tool.on_press(pointer(x, y))
    assert tool.commit_op()
    terminals = [k for k in session.layout.knots.values() if isinstance(k, WirePinKnot)]
    assert len(terminals) == 1
    assert terminals[0].id == original.id
    assert len(terminals[0].wire_ids) == 2
    assert session.edit_controller.undo()
    assert session.layout.knots[original.id].wire_ids == original.wire_ids
    assert session.edit_controller.redo()
    assert len(session.layout.knots[original.id].wire_ids) == 2
