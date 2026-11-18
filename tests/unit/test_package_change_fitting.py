"""Old logical pads are retained when the replacement package can reach them."""

from dataclasses import replace
from uuid import uuid4

import pytest

from protoboard.domain.components.definition import (
    ComponentDefinition,
    MetaPin,
    PackageOption,
)
from protoboard.domain.components.instance import ComponentInstance
from protoboard.domain.components.package.bend import PinBendSpec
from protoboard.domain.components.package.family import PackageFamily, PackageVariant
from protoboard.domain.components.package.generated_families import sil_family
from protoboard.domain.layout.group import ComponentGroup
from protoboard.domain.layout.layout import Layout
from protoboard.domain.layout.package_change import (
    fit_package_placement,
    prepare_package_change,
)
from protoboard.domain.layout.placement import ComponentPlacement, pin_world_position
from protoboard.geometry import Point, Transform2D, Vector


def fitting_scene(*, distance=1, minimum=0.5, maximum=5, reverse=False):
    old = sil_family(2)
    assert old is not None
    package = replace(
        old.variants[0].package,
        bendable_pins={
            1: PinBendSpec(minimum, maximum),
            2: PinBendSpec(minimum, maximum),
        },
    )
    new = PackageFamily("flex", (PackageVariant("std", "flex", package),))
    definition = ComponentDefinition(
        name="R",
        meta_pins=(MetaPin(("A",)), MetaPin(("B",))),
        package_options=(
            PackageOption(name="old", ref="sil-2/std", pin_map={1: (1,), 2: (2,)}),
            PackageOption(
                name="new",
                ref="flex/std",
                pin_map={1: (2,), 2: (1,)} if reverse else {1: (1,), 2: (2,)},
            ),
        ),
    )
    instance = ComponentInstance.new("R", "R1", "").bind(
        definition, {"sil-2": old, "flex": new}
    )
    layout = Layout()
    layout.placements[instance.id] = ComponentPlacement(
        instance.id,
        Point(10, 20),
        0,
        "top",
        pin_offsets={2: Vector(0, distance - 1)},
    )
    return (
        layout,
        {instance.id: instance},
        replace(instance, package_variant="flex/std"),
    )


@pytest.mark.parametrize("rotation", [0, 90, 180, 270])
@pytest.mark.parametrize("side", ["top", "bottom"])
@pytest.mark.parametrize("reverse", [False, True])
def test_fit_preserves_logical_pads_and_local_pose(rotation, side, reverse):
    layout, instances, candidate = fitting_scene(distance=4, reverse=reverse)
    cid = candidate.id
    original = layout.placements.local_get(cid)
    assert original is not None
    original.rotation, original.side = rotation, side
    group_id = uuid4()
    layout.groups[group_id] = ComponentGroup(
        group_id,
        "g",
        component_ids=frozenset({cid}),
        transform=Transform2D(0, 1, 1, 0, 30, 40),
    )
    layout.set_footprint_resolver(lambda _: instances[cid].resolved_footprint())
    old_positions = [
        pin_world_position(
            instances[cid].resolved_footprint(), layout.placements[cid], pin
        )
        for pin in (1, 2)
    ]
    fitted = fit_package_placement(layout, instances, cid, candidate)
    assert fitted is not None
    preview, candidates, _ = prepare_package_change(layout, instances, cid, "flex/std")
    for logical, physical in enumerate((2, 1) if reverse else (1, 2)):
        assert (
            pin_world_position(
                candidates[cid].resolved_footprint(), preview.placements[cid], physical
            )
            == old_positions[logical]
        )
    assert original.pin_offsets == {2: Vector(0, 3)}
    assert fitted.rotation == rotation
    assert fitted.side == side


@pytest.mark.parametrize("distance", [0, 6])
def test_fit_rejects_spacing_outside_full_reach_interval(distance):
    layout, instances, candidate = fitting_scene(distance=distance)
    assert fit_package_placement(layout, instances, candidate.id, candidate) is None


def test_fit_accepts_whole_reach_instead_of_baseline_disc():
    layout, instances, candidate = fitting_scene(distance=-4, maximum=4)
    assert fit_package_placement(layout, instances, candidate.id, candidate) is not None


@pytest.mark.parametrize("diagonal", [False, True])
@pytest.mark.parametrize("reverse", [False, True])
@pytest.mark.parametrize("rotation", [0, 90, 180, 270])
@pytest.mark.parametrize("side", ["top", "bottom"])
def test_smd_to_axial_resistor_preserves_neighbor_pads(
    diagonal, reverse, rotation, side
):
    from protoboard.domain.components.package import load_packages
    from protoboard.domain.components.package.body import MountStyle

    layout, instances, candidate = fitting_scene(reverse=reverse)
    local = layout.placements.local_get(candidate.id)
    assert local is not None
    local.rotation, local.side = rotation, side
    if diagonal:
        local.pin_offsets[2] = Vector(1, 0)
    group_id = uuid4()
    layout.groups[group_id] = ComponentGroup(
        group_id,
        "flipped",
        component_ids=frozenset({candidate.id}),
        transform=Transform2D(0, 1, 1, 0, 30, 40),
    )
    original = instances[candidate.id]
    families = dict(original.families)
    old = families["sil-2"]
    smd = replace(old.variants[0].package, mount=MountStyle.SURFACE)
    families["sil-2"] = replace(old, variants=(PackageVariant("std", "SMD", smd),))
    axial = load_packages(
        [
            {
                "name": "axial",
                "shape": "cylinder",
                "dims": {"diameter": 2.5, "length": 6.3},
                "leads": {
                    "direction": [[0, 0, -1], [0, 0, 1]],
                    "body_offset": 0,
                    "board_offset": "solve",
                    "lead_length": 32.0,
                    "lead_r": 0.27,
                },
            }
        ]
    )["axial"]
    families["flex"] = PackageFamily("flex", (PackageVariant("std", "THT", axial),))
    instances[candidate.id] = original.bind(original.definition, families)
    candidate = candidate.bind(candidate.definition, families)
    fitted = fit_package_placement(layout, instances, candidate.id, candidate)
    assert fitted is not None
    layout.set_footprint_resolver(lambda _: smd)
    old_positions = [
        pin_world_position(smd, layout.placements[candidate.id], pin) for pin in (1, 2)
    ]
    preview, candidates, _ = prepare_package_change(
        layout, instances, candidate.id, "flex/std"
    )
    for logical, physical in enumerate((2, 1) if reverse else (1, 2)):
        assert (
            pin_world_position(
                candidates[candidate.id].resolved_footprint(),
                preview.placements[candidate.id],
                physical,
            )
            == old_positions[logical]
        )


def test_failed_fit_keeps_default_candidate_for_manual_placement():
    layout, instances, candidate = fitting_scene(distance=6)
    original = layout.placements.local_get(candidate.id)
    assert original is not None
    preview, candidates, affected = prepare_package_change(
        layout, instances, candidate.id, "flex/std", defer_wires=True
    )
    local = preview.placements.local_get(candidate.id)
    assert local is not None
    assert local.position == original.position
    assert local.pin_offsets == {}
    assert original.pin_offsets == {2: Vector(0, 5)}
    assert candidates[candidate.id].package_variant == "flex/std"
    assert affected == frozenset()
