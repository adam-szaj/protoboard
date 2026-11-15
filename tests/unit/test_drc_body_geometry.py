"""Body collisions must agree with the rendered silhouettes, not their cells."""

from pathlib import Path

import pytest

from protoboard.domain.components.instance import ComponentInstance
from protoboard.domain.layout.layout import Layout
from protoboard.domain.layout.placement import ComponentPlacement, PlacementCollection
from protoboard.geometry import Point, Vector
from protoboard.services.drc.engine import check_body_overlap
from protoboard.services.library.loader import load_full_package_catalogue, load_library


@pytest.fixture(scope="module")
def library():
    library = load_library([Path(__file__).resolve().parents[2] / "library"])
    library.package_families.update(load_full_package_catalogue())
    return library


def _pair(library, name, variant, first, second, offsets=None, side="top"):
    definition = library.get(name)
    instances = [
        ComponentInstance.new(name, f"X{n}", "", package_variant=variant).bind(
            definition, library.package_families
        )
        for n in (1, 2)
    ]
    placements = {
        inst.id: ComponentPlacement(inst.id, point, 0, side)
        for inst, point in zip(instances, (first, second))
    }
    if offsets:
        placements[instances[0].id].pin_offsets = offsets
    return (
        Layout(placements=PlacementCollection(placements)),
        {name: definition},
        {inst.id: inst for inst in instances},
    )


