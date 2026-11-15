"""Package preview geometry and logical connectivity regressions."""

from uuid import uuid4

import pytest

from protoboard.domain.components.definition import (
    ComponentDefinition,
    MetaPin,
    PackageOption,
)
from protoboard.domain.components.instance import ComponentInstance
from protoboard.domain.components.package.generated_families import sil_family
from protoboard.domain.layout.knot import JointKnot, PinKnot
from protoboard.domain.layout.layout import Layout
from protoboard.domain.layout.package_change import (
    prepare_package_change,
    reconcile_package_wires,
)
from protoboard.domain.layout.placement import ComponentPlacement
from protoboard.domain.layout.wire import Fragment, KnotRef, Wire
from protoboard.geometry import Point, Vector


def scene(pin_map=None):
    family = sil_family(3)
    new_family = sil_family(4)
    assert new_family is not None
    assert family is not None
    definition = ComponentDefinition(
        name="Q",
        meta_pins=(MetaPin(("A",)), MetaPin(("B",))),
        package_options=(
            PackageOption(name="old", ref="sil-3/std", pin_map={1: (1,), 2: (2,)}),
            PackageOption(
                name="new",
                ref="sil-4/std",
                pin_map=pin_map if pin_map is not None else {1: (3, 1), 2: (2,)},
            ),
        ),
    )
    instance = ComponentInstance.new("Q", "Q1", "").bind(
        definition, {"sil-3": family, "sil-4": new_family}
    )
    instance.build_pin_identities(definition)
    layout = Layout()
    layout.placements[instance.id] = ComponentPlacement(
        instance.id, Point(0, 0), 0, "top", pin_offsets={1: Vector(0, 1)}
    )
    knot = PinKnot(uuid4(), instance.pin_ref(1))
    joint = JointKnot(uuid4(), Point(8, 0))
    layout.knots.update({knot.id: knot, joint.id: joint})
    wire = Wire(
        id=uuid4(),
        a=KnotRef(knot.id),
        b=KnotRef(joint.id),
        fragments=[
            Fragment([Point(0, 1), Point(4, 1), Point(4, 0)], "top"),
            Fragment([Point(4, 0), Point(8, 0)], "bottom"),
        ],
    )
    layout.wires.append(wire)
    return layout, {instance.id: instance}, instance.id, wire.id


def test_preview_preserves_identity_and_original_and_uses_first_mapped_pin():
    layout, instances, cid, wid = scene()
    foreign = Wire(id=uuid4(), path=list(layout.wires[wid].path))
    layout.wires.append(foreign)
    preview, candidates, affected = prepare_package_change(
        layout, instances, cid, "sil-4/std"
    )
    assert affected == frozenset({wid})
    assert candidates[cid].pin_identities is instances[cid].pin_identities
    assert candidates[cid].definition is instances[cid].definition
    assert preview.placements[cid].pin_offsets == {}
    assert layout.placements[cid].pin_offsets == {1: Vector(0, 1)}
    assert preview.wires[wid].path[0] == Point(0, 2)
    assert layout.wires[wid].path[0] == Point(0, 1)
    assert preview.wires[foreign.id].path == foreign.path
    assert [f.side for f in preview.wires[wid].fragments] == ["top", "bottom"]
    assert preview.wires[wid].path[-1] == Point(8, 0)


def test_reconciliation_restarts_from_original_geometry():
    layout, instances, cid, wid = scene()
    preview, candidates, _ = prepare_package_change(layout, instances, cid, "sil-4/std")
    for position in (Point(10, 7), Point(0, 0)):
        preview.placements[cid].position = position
        assert reconcile_package_wires(layout, preview, instances, candidates, cid) == {
            wid
        }
    fresh, _, _ = prepare_package_change(layout, instances, cid, "sil-4/std")
    assert preview.wires[wid].fragments == fresh.wires[wid].fragments
    for fragment in preview.wires[wid].fragments:
        for a, b in zip(fragment.path, fragment.path[1:]):
            assert a != b
            assert a.x == b.x or a.y == b.y or abs(a.x - b.x) == abs(a.y - b.y)


@pytest.mark.parametrize("pin_map", [{2: (1,)}, {1: (5,)}, {1: (1,), 2: (1,)}])
def test_rejects_impossible_connected_mapping(pin_map):
    layout, instances, cid, _ = scene(pin_map)
    with pytest.raises(ValueError, match="pin|mapping"):
        prepare_package_change(layout, instances, cid, "sil-4/std")


