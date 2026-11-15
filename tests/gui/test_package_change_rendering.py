"""Package previews rebuild scene geometry without committing instances."""

from types import SimpleNamespace

import pytest

from tests.unit.test_package_change_preview import package_session


def test_candidate_body_rebuilds_at_unchanged_placement(
    board_view, session, monkeypatch
):
    source, candidates = package_session()
    session.components.update(source.components)
    session.package_families.update(source.package_families)
    session.instances.update(source.instances)
    session.layout.placements.update(source.layout.placements)
    live = dict(session.instances)
    composer = board_view.composer
    composer.refresh()
    cid = next(iter(live))
    before = composer._comp_groups[cid].boundingRect()
    old_group = composer._comp_groups[cid]
    armed = SimpleNamespace(
        finished=False,
        preview_layout=lambda: session.layout.preview_copy(),
        preview_instances=lambda: candidates,
    )
    monkeypatch.setattr(session.edit_controller, "_armed", armed)
    composer.refresh()
    after = composer._comp_groups[cid].boundingRect()
    assert composer._comp_groups[cid] is not old_group
    assert after != before
    assert session.instances == live

    armed.finished = True
    composer.refresh()
    assert composer._comp_groups[cid].boundingRect() == before


def test_wire_endpoint_uses_candidate_pins_without_mutating_live(
    board_view, session, monkeypatch
):
    import uuid
    from pathlib import Path

    from protoboard.domain.components.instance import ComponentInstance
    from protoboard.domain.layout.knot import PinKnot
    from protoboard.domain.layout.package_change import prepare_package_change
    from protoboard.domain.layout.placement import ComponentPlacement
    from protoboard.domain.layout.wire import KnotRef, Wire
    from protoboard.domain.schematic.net import PinRef
    from protoboard.geometry import Point
    from protoboard.services.library.loader import load_library

    library = load_library([Path("library")])
    definition = library.get("R")
    session.components[definition.name] = definition
    session.package_families.update(library.package_families)
    instance = ComponentInstance.new("R", "R1", "").bind(
        definition, session.package_families
    )
    session.instances[instance.id] = instance
    session.layout.placements[instance.id] = ComponentPlacement(
        instance.id, Point(1.5, 1.5), 0, "top"
    )
    old_pin = session.get_pin_position(instance.id, 2)
    knot = PinKnot(uuid.uuid4(), PinRef(instance.id, 2))
    session.layout.knots[knot.id] = knot
    wire = Wire(
        id=uuid.uuid4(), path=[old_pin, Point(4.5, 4.5)], side="top", a=KnotRef(knot.id)
    )
    session.layout.wires.append(wire)
    preview, candidates, _ = prepare_package_change(
        session.layout, session.instances, instance.id, "chip-smd/imperial/0805"
    )
    armed = SimpleNamespace(
        finished=False,
        preview_layout=lambda: preview,
        preview_instances=lambda: candidates,
    )
    monkeypatch.setattr(session.edit_controller, "_armed", armed)
    composer = board_view.composer
    rendered = composer._render_layout(session)
    assert rendered is preview
    assert rendered.wires[wire.id].path[0] != old_pin
    assert (
        rendered.wires[wire.id].fragments[0].path[0] == rendered.wires[wire.id].path[0]
    )
    assert wire.path[0] == old_pin
    assert wire.fragments[0].path[0] == old_pin
    composer.refresh()
    first = composer._wire_groups[wire.id]
    armed.finished = True
    composer.refresh()
    assert composer._wire_groups[wire.id] is not first


@pytest.mark.parametrize("pin_map", [{1: (3,), 2: (2,)}, {1: (3, 1), 2: (2,)}])
def test_scene_preserves_authoritative_logical_pin_endpoint(
    board_view, session, monkeypatch, pin_map
):
    from protoboard.domain.layout.package_change import prepare_package_change
    from protoboard.gui import scene_composer
    from tests.unit.test_package_change_geometry import scene

    layout, instances, cid, wid = scene(pin_map)
    instance = instances[cid]
    session.instances.update(instances)
    session.components[instance.definition_ref] = instance.definition
    session.package_families.update(instance.families)
    preview, candidates, _ = prepare_package_change(layout, instances, cid, "sil-4/std")
    expected = preview.wires[wid].path[0]
    assert expected == preview._pin_resolver(instance.pin_ref(1))
    original_path = list(layout.wires[wid].path)
    preview_path = list(preview.wires[wid].path)
    fragments = [list(fragment.path) for fragment in preview.wires[wid].fragments]
    armed = SimpleNamespace(
        finished=False,
        preview_layout=lambda: preview,
        preview_instances=lambda: candidates,
    )
    monkeypatch.setattr(session.edit_controller, "_armed", armed)
    observed = []
    render_wires = scene_composer.update_wire_groups_v2

    def capture_wires(scene, wires, *args, **kwargs):
        observed.extend(wire for wire in wires if wire.id == wid)
        return render_wires(scene, wires, *args, **kwargs)

    monkeypatch.setattr(scene_composer, "update_wire_groups_v2", capture_wires)
    composer = board_view.composer
    assert composer._render_layout(session) is preview
    composer.refresh()
    composer.refresh()
    assert len(observed) == 2
    assert all(wire is preview.wires[wid] for wire in observed)
    assert all(wire.path[0] == expected for wire in observed)
    assert preview.wires[wid].path == preview_path
    assert [fragment.path for fragment in preview.wires[wid].fragments] == fragments
    assert layout.wires[wid].path == original_path