@pytest.mark.parametrize("side", ["top", "bottom"])
@pytest.mark.parametrize("rotation", [0, 90, 180, 270])
def test_separated_axial_bodies_sharing_terminal_do_not_overlap(
    library, side, rotation
):
    layout, definitions, instances = _pair(
        library, "1N4148", "d-tht/DO/35", Point(8.5, 8.5), Point(10.5, 8.5), side=side
    )
    from protoboard.geometry import Transform2D

    transform = Transform2D.rotation(rotation // 90)
    for placement in layout.placements.values():
        placement.position = transform.apply(placement.position)
        placement.rotation = rotation
    assert check_body_overlap(layout, definitions, instances) == []


def test_adjacent_smd_bodies_sharing_pad_do_not_overlap(library):
    layout, definitions, instances = _pair(
        library, "R", "chip-smd/imperial/0805", Point(3.5, 3.5), Point(4.5, 3.5)
    )
    # Terminal sharing is checked separately by OVERLAP, not as body overlap.
    assert check_body_overlap(layout, definitions, instances) == []


def test_diagonal_smd_body_uses_actual_pad_axis(library):
    layout, definitions, instances = _pair(
        library,
        "R",
        "chip-smd/imperial/0805",
        Point(3.5, 3.5),
        Point(4.5, 3.5),
        offsets={2: Vector(0, 1)},
    )
    assert check_body_overlap(layout, definitions, instances) == []


def test_real_body_overlap_is_still_reported(library):
    layout, definitions, instances = _pair(
        library,
        "C_POL",
        "c-tht/radial-electrolytic/8",
        Point(3.5, 3.5),
        Point(5.5, 3.5),
    )
    issues = check_body_overlap(layout, definitions, instances)
    assert len(issues) == 1
    assert "bodies overlap" in issues[0].message


def test_discs_with_overlapping_bounding_boxes_but_separate_bodies(library):
    layout, definitions, instances = _pair(
        library,
        "C_POL",
        "c-tht/radial-electrolytic/8",
        Point(3.5, 3.5),
        Point(6.5, 5.5),
    )
    assert check_body_overlap(layout, definitions, instances) == []


def test_displaced_smd_body_collision_outside_default_mask_is_detected(library):
    layout, definitions, instances = _pair(
        library,
        "R",
        "chip-smd/imperial/0805",
        Point(3.5, 3.5),
        Point(3.5, 4.5),
        offsets={2: Vector(0, 2)},
    )
    assert len(check_body_overlap(layout, definitions, instances)) == 1


def test_opposite_sides_do_not_create_body_collision(library):
    layout, definitions, instances = _pair(
        library,
        "C_POL",
        "c-tht/radial-electrolytic/8",
        Point(3.5, 3.5),
        Point(3.5, 4.5),
    )
    list(layout.placements.values())[1].side = "bottom"
    assert check_body_overlap(layout, definitions, instances) == []


@pytest.mark.parametrize("blocks", [False, True])
def test_leads_are_ignored_but_pin_inside_blocking_body_is_detected(library, blocks):
    from dataclasses import replace

    capacitor = replace(library.get("C_POL"), body_blocks_routing=blocks)
    diode = library.get("1N4148")
    c = ComponentInstance.new(
        "C_POL", "C1", "", package_variant="c-tht/radial-electrolytic/8"
    ).bind(capacitor, library.package_families)
    d = ComponentInstance.new("1N4148", "D1", "", package_variant="d-tht/DO/35").bind(
        diode, library.package_families
    )
    layout = Layout(
        placements=PlacementCollection(
            {
                c.id: ComponentPlacement(c.id, Point(3.5, 3.5), 0, "top"),
                d.id: ComponentPlacement(
                    d.id, Point(4.5, 3.5), 0, "top", pin_offsets={2: Vector(8.04, 0)}
                ),
            }
        )
    )
    issues = check_body_overlap(
        layout, {"C_POL": capacitor, "1N4148": diode}, {c.id: c, d.id: d}
    )
    assert len(issues) == int(blocks)


def test_body_check_can_run_without_application_in_worker_thread(library):
    from concurrent.futures import ThreadPoolExecutor

    layout, definitions, instances = _pair(
        library, "R", "chip-smd/imperial/0805", Point(3.5, 3.5), Point(3.5, 3.5)
    )
    with ThreadPoolExecutor(max_workers=1) as worker:
        issues = worker.submit(
            check_body_overlap, layout, definitions, instances
        ).result(timeout=10)
    assert len(issues) == 1


def test_renderer_plugin_extension_participates_in_both_collision_stages(
    library, monkeypatch
):
    from protoboard.services.rendering.packages import CLASS_RENDERERS, PrismRenderer

    class ExtendedBody(PrismRenderer):
        def render_body(self, positions):
            items = super().render_body(positions)
            canvas = self.body_canvas(positions)
            canvas.addRect((0, 2), (1, 3))
            return items + canvas.items

    monkeypatch.setitem(CLASS_RENDERERS, "resistor", ExtendedBody)
    layout, definitions, instances = _pair(
        library, "R", "chip-smd/imperial/0805", Point(3.5, 3.5), Point(3.5, 5.5)
    )
    assert len(check_body_overlap(layout, definitions, instances)) == 1


def test_collision_geometry_does_not_create_value_labels(library, monkeypatch):
    from protoboard.services.rendering.packages import PackageRenderer

    def unexpected_labels(*args):
        raise AssertionError("DRC must not create font-dependent labels")

    monkeypatch.setattr(PackageRenderer, "_maybe_value_label", unexpected_labels)
    layout, definitions, instances = _pair(
        library, "R", "chip-smd/imperial/0805", Point(3.5, 3.5), Point(3.5, 3.5)
    )
    assert len(check_body_overlap(layout, definitions, instances)) == 1


def test_vector_adapter_ignores_pens_and_unfilled_leads():
    from PySide6.QtCore import Qt
    from PySide6.QtGui import QBrush, QColor, QPainterPath, QPen, QTransform
    from PySide6.QtWidgets import (
        QGraphicsEllipseItem,
        QGraphicsPathItem,
        QGraphicsRectItem,
    )

    from protoboard.services.rendering.body_geometry import filled_body_path

    rectangle = QGraphicsRectItem(0, 0, 1, 1)
    rectangle.setBrush(QBrush(QColor("black")))
    rectangle.setPen(QPen(QColor("black"), 10))
    ellipse = QGraphicsEllipseItem(0, 0, 1, 1)
    ellipse.setBrush(QBrush(QColor("black")))
    ellipse.setTransform(QTransform.fromTranslate(3, 0))
    lead_path = QPainterPath()
    lead_path.addRect(-100, -100, 200, 200)
    lead = QGraphicsPathItem(lead_path)
    lead.setBrush(QBrush(Qt.BrushStyle.NoBrush))
    path = filled_body_path([rectangle, ellipse, lead])
    assert path.boundingRect().left() == 0
    assert path.boundingRect().right() == 4
    assert path.boundingRect().height() == 1


def test_symetric_supply_c3_c9_overlap_is_preserved(library):
    capacitor, chip = library.get("C_POL"), library.get("C")
    c3 = ComponentInstance.new(
        "C_POL", "C3", "", package_variant="c-tht/radial-electrolytic/8"
    ).bind(capacitor, library.package_families)
    c9 = ComponentInstance.new(
        "C", "C9", "", package_variant="chip-smd/imperial/0805"
    ).bind(chip, library.package_families)
    layout = Layout(
        placements=PlacementCollection(
            {
                c3.id: ComponentPlacement(c3.id, Point(20.5, 6.5), 270, "top"),
                c9.id: ComponentPlacement(
                    c9.id, Point(21.5, 5.5), 270, "top", pin_offsets={2: Vector(0, -1)}
                ),
            }
        )
    )
    issues = check_body_overlap(
        layout, {"C_POL": capacitor, "C": chip}, {c3.id: c3, c9.id: c9}
    )
    assert len(issues) == 1
    assert set(issues[0].affected_components) == {c3.id, c9.id}


def test_opposite_side_rigid_pins_in_same_hole_are_still_reported(library):
    layout, definitions, instances = _pair(
        library, "LM358", "LM358-package/std", Point(3.5, 3.5), Point(3.5, 3.5)
    )
    list(layout.placements.values())[1].side = "bottom"
    issues = check_body_overlap(layout, definitions, instances)
    assert len(issues) == 1
    assert "pins collide" in issues[0].message


def test_vector_adapter_preserves_group_and_child_transforms():
    from PySide6.QtGui import QBrush, QColor
    from PySide6.QtWidgets import QGraphicsItemGroup, QGraphicsRectItem

    from protoboard.services.rendering.body_geometry import filled_body_path

    group = QGraphicsItemGroup()
    rectangle = QGraphicsRectItem(0, 0, 1, 1)
    rectangle.setBrush(QBrush(QColor("black")))
    group.addToGroup(rectangle)
    rectangle.setPos(2, 0)
    group.setPos(5, 3)
    bounds = filled_body_path([group]).boundingRect()
    assert (bounds.x(), bounds.y(), bounds.width(), bounds.height()) == (7, 3, 1, 1)


@pytest.mark.parametrize(
    "name,variant,first,second,side,expected",
    [
        ("C_POL", "c-tht/radial-electrolytic/8", (3.5, 3.5), (6.5, 5.5), "top", False),
        ("C_POL", "c-tht/radial-electrolytic/8", (3.5, 3.5), (5.5, 3.5), "top", True),
        (
            "C_POL",
            "c-tht/radial-electrolytic/8",
            (3.5, 3.5),
            (3.5, 4.5),
            "bottom",
            False,
        ),
        ("R", "chip-smd/imperial/0805", (3.5, 3.5), (3.5, 4.5), "top", True),
        ("LM358", "LM358-package/std", (3.5, 3.5), (3.5, 3.5), "bottom", True),
        ("1N4148", "d-tht/DO/35", (8.5, 8.5), (10.5, 8.5), "top", False),
    ],
)
def test_drag_body_collisions_agree_with_drc(
    library, name, variant, first, second, side, expected
):
    from types import SimpleNamespace

    from protoboard.controller.editing.drag_commit import classify_drag_commit
    from protoboard.domain.layout.drag_analysis import DragReasonCode
    from protoboard.domain.schematic.schematic import Schematic

    layout, definitions, instances = _pair(
        library, name, variant, Point(*first), Point(*second)
    )
    placements = list(layout.placements.values())
    placements[1].side = side
    if name == "R":
        placements[0].pin_offsets = {2: Vector(0, 2)}
    session = SimpleNamespace(
        layout=layout,
        components=definitions,
        instances=instances,
        schematic=Schematic(nets={}),
        body_overlap_pairs=lambda pose: [
            (issue.affected_components[0], issue.affected_components[1])
            for issue in check_body_overlap(pose, definitions, instances)
        ],
    )
    drc = check_body_overlap(layout, definitions, instances)
    assert bool(drc) == expected
    for moved in ({placements[0].component_id}, {placements[1].component_id}):
        analysis = classify_drag_commit(session, moved, frozenset())
        assert (
            any(r.code == DragReasonCode.BODY_OVERLAP for r in analysis.reasons)
            == expected
        )

    # Rigid translation preserves existing contacts inside a moving group.
    analysis = classify_drag_commit(session, set(instances), frozenset())
    assert not any(r.code == DragReasonCode.BODY_OVERLAP for r in analysis.reasons)

    # Existing collisions among stationary components must not block another move.
    third = ComponentInstance.new(name, "X3", "", package_variant=variant).bind(
        definitions[name], library.package_families
    )
    instances[third.id] = third
    layout.placements[third.id] = ComponentPlacement(
        third.id, Point(30.5, 30.5), 0, "top"
    )
    analysis = classify_drag_commit(session, {third.id}, frozenset())
    assert not any(r.code == DragReasonCode.BODY_OVERLAP for r in analysis.reasons)
