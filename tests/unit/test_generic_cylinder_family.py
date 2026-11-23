# SPDX-License-Identifier: MIT
from pathlib import Path

import pytest

from protoboard.domain.components.package.family import resolve_variant
from protoboard.domain.components.package.shapes import Cylinder
from protoboard.geometry import Point
from protoboard.services.library.builtin_package_defs import load_builtin_package_defs
from protoboard.services.library.package_family_loader import (
    load_package_families,
    parse_family,
)


def test_radial_electrolytic_catalogue() -> None:
    families = load_package_families()
    root = "c-tht/radial-electrolytic"
    assert families[root].default_variant().variant_id == "5"
    for size, length, radius in [
        ("5", 11, 0.25),
        ("6.3", 11, 0.25),
        ("8", 12, 0.3),
        ("10", 16, 0.3),
    ]:
        address = f"{root}/{size}"
        variant = resolve_variant(families, address)
        assert variant is not None
        pkg = variant.package
        assert isinstance(pkg, Cylinder)
        assert pkg.display_label == variant.label == f"Radial-2.5mm/{size}x{length}"
        assert pkg.lineage[-3:] == ("cylinder-kind-from-name", root, address)
        assert (pkg.diameter_mm, pkg.length_mm) == (float(size), length)
        assert pkg.color == "#b8b8c0"
        assert pkg.leads.lead_r_mm == radius
        assert pkg.pin_positions() == [Point(0, 0), Point(1, 0)]


@pytest.mark.parametrize("name", ["5mm@8x12", "5mm/8x12"])
def test_generated_family_variant(name: str) -> None:
    family = parse_family(
        {
            "family": "example",
            "ref": "$cylinder-kind-from-name",
            "pins": {"count": 2},
            "variants": [{"id": "test", "name": name, "dims": {"length": 9}}],
        },
        Path("example.yaml"),
        load_builtin_package_defs(),
    )
    pkg = family.default_variant().package
    assert isinstance(pkg, Cylinder)
    assert (pkg.diameter_mm, pkg.length_mm) == (8, 9)
    assert pkg.pin_positions() == [Point(0, 0), Point(2, 0)]


@pytest.mark.parametrize("generated", [False, True])
def test_variant_fields_in_label_template(generated: bool) -> None:
    recipe = (
        {"ref": "$cylinder-kind-from-name", "pins": {"count": 2}}
        if generated
        else {"extends": "cylinder_radial", "dims": {"diameter": 8, "length": 12}}
    )
    family = parse_family(
        {
            "family": "test",
            **recipe,
            "label_template": "{name} {variant.name} {id} {variant.id} "
            "{label} {rating.volts} {pins.count}",
            "variants": [
                {"id": "a", "name": "5mm/8x12", "label": "Can", "rating": {"volts": 25}}
            ],
        },
        Path("example.yaml"),
        load_builtin_package_defs(),
    )
    assert family.default_variant().package.display_label == (
        "5mm/8x12 5mm/8x12 a a Can 25 2"
    )
