"""Package replacement is a floating, undoable transaction."""

from pathlib import Path

import pytest

from protoboard.domain.components.instance import ComponentInstance
from protoboard.domain.layout.layout import ROOT_GROUP_ID
from protoboard.domain.layout.placement import ComponentPlacement
from protoboard.geometry import Point
from protoboard.headless_session import HeadlessSession
from protoboard.services.library.loader import load_library
from tests.unit.test_edit_controller_armed_transform import _perfboard


def make_package_session(tmp_path: Path):
    (tmp_path / "parts.yaml").write_text("""
components:
- name: U
  pins: {meta: [A, B]}
  package_options:
  - name: Small
    package:
      shape: prism
      dims: {lx: 1, ly: 1}
      leads: {direction: [0, 0, -1], body_offset: [[2.5, 0]], board_offset: default}
  - name: Large
    package:
      shape: prism
      dims: {lx: 10, ly: 5}
      leads: {direction: [0, 0, -1], body_offset: [[2.5, 0]], board_offset: default}
  - name: Wide
    package:
      shape: prism
      dims: {lx: 1, ly: 1}
      leads: {direction: [0, 0, -1], body_offset: [[5, 0]], board_offset: default}
""")
    session = HeadlessSession(
        board=_perfboard(20, 20), library=load_library([tmp_path])
    )
    definition = session.components["U"]
    inst = ComponentInstance.new("U", "U1", "").bind(
        definition, session.package_families
    )
    session.instances[inst.id] = inst
    session.layout.placements[inst.id] = ComponentPlacement(
        inst.id, Point(3.5, 3.5), 0, "top"
    )
    return session, inst.id, definition.package_options[1].ref


@pytest.fixture
def package_session(tmp_path: Path, qapp):
    return make_package_session(tmp_path)


def begin(session, cid, target):
    return session.edit_controller.begin_package_change(
        cid, target, active_group_id=ROOT_GROUP_ID
    )


def test_clear_change_preserves_live_state_until_accept_and_undo(package_session):
    session, cid, target = package_session
    original = session.instances[cid]
    operation = begin(session, cid, target)
    assert operation.preview_instances()[cid].package_variant == target
    assert session.instances[cid] is original
    assert operation.can_commit()
    session.edit_controller.accept_transform()
    assert session.edit_controller.armed_transform is None
    assert session.instances[cid].package_variant == target
    assert session.instances[cid].pin_identities is original.pin_identities
    session.stack.undo(session)
    assert session.instances[cid].package_variant is None
    session.stack.redo(session)
    assert session.instances[cid].package_variant == target


def test_collision_stays_floating_then_move_and_accept(package_session):
    session, cid, target = package_session
    neighbor = ComponentInstance.new("U", "U2", "").bind(
        session.components["U"], session.package_families
    )
    session.instances[neighbor.id] = neighbor
    session.layout.placements[neighbor.id] = ComponentPlacement(
        neighbor.id, Point(5.5, 3.5), 0, "top"
    )
    operation = begin(session, cid, target)
    assert not operation.can_commit()
    session.edit_controller.accept_transform()
    assert session.edit_controller.armed_transform is operation
    assert not session.stack.can_undo()
    session.edit_controller.move_armed(0, 4)
    assert operation.can_commit()
    session.edit_controller.accept_transform()
    assert session.instances[cid].package_variant == target
    assert session.layout.placements[cid].position == Point(3.5, 7.5)
    session.stack.undo(session)
    assert session.instances[cid].package_variant is None
    assert session.layout.placements[cid].position == Point(3.5, 3.5)
    assert not session.stack.can_undo()


def test_cancel_has_no_model_or_history_effect(package_session):
    session, cid, target = package_session
    original = session.instances[cid]
    begin(session, cid, target)
    session.edit_controller.move_armed(0, 4)
    session.edit_controller.cancel_transform()
    assert session.instances[cid] is original
    assert session.layout.placements[cid].position == Point(3.5, 3.5)
    assert not session.stack.can_undo()


def test_validation_failure_keeps_floating(package_session, monkeypatch):
    session, cid, target = package_session
    operation = begin(session, cid, target)

    def broken(*args, **kwargs):
        raise ValueError("failed collision validation")

    monkeypatch.setattr(session, "package_change_conflicts", broken)
    assert not operation.can_commit()
    session.edit_controller.accept_transform()
    assert session.edit_controller.armed_transform is operation
    assert session.instances[cid].package_variant is None


