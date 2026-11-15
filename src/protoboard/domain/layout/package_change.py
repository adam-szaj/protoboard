# SPDX-License-Identifier: MIT
"""Pure package-change previews and original-based endpoint reconciliation."""

from __future__ import annotations

from dataclasses import replace
from typing import TYPE_CHECKING
from uuid import UUID

from protoboard.domain.components.instance import ComponentInstance
from protoboard.domain.components.package.pin_mapping import resolve_package_option
from protoboard.domain.layout.knot import PinKnot
from protoboard.domain.layout.layout import Layout
from protoboard.domain.layout.placement import pin_world_position
from protoboard.domain.layout.wire import Fragment, flatten_fragments
from protoboard.domain.schematic.net import PinRef
from protoboard.geometry import Point

if TYPE_CHECKING:
    from protoboard.domain.schematic.schematic import Schematic


def _attached_pins(layout: Layout, component_id: UUID) -> dict[UUID, PinRef]:
    return {
        knot.id: knot.pin
        for knot in layout.knots.values()
        if isinstance(knot, PinKnot) and knot.pin.component_id == component_id
    }


def _pin_position(
    layout: Layout, instances: dict[UUID, ComponentInstance], pin: PinRef
) -> Point:
    instance = instances[pin.component_id]
    definition = instance.definition
    if definition is None:
        raise ValueError(f"Component {instance.id} is not bound to a definition")
    option = resolve_package_option(
        definition, instance.package_variant, instance.families
    )
    physical = option.pin_map.get(pin.meta_pin_index, ())
    if not physical:
        raise ValueError(f"No physical mapping for logical pin {pin.meta_pin_index}")
    return pin_world_position(
        instance.resolved_footprint(), layout.placements[instance.id], physical[0]
    )


def prepare_package_change(
    layout: Layout,
    instances: dict[UUID, ComponentInstance],
    component_id: UUID,
    new_variant: str | None,
    *,
    schematic: Schematic | None = None,
    defer_wires: bool = False,
) -> tuple[Layout, dict[UUID, ComponentInstance], frozenset[UUID]]:
    """Validate a declared package and return an independent geometry preview.

    Electrical identities and catalogue bindings remain shared. Network pins are
    known through bound PinIdentity.net_id and optional schematic membership,
    including net references whose identities have not yet been refreshed.
    Board clearance, pad availability and routing obstacles are caller concerns.
    Selecting the current variant preserves offsets and all wire geometry.
    With defer_wires, mapping validation still runs but attached wire geometry
    stays original until the caller reconciles; returned IDs are topological.
    """
    instance = instances.get(component_id)
    placement = layout.placements.local_get(component_id)
    if instance is None or placement is None:
        raise ValueError(f"Component {component_id} is not placed")
    definition = instance.definition
    if definition is None:
        raise ValueError(f"Component {component_id} is not bound to a definition")
    option = resolve_package_option(definition, new_variant, instance.families)
    candidate = replace(instance, package_variant=new_variant)
    count = candidate.resolved_footprint().pin_count()
    owners: dict[int, int] = {}
    for logical, physical_pins in option.pin_map.items():
        if not 1 <= logical <= len(definition.meta_pins):
            raise ValueError(f"Invalid logical pin {logical} in package mapping")
        for physical in physical_pins:
            if not 1 <= physical <= count:
                raise ValueError(f"Invalid physical pin {physical} in package mapping")
            if physical in owners and owners[physical] != logical:
                raise ValueError(f"Physical pin {physical} has conflicting mappings")
            owners[physical] = logical
    required = {
        knot.pin.meta_pin_index
        for knot in layout.knots.values()
        if isinstance(knot, PinKnot) and knot.pin.component_id == component_id
    }
    required.update(
        logical
        for logical, identity in instance.pin_identities.items()
        if identity.net_id is not None
    )
    if schematic is not None:
        required.update(
            pin.meta_pin_index for pin in schematic.pins_for_component(component_id)
        )
    for logical in required:
        if not option.pin_map.get(logical):
            raise ValueError(f"Package mapping loses connected logical pin {logical}")
    candidates = dict(instances)
    candidates[component_id] = candidate
    preview = layout.preview_copy()
    preview.set_footprint_resolver(lambda cid: candidates[cid].resolved_footprint())
    preview.set_pin_resolver(lambda pin: _pin_position(preview, candidates, pin))
    if new_variant == instance.package_variant:
        return preview, candidates, frozenset()
    preview.placements[component_id] = replace(placement, pin_offsets={})
    if defer_wires:
        attached = _attached_pins(layout, component_id)
        return (
            preview,
            candidates,
            frozenset(
                wire.id
                for wire in layout.wires
                if any(
                    ref is not None and ref.id in attached for ref in (wire.a, wire.b)
                )
            ),
        )
    affected = reconcile_package_wires(
        layout, preview, instances, candidates, component_id
    )
    return preview, candidates, affected