def test_rejects_unoffered_option_and_missing_network_pin():
    layout, instances, cid, _ = scene({1: (1,)})
    with pytest.raises(ValueError, match="package option"):
        prepare_package_change(layout, instances, cid, "unknown")
    instances[cid].pin_identities[2].net_id = uuid4()
    with pytest.raises(ValueError, match="pin|mapping"):
        prepare_package_change(layout, instances, cid, "sil-4/std")


def test_both_ends_follow_logical_knots_after_rotation():
    layout, instances, cid, wid = scene()
    wire = layout.wires[wid]
    knot = PinKnot(uuid4(), instances[cid].pin_ref(2))
    layout.knots[knot.id] = knot
    wire.b = KnotRef(knot.id)
    wire.fragments[-1].path[-1] = Point(1, 0)
    wire.path[-1] = Point(1, 0)
    preview, candidates, _ = prepare_package_change(layout, instances, cid, "sil-4/std")
    preview.placements[cid].rotation = 90
    preview.placements[cid].side = "bottom"
    reconcile_package_wires(layout, preview, instances, candidates, cid)
    assert preview._pin_resolver is not None
    assert preview.wires[wid].path[0] == preview._pin_resolver(
        instances[cid].pin_ref(1)
    )
    assert preview.wires[wid].path[-1] == preview._pin_resolver(
        instances[cid].pin_ref(2)
    )
    assert preview.wires[wid].fragments[0].path[-1] == Point(4, 0)


def test_group_local_frame_and_pose_survive_default_package_change():
    from protoboard.domain.layout.group import ComponentGroup
    from protoboard.geometry import Transform2D

    layout, instances, cid, _ = scene()
    group = ComponentGroup(
        uuid4(),
        "group",
        component_ids=frozenset({cid}),
        transform=Transform2D.translation(Vector(10, 20)),
    )
    layout.groups[group.id] = group
    local = layout.placements.local_get(cid)
    assert local is not None
    local.rotation = 90
    local.side = "bottom"
    preview, candidates, _ = prepare_package_change(layout, instances, cid, None)
    candidate_local = preview.placements.local_get(cid)
    assert candidate_local is not None
    assert candidate_local.position == local.position
    assert candidate_local.rotation == 90
    assert candidate_local.side == "bottom"
    assert preview.placements[cid].position == Point(10, 20)
    assert preview.groups == layout.groups
    assert candidates[cid].package_variant is None


def test_schematic_pin_requires_mapping_before_identity_refresh():
    from protoboard.domain.schematic.net import Net, PinRef
    from protoboard.domain.schematic.schematic import Schematic

    layout, instances, cid, wid = scene({1: (1,)})
    net = Net(uuid4(), "signal", pins={PinRef(cid, 2)})
    schematic = Schematic(nets={net.id: net})
    assert instances[cid].pin_identities[2].net_id is None
    original_fragments = [list(f.path) for f in layout.wires[wid].fragments]
    with pytest.raises(ValueError, match="connected logical pin 2"):
        prepare_package_change(layout, instances, cid, "sil-4/std", schematic=schematic)
    assert instances[cid].pin_identities[2].net_id is None
    assert [list(f.path) for f in layout.wires[wid].fragments] == original_fragments
    # The same schematic is accepted when its logical pin is mapped.
    preview, _, _ = prepare_package_change(
        layout, instances, cid, None, schematic=schematic
    )
    assert preview is not layout


@pytest.mark.parametrize("reverse", [False, True])
@pytest.mark.parametrize("collapse", [False, True])
def test_endpoint_coinciding_with_neighbor_preserves_fragments_or_rejects(
    reverse, collapse
):
    from copy import deepcopy

    from protoboard.domain.layout.wire import flatten_fragments

    layout, instances, cid, wid = scene()
    wire = layout.wires[wid]
    neighbor = Point(0, 2)
    first_path = [Point(0, 1), neighbor]
    if not collapse:
        first_path.append(Point(4, 2))
    boundary = first_path[-1]
    wire.fragments = [
        Fragment(first_path, "top"),
        Fragment([boundary, Point(8, 2)], "bottom"),
    ]
    if reverse:
        wire.a, wire.b = wire.b, wire.a
        wire.fragments = [
            Fragment(list(reversed(f.path)), f.side) for f in reversed(wire.fragments)
        ]
    wire.path = flatten_fragments(wire.fragments)
    fixed_ref = wire.a if reverse else wire.b
    assert fixed_ref is not None
    layout.knots[fixed_ref.id] = JointKnot(fixed_ref.id, Point(8, 2))
    original = deepcopy(wire.fragments)
    original_path = list(wire.path)
    if collapse:
        with pytest.raises(ValueError, match="collapses"):
            prepare_package_change(layout, instances, cid, "sil-4/std")
    else:
        preview, _, affected = prepare_package_change(
            layout, instances, cid, "sil-4/std"
        )
        result = preview.wires[wid]
        assert affected == {wid}
        assert result.path == flatten_fragments(result.fragments)
        assert [f.side for f in result.fragments] == [f.side for f in original]
        assert result.fragments[0].path[-1] == result.fragments[1].path[0]
        assert result.path[-1 if reverse else 0] == neighbor
        assert result.path[0 if reverse else -1] == Point(8, 2)
        for fragment in result.fragments:
            assert all(a != b for a, b in zip(fragment.path, fragment.path[1:]))
    assert wire.fragments == original
    assert wire.path == original_path
    assert layout.placements[cid].pin_offsets == {1: Vector(0, 1)}
    assert instances[cid].package_variant is None


