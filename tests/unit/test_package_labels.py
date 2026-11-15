"""Package labels are rendered from concrete values, never UI metadata."""

import pytest

from protoboard.domain.components.package.generators.base import GeneratorContext
from protoboard.domain.components.package.kind import build_kind_package
from protoboard.domain.components.package.kind_nodes import KIND_NODES, KindNode
from protoboard.domain.components.package.loader import (
    PackageDefError,
    build_package,
    load_packages,
)


def definition():
    return {
        "shape": "prism",
        "dims": {"lx": 10, "ly": 5, "lz": 2},
        "leads": {
            "direction": [0, 0, -1],
            "body_offset": [[2.5, 0]],
            "board_offset": "default",
        },
    }


@pytest.mark.parametrize(
    "template, expected",
    [
        (None, None),
        ("", ""),
        ("literal", "literal"),
        ("P-{pins.count}-{dims.lx}", "P-2-10"),
    ],
)
def test_concrete_label(template, expected):
    assert (
        build_package({**definition(), "label_template": template}, "P").display_label
        == expected
    )


def test_inheritance_and_override():
    packages = load_packages(
        [
            {
                "name": "base",
                "abstract": True,
                **definition(),
                "label_template": "P-{pins.count}",
            },
            {"name": "child", "extends": "base"},
            {"name": "override", "extends": "base", "label_template": "other"},
        ]
    )
    assert packages["child"].display_label == "P-2"
    assert packages["override"].display_label == "other"


@pytest.mark.parametrize(
    "template",
    [
        42,
        "{missing}",
        "{dims.missing}",
        "{pins.count.real}",
        "{pins[count]}",
        "{pins.count + 1}",
        "{pins.count!r}",
        "{pins.count:02}",
        "{",
        "}",
        "{}",
        "{dims}",
        "{__class__}",
    ],
)
def test_invalid_templates(template):
    with pytest.raises(PackageDefError, match="P:.*label_template"):
        build_package({**definition(), "label_template": template}, "P")


def test_auto_dimensions_are_resolved_before_label():
    spec = {
        **definition(),
        "dims": {"lx": "auto", "ly": 5, "lz": 2},
        "label_template": "{dims.lx}-{pins.count}",
    }
    pkg = build_package(
        spec,
        "P",
        resolve_auto=lambda values: {**values, "dims": {"lx": 12, "ly": 5, "lz": 2}},
    )
    assert pkg.display_label == "12-2"
    assert pkg.raw_values["dims"]["lx"] == "auto"


@pytest.mark.parametrize("template_node", [False, True])
def test_kind_labels_after_generation(monkeypatch, template_node):
    monkeypatch.delitem(KIND_NODES, "dip_ic", raising=False)
    if template_node:
        tree = {
            **definition(),
            "dims": {"lx": "auto", "ly": "auto", "lz": 2},
            "leads": {
                "direction": [0, 0, -1],
                "body_offset": "auto",
                "board_offset": "default",
            },
            "label_template": "DIP-{pins.count}-{dims.lx}",
        }
        monkeypatch.setitem(
            KIND_NODES, "dip_ic", KindNode("dip_ic", tree, ("prism", "dip_ic"))
        )
    values = {} if template_node else {"label_template": "DIP-{pins.count}-{dims.lx}"}
    out = build_kind_package("dip_ic", GeneratorContext(8, values=values))
    assert out.package.display_label == "DIP-8-10.04"
    override = build_kind_package(
        "dip_ic",
        GeneratorContext(8, values={"label_template": "override-{pins.count}"}),
    )
    assert override.package.display_label == "override-8"


def test_bound_template_with_concrete_generator(monkeypatch):
    from protoboard.domain.components.package.generators.base import KIND_GENERATORS
    from protoboard.domain.components.package.generators.dip import DipIcGenerator

    class ConcreteDip(DipIcGenerator):
        def generate(self, ctx):
            return ctx.with_package(super().generate(ctx.with_values({})).package)

    monkeypatch.setitem(KIND_GENERATORS, "dip_ic", ConcreteDip)
    monkeypatch.setitem(
        KIND_NODES,
        "dip_ic",
        KindNode(
            "dip_ic",
            {
                "label_template": "DIP-{pins.count}-{dims.lx}",
                "dims": {"lx": "auto", "ly": None},
            },
            ("prism", "dip_ic"),
        ),
    )
    out = build_kind_package("dip_ic", GeneratorContext(8))
    assert out.package.display_label == "DIP-8-10.04"


def test_default_label_absent():
    assert build_package(definition(), "P").display_label is None


@pytest.mark.parametrize("existing_label", [None, "generator-default"])
def test_dimensionless_concrete_generator_label(monkeypatch, existing_label):
    from protoboard.domain.components.package.generators.base import (
        KIND_GENERATORS,
        PackageGenerator,
    )
    from protoboard.domain.components.package.shapes import Leads, Prism
    from protoboard.geometry import Vector, Vector3D

    class Dimensionless(PackageGenerator):
        def generate(self, ctx):
            pkg = Prism(
                display_label=existing_label,
                leads=Leads(
                    direction=(Vector3D(0, 0, -1), Vector3D(0, 0, -1)),
                    body_offset_mm=(Vector(2.5, 0),),
                    board_offset="default",
                ),
            )
            return ctx.with_package(pkg)

    monkeypatch.setitem(KIND_GENERATORS, "label_test", Dimensionless)
    monkeypatch.setitem(
        KIND_NODES,
        "label_test",
        KindNode(
            "label_test", {"label_template": "P-{pins.count}"}, ("prism", "label_test")
        ),
    )
    out = build_kind_package("label_test", GeneratorContext(2))
    assert out.package.display_label == "P-2"

    overridden = build_kind_package(
        "label_test",
        GeneratorContext(2, values={"label_template": "override-{pins.count}"}),
    )
    assert overridden.package.display_label == "override-2"


def test_context_template_overrides_concrete_package_template(monkeypatch):
    from protoboard.domain.components.package.generators.base import (
        KIND_GENERATORS,
        PackageGenerator,
    )

    class AlreadyLabelled(PackageGenerator):
        def generate(self, ctx):
            return ctx.with_package(
                build_package({**definition(), "label_template": "old"}, "old")
            )

    monkeypatch.setitem(KIND_GENERATORS, "label_override", AlreadyLabelled)
    out = build_kind_package(
        "label_override",
        GeneratorContext(2, values={"label_template": "new-{pins.count}"}),
    )
    assert out.package.display_label == "new-2"