@pytest.mark.parametrize("moving_start", [False, True])
def test_pin_spacing_change_moves_only_attached_endpoint_and_roundtrips(
    package_session, moving_start
):
    from uuid import uuid4

    from protoboard.domain.layout.knot import PinKnot, WirePinKnot
    from protoboard.domain.layout.wire import KnotRef, Wire
    from protoboard.domain.schematic.net import Net
    from protoboard.services.recording.serialization import (
        deserialize_command,
        serialize_command,
    )

    session, cid, _ = package_session
    instance = session.instances[cid]
    target = session.components["U"].package_options[2].ref
    instance.build_pin_identities(session.components["U"])
    pin = instance.pin_ref(2)
    net = Net(id=uuid4(), name="signal", pins={pin})
    session.schematic.nets[net.id] = net
    identity = instance.pin_identities[2]
    identity.net_id = net.id
    wid = uuid4()
    knot = PinKnot(uuid4(), pin, frozenset({wid}))
    fixed = WirePinKnot(uuid4(), Point(8.5, 3.5), net.id, frozenset({wid}))
    session.layout.knots.update({knot.id: knot, fixed.id: fixed})
    session.layout.pin_knots[pin] = knot.id
    original_path = [Point(4.5, 3.5), fixed.position]
    if not moving_start:
        original_path.reverse()
    wire = Wire(
        id=wid,
        path=original_path,
        side="bottom",
        a=KnotRef(knot.id if moving_start else fixed.id),
        b=KnotRef(fixed.id if moving_start else knot.id),
    )
    session.layout.wires.append(wire)
    session.invalidate_graph()
    operation = begin(session, cid, target)
    expected = list(original_path)
    expected[0 if moving_start else -1] = Point(5.5, 3.5)
    assert operation.preview_layout().wires[wid].path == expected
    assert session.layout.wires[wid].path == original_path
    assert operation.can_commit()
    command = operation._build_commit_command(operation._classify())
    recorded = serialize_command(command)
    session.edit_controller.accept_transform()
    assert session.layout.wires[wid].path == expected
    assert session.instances[cid].pin_identities[2] is identity
    assert session.schematic.nets[net.id].pins == {pin}
    session.stack.undo(session)
    assert session.layout.wires[wid].path == original_path
    assert session.instances[cid].package_variant is None
    assert session.layout.knots[fixed.id].position == fixed.position
    replay = deserialize_command(recorded)
    session.stack.execute(replay, session)
    assert session.layout.wires[wid].path == expected
    assert session.instances[cid].package_variant == target


def test_same_package_is_noop_and_rejected_execution_remains_floating(package_session):
    session, cid, target = package_session
    operation = begin(session, cid, None)
    assert not operation._is_transformed()
    session.edit_controller.accept_transform()
    assert not session.stack.can_undo()
    operation = begin(session, cid, target)
    operation._execute = lambda command: False
    session.edit_controller.accept_transform()
    assert session.edit_controller.armed_transform is operation
    assert session.instances[cid].package_variant is None


def test_collapsed_wire_is_pending_until_component_moves(package_session):
    from uuid import uuid4

    from protoboard.domain.layout.knot import PinKnot, WirePinKnot
    from protoboard.domain.layout.wire import KnotRef, Wire

    session, cid, _ = package_session
    target = session.components["U"].package_options[2].ref
    pin = PinKnot(uuid4(), session.instances[cid].pin_ref(2))
    fixed = WirePinKnot(uuid4(), Point(5.5, 3.5), None)
    session.layout.knots.update({pin.id: pin, fixed.id: fixed})
    wire = Wire(
        id=uuid4(),
        path=[Point(4.5, 3.5), fixed.position],
        side="bottom",
        a=KnotRef(pin.id),
        b=KnotRef(fixed.id),
    )
    session.layout.wires.append(wire)
    operation = begin(session, cid, target)
    assert not operation.can_commit()
    session.edit_controller.accept_transform()
    assert session.edit_controller.armed_transform is operation
    session.edit_controller.move_armed(0, 2)
    assert operation.can_commit()
    session.edit_controller.accept_transform()
    assert session.layout.wires[wire.id].path == [Point(5.5, 5.5), fixed.position]


def test_saving_preview_keeps_committed_package_and_accepted_change_reloads(
    package_session, tmp_path, monkeypatch
):
    from protoboard.services.persistence import project_yaml

    session, cid, target = package_session
    monkeypatch.setattr(project_yaml, "_library_for_migration", session.library)
    monkeypatch.setattr(
        project_yaml, "_families_for_migration", session.package_families
    )
    operation = begin(session, cid, target)
    session.edit_controller.move_armed(0, 4)
    path = tmp_path / "project"

    def save():
        project_yaml.save_project(
            path, session.board, session.layout, session.schematic, session.instances
        )

    save()
    _, layout, _, instances, *_ = project_yaml.load_project(path)
    assert instances[cid].package_variant is None
    assert layout.placements[cid].position == Point(3.5, 3.5)
    assert operation.can_commit()
    session.edit_controller.accept_transform()
    save()
    _, layout, _, instances, *_ = project_yaml.load_project(path)
    assert instances[cid].package_variant == target
    assert (
        instances[cid].resolved_package() == session.instances[cid].resolved_package()
    )
    assert layout.placements[cid].position == Point(3.5, 7.5)
