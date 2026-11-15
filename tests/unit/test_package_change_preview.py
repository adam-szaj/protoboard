"""Candidate package geometry stays isolated from the live project."""

import uuid
from dataclasses import replace
from pathlib import Path

from protoboard.controller.editing.preview_state import PreviewState
from protoboard.domain.components.instance import ComponentInstance
from protoboard.domain.layout.placement import ComponentPlacement
from protoboard.geometry import Point
from protoboard.services.library.loader import load_full_package_catalogue, load_library
from tests.unit.test_editing_contexts import _headless_session


def package_session():
    session = _headless_session()
    library = load_library([Path("library")])
    session.package_families.update(load_full_package_catalogue())
    definition = library.get("C_POL")
    session.components[definition.name] = definition
    for index, point in enumerate((Point(3.5, 3.5), Point(5.5, 3.5))):
        instance = ComponentInstance.new(
            "C_POL",
            f"C{index + 1}",
            "",
            package_variant="c-tht/radial-electrolytic/10",
        ).bind(definition, session.package_families)
        session.instances[instance.id] = instance
        session.layout.placements[instance.id] = ComponentPlacement(
            instance.id, point, 0, "top"
        )
    candidates = {
        cid: replace(instance, package_variant="c-tht/radial-electrolytic/5")
        for cid, instance in session.instances.items()
    }
    return session, candidates


def test_candidate_package_changes_collisions_and_pin_reads():
    session, candidates = package_session()
    live = dict(session.instances)
    preview = PreviewState(session, session.layout.preview_copy(), instances=candidates)
    cid = next(iter(live))

    assert session.body_overlap_pairs(session.layout)
    assert preview.body_overlap_pairs(preview.layout) == []
    assert preview.placed_component(cid).instance is candidates[cid]
    assert session.instances == live
    assert PreviewState(session, session.layout).instances is session.instances


def test_default_overlap_delegate_preserves_legacy_signature():
    session, _ = package_session()
    calls = []
    session.body_overlap_pairs = lambda layout: calls.append(layout) or []
    preview = PreviewState(session, session.layout.preview_copy())
    assert preview.body_overlap_pairs(preview.layout) == []
    assert calls == [preview.layout]


def test_candidate_pin_geometry_is_used():
    session, _ = package_session()
    library = load_library([Path("library")])
    definition = library.get("R")
    session.components[definition.name] = definition
    instance = ComponentInstance.new("R", "R1", "").bind(
        definition, session.package_families
    )
    session.instances[instance.id] = instance
    session.layout.placements[instance.id] = ComponentPlacement(
        instance.id, Point(10, 10), 0, "top"
    )
    candidates = dict(session.instances)
    candidates[instance.id] = replace(
        instance, package_variant="chip-smd/imperial/0805"
    )
    preview = PreviewState(session, session.layout.preview_copy(), instances=candidates)
    assert preview.iter_pin_positions(instance.id) != session.iter_pin_positions(
        instance.id
    )
    assert preview.comp_spatial_index() != session.comp_spatial_index()


def test_new_wire_crossing_is_rejected_but_opposite_side_is_allowed():
    from protoboard.domain.layout.wire import Wire

    session = _headless_session()
    target = uuid.uuid4()
    fixed = Wire(id=uuid.uuid4(), path=[Point(0, 1), Point(2, 1)], side="top")
    moving = Wire(id=uuid.uuid4(), path=[Point(0, 0), Point(2, 0)], side="top")
    session.layout.wires.append(fixed)
    session.layout.wires.append(moving)
    preview = session.layout.preview_copy()
    preview.wires[moving.id] = Wire(
        id=moving.id, path=[Point(1, 0), Point(1, 2)], side="top"
    )
    assert Point(1, 1) in session.package_change_conflicts(
        preview, session.instances, target, {moving.id}
    )
    preview.wires[moving.id] = Wire(
        id=moving.id, path=[Point(1, 0), Point(1, 2)], side="bottom"
    )
    assert (
        session.package_change_conflicts(
            preview, session.instances, target, {moving.id}
        )
        == []
    )
    assert moving.path == [Point(0, 0), Point(2, 0)]


def test_socket_body_blocks_mounting_side_wire_only():
    from protoboard.domain.layout.wire import Wire
    from tests.conftest import _make_perfboard

    session = _headless_session()
    session.board = _make_perfboard(15, 15)
    library = load_library([Path("library")])
    definition = library.get("LM358")
    session.components[definition.name] = definition
    session.package_families.update(library.package_families)
    instance = ComponentInstance.new("LM358", "U1", "").bind(
        definition, session.package_families
    )
    session.instances[instance.id] = instance
    session.layout.placements[instance.id] = ComponentPlacement(
        instance.id, Point(3.5, 3.5), 0, "top"
    )
    candidates = {
        instance.id: replace(
            instance, package_variant=definition.package_options[1].ref
        )
    }
    wire = Wire(id=uuid.uuid4(), path=[Point(4.5, 3.5), Point(4.5, 6.5)], side="top")
    session.layout.wires.append(wire)
    assert session.package_change_conflicts(
        session.layout.preview_copy(), candidates, instance.id, set()
    )
    session.layout.wires[wire.id] = Wire(
        id=wire.id, path=list(wire.path), side="bottom"
    )
    assert (
        session.package_change_conflicts(
            session.layout.preview_copy(), candidates, instance.id, set()
        )
        == []
    )


def test_new_distant_short_is_rejected_but_existing_errors_are_ignored(monkeypatch):
    from protoboard.controller.ports.drc import DRCIssue
    from protoboard.services.drc.engine import DRCEngine

    session = _headless_session()
    target, distant, wire_id = uuid.uuid4(), uuid.uuid4(), uuid.uuid4()
    existing = DRCIssue(
        severity="error",
        code="OFF_BOARD_PIN",
        message="existing",
        locations=[Point(9, 9)],
        affected_nets=[],
        affected_components=[distant],
    )
    short = DRCIssue(
        severity="error",
        code="SHORT",
        message="new electrical connection",
        locations=[Point(1, 1)],
        affected_nets=[uuid.uuid4(), uuid.uuid4()],
        affected_components=[distant],
    )
    preview = session.layout.preview_copy()
    monkeypatch.setattr(
        DRCEngine,
        "check",
        lambda self, board, schematic, layout, components, instances: (
            [existing] if layout is session.layout else [existing, short]
        ),
    )
    assert session.package_change_conflicts(
        preview, session.instances, target, {wire_id}
    ) == [Point(1, 1)]
    monkeypatch.setattr(DRCEngine, "check", lambda *args: [existing, short])
    assert (
        session.package_change_conflicts(preview, session.instances, target, {wire_id})
        == []
    )


def test_error_without_locations_blocks_at_candidate_pin(monkeypatch):
    from protoboard.controller.ports.drc import DRCIssue
    from protoboard.services.drc.engine import DRCEngine

    session, candidates = package_session()
    target = next(iter(candidates))
    preview = session.layout.preview_copy()
    issue = DRCIssue(
        severity="error",
        code="SHORT",
        message="unlocated short",
        locations=[],
        affected_nets=[uuid.uuid4(), uuid.uuid4()],
    )
    monkeypatch.setattr(
        DRCEngine,
        "check",
        lambda self, board, schematic, layout, components, instances: (
            [] if layout is session.layout else [issue]
        ),
    )
    assert session.package_change_conflicts(
        preview, candidates, target, frozenset()
    ) == [preview.placements[target].position]
