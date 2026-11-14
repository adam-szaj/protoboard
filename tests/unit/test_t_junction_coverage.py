# SPDX-License-Identifier: MIT
"""T-junction safety must resolve nets through structural wire chains."""

import uuid

import pytest

from protoboard.domain.commands.component_cmds import (
    AddWireCommand,
    ConvertEndpointToWirePinCommand,
)
from protoboard.domain.layout.knot import WirePinKnot
from protoboard.domain.layout.wire import KnotRef, Wire
from protoboard.domain.layout.wire_utils import wire_net_id
from protoboard.geometry import Point
from tests.unit.test_add_wire_endpoint_merge import (
    _add,
    _net_with,
    _place_pin_at,
    _SchematicState,
    _State,
)


@pytest.mark.parametrize(
    "start, end, join, free",
    [
        ((0.5, 0.5), (4.5, 0.5), (2.5, 0.5), (2.5, 1.5)),
        ((0.5, 0.5), (0.5, 4.5), (0.5, 2.5), (1.5, 2.5)),
        ((0.5, 0.5), (4.5, 4.5), (2.5, 2.5), (2.5, 3.5)),
        ((0.5, 4.5), (4.5, 0.5), (2.5, 2.5), (2.5, 3.5)),
    ],
)
@pytest.mark.parametrize("reverse", [False, True])
def test_plain_add_splits_sparse_bare_segments_and_repeatedly_undoes(
    start, end, join, free, reverse
):
    state = _State()
    through = _add(state, [start, end], insulated=False).wire
    original = list(through.path)
    assert len(original) == 2
    incoming = _add(state, [join, free] if reverse else [free, join])
    assert len(state.layout.wires) == 3
    ids = {wire.id for wire in state.layout.wires}
    for _ in range(2):
        incoming.revert(state)
        assert len(state.layout.wires) == 1
        assert state.layout.wires[through.id].path == original
        incoming.apply(state)
        assert {wire.id for wire in state.layout.wires} == ids


def test_mid_segment_point_outside_board_pad_does_not_create_a_joint():
    state = _State()
    _add(state, [(0.5, 0.5), (4.5, 0.5)], insulated=False)
    command = _add(state, [(2.0, 1.5), (2.0, 0.5)])
    assert not command._splits
    assert len(state.layout.wires) == 2


def test_split_preserves_wire_pin_terminals_on_apply_undo_and_redo():
    state = _State()
    through = _add(state, [(0.5, 0.5), (4.5, 0.5)]).wire
    for endpoint in ("a", "b"):
        ConvertEndpointToWirePinCommand(
            wire_id=through.id, endpoint=endpoint, net_id=None
        ).apply(state)
    terminals = {through.a.id, through.b.id}
    command = _add(state, [(2.5, 1.5), (2.5, 0.5)])
    for _ in range(2):
        assert len(state.layout.wires) == 3
        assert all(
            isinstance(state.layout.knots[kid], WirePinKnot) for kid in terminals
        )
        assert all(len(state.layout.knots[kid].wire_ids) == 1 for kid in terminals)
        command.revert(state)
        assert len(state.layout.wires) == 1
        assert all(
            isinstance(state.layout.knots[kid], WirePinKnot) for kid in terminals
        )
        command.apply(state)


def test_named_wire_chain_is_not_treated_as_an_orphan_and_joined_to_foreign_net():
    state = _SchematicState()
    a = _place_pin_at(state, "A", Point(0.5, 0.5))
    b = _place_pin_at(state, "B", Point(4.5, 4.5))
    _net_with(state, "A", (a, 1))
    net_b = _net_with(state, "B", (b, 1))
    _add(state, [(0.5, 0.5), (2.5, 0.5), (4.5, 0.5)])
    named = _add(state, [(4.5, 4.5), (3.5, 3.5)]).wire
    tail = Wire(
        id=uuid.uuid4(),
        path=[Point(3.5, 3.5), Point(2.5, 2.5)],
        side="top",
        insulated=False,
        a=named.b,
        b=KnotRef(state.layout.create_joint_knot(Point(2.5, 2.5)).id),
    )
    state.layout.add_wire(tail)
    incoming = Wire(
        id=uuid.uuid4(),
        path=[Point(2.5, 2.5), Point(2.5, 0.5)],
        side="top",
        insulated=True,
        a=tail.b,
        b=KnotRef(state.layout.create_joint_knot(Point(2.5, 0.5)).id),
    )
    AddWireCommand(incoming).apply(state)
    assert (
        len(state.layout.wires) == 4
    ), "foreign-net chain must not split the through wire"
    assert (
        wire_net_id(
            tail,
            state.schematic,
            state.layout,
            state.instances,
            state.components,
            board=state.board,
        )
        == net_b
    )
