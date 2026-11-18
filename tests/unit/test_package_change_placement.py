"""Flexible replacement falls back to anchor and lead placement atomically."""

from dataclasses import replace
from uuid import uuid4

import pytest

from protoboard.domain.components.package.bend import PinBendSpec
from protoboard.domain.layout.group import ComponentGroup
from protoboard.domain.layout.knot import PinKnot, WirePinKnot
from protoboard.domain.layout.placement import pin_world_position
from protoboard.domain.layout.wire import KnotRef, Wire
from protoboard.geometry import Point, Transform2D, Vector
from tests.unit.test_package_change_operation import begin, make_package_session


def make_flexible_session(tmp_path, *, minimum=2):
    session, cid, _ = make_package_session(tmp_path)
    target = session.components["U"].package_options[2].ref
    family_id, variant_id = target.rsplit("/", 1)
    family = session.package_families[family_id]
    variant = family.get_variant(variant_id)
    package = replace(
        variant.package,
        leads=replace(variant.package.leads, board_offset=(Vector(2.2, 0),)),
        bendable_pins={2: PinBendSpec(min_reach=minimum, max_reach=4)},
    )
    session.package_families[family_id] = replace(
        family, variants=(replace(variant, package=package),)
    )
    return session, cid, target


def test_failed_fit_requires_anchor_then_legal_pin_before_accept(tmp_path, qapp):
    session, cid, target = make_flexible_session(tmp_path)
    operation = begin(session, cid, target)
    assert operation.placement_pending
    assert not operation.can_commit()
    assert operation.placement_pin is None
    operation.place_anchor(Point(3.5, 7.5))
    assert operation.placement_pin == 2
    assert not operation.place_pin(Point(4.5, 7.5), confirm=True)
    assert operation.placement_pin == 2
    assert not operation.can_commit()
    assert operation.place_pin(Point(6.5, 7.5), confirm=False)
    assert not operation.can_commit()  # Hover never finishes a placement.
    assert operation.place_pin(Point(6.5, 7.5), confirm=True)
    assert not operation.placement_pending
    assert operation.can_commit()
    assert session.instances[cid].package_variant is None
    session.edit_controller.accept_transform()
    fp = session.instances[cid].resolved_footprint()
    assert pin_world_position(fp, session.layout.placements[cid], 2) == Point(6.5, 7.5)
    session.stack.undo(session)
    assert session.instances[cid].package_variant is None
    assert session.layout.placements[cid].position == Point(3.5, 3.5)
    session.stack.redo(session)
    assert session.instances[cid].package_variant == target
    assert pin_world_position(fp, session.layout.placements[cid], 2) == Point(6.5, 7.5)


@pytest.mark.parametrize("after_anchor", [False, True])
def test_cancel_during_lead_placement_preserves_live_state(
    tmp_path, qapp, after_anchor
):
    session, cid, target = make_flexible_session(tmp_path)
    operation = begin(session, cid, target)
    if after_anchor:
        operation.place_anchor(Point(3.5, 7.5))
        operation.place_pin(Point(6.5, 7.5), confirm=False)
    session.edit_controller.cancel_transform()
    assert session.instances[cid].package_variant is None
    assert session.layout.placements[cid].position == Point(3.5, 3.5)
    assert session.layout.placements[cid].pin_offsets == {}
    assert not session.stack.can_undo()


@pytest.mark.parametrize("cancel", [False, True])
@pytest.mark.parametrize("fits", [False, True])
def test_package_wires_follow_fit_result_atomically(tmp_path, qapp, cancel, fits):
    from protoboard.domain.schematic.net import Net

    session, cid, target = make_flexible_session(tmp_path, minimum=0.5 if fits else 2)
    instance = session.instances[cid]
    instance.build_pin_identities(session.components["U"])
    net = Net(id=uuid4(), name="signal", pins={instance.pin_ref(2)})
    session.schematic.nets[net.id] = net
    pin = PinKnot(uuid4(), session.instances[cid].pin_ref(2))
    end = WirePinKnot(uuid4(), Point(8.5, 3.5), net.id)
    session.layout.knots.update({pin.id: pin, end.id: end})
    session.layout.pin_knots[pin.pin] = pin.id
    wire = Wire(
        id=uuid4(),
        path=[Point(4.5, 3.5), end.position],
        side="bottom",
        a=KnotRef(pin.id),
        b=KnotRef(end.id),
    )
    session.layout.add_wire(wire)
    session.invalidate_graph()
    operation = begin(session, cid, target)
    assert (wire.id in operation.preview_layout().wires) == fits
    assert wire.id in session.layout.wires
    if not fits:
        operation.place_anchor(Point(3.5, 7.5))
        operation.place_pin(Point(6.5, 7.5), confirm=True)
    assert (wire.id in operation.preview_layout().wires) == fits
    if cancel:
        session.edit_controller.cancel_transform()
        assert wire.id in session.layout.wires
        assert not session.stack.can_undo()
        return
    assert operation.can_commit()
    session.edit_controller.accept_transform()
    assert (wire.id in session.layout.wires) == fits
    assert (end.id in session.layout.knots) == fits
    assert session.schematic.nets[net.id].pins == net.pins
    session.stack.undo(session)
    assert session.instances[cid].package_variant is None
    assert session.layout.wires[wire.id].path == wire.path
    assert session.layout.knots[end.id].position == end.position
    session.stack.redo(session)
    assert session.instances[cid].package_variant == target
    assert (wire.id in session.layout.wires) == fits


@pytest.mark.parametrize("rotation", [0, 90, 180, 270])
@pytest.mark.parametrize("side", ["top", "bottom"])
def test_manual_lead_placement_respects_reflected_group_and_side(
    tmp_path, qapp, rotation, side
):
    session, cid, target = make_flexible_session(tmp_path)
    local = session.layout.placements.local_get(cid)
    local.rotation, local.side = rotation, side
    group_id = uuid4()
    session.layout.groups[group_id] = ComponentGroup(
        group_id,
        "reflected",
        component_ids=frozenset({cid}),
        transform=Transform2D(0, 1, 1, 0, 0, 0),
    )
    session.invalidate_graph()
    operation = begin(session, cid, target)
    operation.place_anchor(Point(7.5, 7.5))
    assert operation.place_pin(Point(10.5, 7.5), confirm=True)
    assert operation.can_commit()
    session.edit_controller.accept_transform()
    footprint = session.instances[cid].resolved_footprint()
    placement = session.layout.placements[cid]
    assert pin_world_position(footprint, placement, 1) == Point(7.5, 7.5)
    assert pin_world_position(footprint, placement, 2) == Point(10.5, 7.5)