def _connect(start: Point, end: Point) -> list[Point]:
    if start == end:
        return [start]
    dx, dy = abs(end.x - start.x), abs(end.y - start.y)
    if dx < 1e-8 or dy < 1e-8 or abs(dx - dy) < 1e-8:
        return [start, end]
    return [start, Point(end.x, start.y), end]


def _repath(path: list[Point], start: Point, end: Point) -> list[Point]:
    if start == path[0] and end == path[-1]:
        return list(path)
    if len(path) == 2:
        result = _connect(start, end)
    else:
        result = _connect(start, path[1]) if start != path[0] else list(path[:2])
        result.extend(path[2:-1])
        if end != path[-1]:
            result.extend(_connect(result[-1], end)[1:])
        else:
            result.append(end)
    if len(result) < 2:
        raise ValueError("Package change collapses an attached wire fragment")
    return result


def reconcile_package_wires(
    original_layout: Layout,
    preview_layout: Layout,
    original_instances: dict[UUID, ComponentInstance],
    candidate_instances: dict[UUID, ComponentInstance],
    component_id: UUID,
) -> frozenset[UUID]:
    """Rebuild attached wires from original fragments, never from prior previews.

    Only explicit PinKnot references establish attachment. Interior vertices and
    layer transitions stay fixed; skewed endpoint segments gain legal bends.
    The first physical pin of each logical mapping is the knot's anchor.
    Degenerate fragments are rejected rather than silently deleting wires.
    """
    attached = _attached_pins(original_layout, component_id)
    updates: dict[UUID, list[Fragment]] = {}
    for wire in original_layout.wires:
        a = attached.get(wire.a.id) if wire.a is not None else None
        b = attached.get(wire.b.id) if wire.b is not None else None
        if a is None and b is None:
            continue
        # Resolve the original too: invalid source mappings must not silently
        # become coordinate-based attachments in a preview.
        for pin in (a, b):
            if pin is not None:
                _pin_position(original_layout, original_instances, pin)
        start = _pin_position(preview_layout, candidate_instances, a) if a else None
        end = _pin_position(preview_layout, candidate_instances, b) if b else None
        fragments = []
        for index, fragment in enumerate(wire.fragments):
            first = start if index == 0 and start is not None else fragment.path[0]
            last = (
                end
                if index == len(wire.fragments) - 1 and end is not None
                else fragment.path[-1]
            )
            fragments.append(
                Fragment(_repath(fragment.path, first, last), fragment.side)
            )
        updates[wire.id] = fragments
    for wire_id, fragments in updates.items():
        # Restore even if a prior preview move temporarily removed this wire.
        source = original_layout.wires[wire_id]
        preview_layout.wires[wire_id] = replace(
            source, fragments=fragments, path=flatten_fragments(fragments)
        )
    preview_layout.invalidate_interior_vertex_index()
    return frozenset(updates)