def test_same_variant_preserves_offsets_and_wire_geometry():
    from copy import deepcopy
    from dataclasses import replace

    for variant in (None, "sil-3/std"):
        layout, instances, cid, wid = scene()
        instances[cid] = replace(instances[cid], package_variant=variant)
        original_fragments = deepcopy(layout.wires[wid].fragments)
        original_path = list(layout.wires[wid].path)
        preview, candidates, affected = prepare_package_change(
            layout, instances, cid, variant
        )
        assert preview is not layout
        assert candidates[cid].package_variant == variant
        assert affected == frozenset()
        assert preview.placements[cid].pin_offsets == {1: Vector(0, 1)}
        assert preview.placements[cid] == layout.placements[cid]
        assert preview.wires[wid].fragments == original_fragments
        assert preview.wires[wid].path == original_path
        assert layout.wires[wid].fragments == original_fragments
        assert layout.wires[wid].path == original_path


def test_deferred_collapsed_wire_can_reconcile_after_move():
    from copy import deepcopy

    layout, instances, cid, wid = scene()
    wire = layout.wires[wid]
    wire.fragments[0] = Fragment([Point(0, 1), Point(0, 2)], "top")
    wire.fragments[1] = Fragment([Point(0, 2), Point(8, 0)], "bottom")
    wire.path = [Point(0, 1), Point(0, 2), Point(8, 0)]
    original = deepcopy(wire.fragments)
    original_path = list(wire.path)
    foreign = Wire(id=uuid4(), path=original_path)
    layout.wires.append(foreign)
    preview, candidates, affected = prepare_package_change(
        layout, instances, cid, "sil-4/std", defer_wires=True
    )
    assert affected == frozenset({wid})
    assert preview.placements[cid].pin_offsets == {}
    assert candidates[cid].package_variant == "sil-4/std"
    assert preview.wires[wid].fragments == original
    assert preview.wires[wid].path == original_path
    with pytest.raises(ValueError, match="collapses"):
        reconcile_package_wires(layout, preview, instances, candidates, cid)
    assert preview.wires[wid].fragments == original
    preview.placements[cid].position = Point(1, 0)
    assert reconcile_package_wires(layout, preview, instances, candidates, cid) == {wid}
    assert preview.wires[wid].path[0] == Point(1, 2)
    assert preview.wires[wid].path[-1] == Point(8, 0)
    assert preview.wires[wid].fragments[0].path[-1] == Point(0, 2)
    assert preview.wires[wid].fragments[1].path[0] == Point(0, 2)
    assert [f.side for f in preview.wires[wid].fragments] == ["top", "bottom"]
    assert preview.wires[foreign.id].path == original_path
    assert wire.fragments == original
    assert wire.path == original_path
    assert layout.placements[cid].pin_offsets == {1: Vector(0, 1)}
    assert instances[cid].package_variant is None


def test_deferred_preparation_still_rejects_invalid_mapping():
    layout, instances, cid, _ = scene({2: (1,)})
    with pytest.raises(ValueError, match="connected logical pin 1"):
        prepare_package_change(layout, instances, cid, "sil-4/std", defer_wires=True)


def test_unchanged_fragment_keeps_original_interior_segments():
    from protoboard.domain.layout.wire import flatten_fragments

    layout, instances, cid, wid = scene()
    wire = layout.wires[wid]
    wire.insulated = True
    original = Fragment([Point(4, 0), Point(6, 1), Point(8, 0)], "bottom")
    wire.fragments[-1] = original
    wire.path = flatten_fragments(wire.fragments)
    preview, _, _ = prepare_package_change(layout, instances, cid, "sil-4/std")
    assert preview.wires[wid].fragments[-1] == original
