# SPDX-License-Identifier: MIT
"""Tests for the component library loader.

The loader reads YAML files from one or more directories and provides
lookup of `ComponentDefinition` by name. When the same name appears in
multiple directories, the *first* directory wins (user overrides
built-in definitions).
"""

from pathlib import Path

import pytest

from protoboard.domain.components.definition import (
    ComponentClass,
    ComponentDefinition,
)
from protoboard.errors import SerializationError
from protoboard.services.library.loader import (
    ComponentLibrary,
    _component_from_dict,
    load_library,
)

FIXTURES = Path(__file__).parent.parent / "fixtures" / "library"


def _families(lib: ComponentLibrary) -> dict:
    """Return the production catalogue plus families contributed by *lib*."""
    from protoboard.services.library.package_family_loader import (
        load_full_package_catalogue,
    )

    return {**load_full_package_catalogue(), **lib.package_families}


class TestMetaPinMapping:
    @staticmethod
    def _raw(pin_map: dict[int, list[int]]) -> dict[str, object]:
        return {
            "name": "X",
            "package": {"kind": "sil", "pins": 3},
            "meta_pins": [["A", "alternate"], "B"],
            "pin_map": pin_map,
        }

    def test_normalizes_labels_and_one_to_many_mapping(self) -> None:
        families: dict = {}

        definition = _component_from_dict(
            self._raw({1: [1, 3], 2: [2]}),
            Path("metapins.yaml"),
            families,
            families,
        )

        assert [meta_pin.labels for meta_pin in definition.meta_pins] == [
            ("A", "alternate"),
            ("B",),
        ]
        assert definition.package_options[0].pin_map == {
            1: (1, 3),
            2: (2,),
        }

    @pytest.mark.parametrize("inline", [True, False])
    @pytest.mark.parametrize("mapping", [None, {}, {1: [2], 2: [1]}])
    def test_default_identity_mapping_preserves_explicit_mapping(
        self, inline, mapping
    ) -> None:
        declaration = {"kind": "sil", "pins": 3}
        raw = {"name": "X", "meta_pins": ["A", "B"]}
        if inline:
            raw["package"] = declaration
            owner = raw
        else:
            owner = {"name": "Body", "package": declaration}
            raw["package_options"] = [owner]
        if mapping is not None:
            owner["pin_map"] = mapping
        families: dict = {}
        definition = _component_from_dict(raw, Path("mapping.yaml"), families, families)
        expected = (
            {1: (1,), 2: (2,)}
            if mapping is None
            else {key: tuple(pins) for key, pins in mapping.items()}
        )
        assert definition.package_options[0].pin_map == expected

    @pytest.mark.parametrize("inline", [True, False])
    def test_generator_receives_source_component_and_option(
        self, inline, monkeypatch
    ) -> None:
        from protoboard.domain.components.footprints import SIL
        from protoboard.domain.components.package.generators import (
            KIND_GENERATORS,
            PackageGenerator,
            prism_from_footprint,
        )

        seen = []

        class SourceGenerator(PackageGenerator):
            def generate(self, ctx):
                seen.append(ctx)
                package = prism_from_footprint(SIL(n=ctx.pin_count))
                assert package is not None
                return ctx.with_package(package)

        monkeypatch.setitem(KIND_GENERATORS, "source-test", SourceGenerator)
        option = {"name": "Pitch/Size", "ref": "$source-test", "group": "Group"}
        raw = {
            "name": "Source",
            "meta_pins": ["+", "-"],
            "description": "Source description",
            "metadata": {"custom": [1, 2]},
        }
        if inline:
            raw["package"] = {"kind": "source-test"}
        else:
            raw["package_options"] = [option]
        families: dict = {}
        _component_from_dict(raw, Path("source.yaml"), families, families)
        assert len(seen) == 1
        assert seen[0].component == raw
        assert seen[0].option == ({} if inline else option)
        assert seen[0].with_values({"computed": 1}).component == raw
        assert seen[0].with_values({"computed": 1}).option == seen[0].option

    def test_component_definition_exposes_only_metapin_api(self) -> None:
        families: dict = {}
        definition = _component_from_dict(
            self._raw({1: [1], 2: [2]}),
            Path("metapins.yaml"),
            families,
            families,
        )

        assert not hasattr(definition, "pin_count")
        assert not hasattr(definition, "pin_names")
        assert not hasattr(definition, "pin_name")

    @pytest.mark.parametrize(
        "pin_map",
        [
            {1: [1], 3: [2]},
            {1: [1, 2], 2: [2]},
            {1: [4]},
            {0: [1]},
        ],
    )
    def test_rejects_invalid_mapping(self, pin_map: dict[int, list[int]]) -> None:
        families: dict = {}

        with pytest.raises(SerializationError):
            _component_from_dict(
                self._raw(pin_map),
                Path("metapins.yaml"),
                families,
                families,
            )


class TestTypedPackageReferences:
    def test_legacy_kind_is_migrated_when_reading_library(self, tmp_path):
        from structlog.testing import capture_logs

        from protoboard.services.library.loader import _read_library_file

        path = tmp_path / "components.yaml"
        path.write_text(
            "components:\n"
            "  - name: Inline\n"
            "    package: {kind: sil}\n"
            "  - name: Options\n"
            "    package_options:\n"
            "      - name: Chain\n"
            "        package: {kind: [sil, pin_header], rows: 2}\n"
            "packages:\n"
            "  - {name: template, kind: sil}\n"
        )
        with capture_logs() as logs:
            sections = _read_library_file(path)

        assert sections.components[0]["package"] == {"ref": "$sil"}
        assert sections.components[1]["package_options"][0]["package"] == {
            "ref": ["$sil", "$pin_header"],
            "rows": 2,
        }
        assert sections.packages[0]["kind"] == "sil"
        warnings = [entry for entry in logs if entry["log_level"] == "warning"]
        assert len(warnings) == 2
        assert {entry["component"] for entry in warnings} == {"Inline", "Options"}
        assert all(entry["path"] == str(path) for entry in warnings)
        assert all("deprecated" in entry["event"] for entry in warnings)

    @pytest.mark.parametrize("inline", [True, False])
    def test_package_generator_ref_accepts_parameters(self, inline: bool) -> None:
        declaration = {"ref": "$pin_header", "rows": 2}
        raw = {"name": "X", "meta_pins": ["A", "B", "C", "D"]}
        if inline:
            raw["package"] = declaration
        else:
            raw["package_options"] = [{"name": "Header", "package": declaration}]
        families: dict = {}

        definition = _component_from_dict(raw, Path("refs.yaml"), families, families)

        positions = definition.default_footprint(families).pin_positions()
        assert len({point.x for point in positions}) == 2
        assert len({point.y for point in positions}) == 2
        assert declaration == {"ref": "$pin_header", "rows": 2}

    def test_package_generator_ref_chain_preserves_source_context(
        self, monkeypatch
    ) -> None:
        from protoboard.domain.components.package.generators import (
            KIND_GENERATORS,
            PackageGenerator,
        )

        seen = []

        class Rows(PackageGenerator):
            def generate(self, ctx):
                seen.append(ctx)
                return ctx.with_values({**ctx.values, "rows": 2})

        monkeypatch.setitem(KIND_GENERATORS, "test-rows", Rows)
        raw = {
            "name": "X",
            "meta_pins": ["A", "B", "C", "D"],
            "package": {"ref": ["$test-rows", "$pin_header"]},
        }
        families: dict = {}

        definition = _component_from_dict(raw, Path("refs.yaml"), families, families)

        assert definition.default_footprint(families).pin_count() == 4
        assert seen[0].component == raw
        assert seen[0].option == {}
        assert "ref" not in seen[0].values

    def test_package_named_ref_accepts_geometry_overrides(self) -> None:
        families: dict = {}
        raw = {
            "name": "X",
            "meta_pins": ["A", "B"],
            "package": {
                "ref": "#prism_radial",
                "dims": {"lx": 7.2, "ly": 2.5, "lz": 6.5},
                "leads": {"body_offset": 5},
            },
        }

        definition = _component_from_dict(raw, Path("refs.yaml"), families, families)

        assert definition.default_footprint(families).pin_count() == 2

    @pytest.mark.parametrize(
        "declaration",
        [
            {"ref": "$sil", "kind": "sil"},
            {"ref": "$sil", "extends": "prism"},
            {"ref": "sil"},
            {"ref": "$"},
            {"ref": []},
            {"ref": ["$sil", "#prism"]},
            {"ref": "@dip-4/std"},
        ],
    )
    def test_package_ref_rejects_invalid_or_ambiguous_declarations(
        self, declaration: dict
    ) -> None:
        raw = {"name": "X", "meta_pins": ["A", "B"], "package": declaration}

        with pytest.raises(SerializationError):
            _component_from_dict(raw, Path("refs.yaml"), {}, {})

    @staticmethod
    def _raw(ref: str) -> dict[str, object]:
        return {
            "name": "X",
            "meta_pins": ["A", "B"],
            "package_options": [
                {"name": "body", "ref": ref, "pin_map": {1: [1], 2: [2]}}
            ],
        }

    def test_concrete_ref_uses_catalogue_variant_without_copying(self) -> None:
        from protoboard.domain.components.package.family import (
            PackageFamily,
            PackageVariant,
        )
        from protoboard.domain.components.package.generated_families import sil_family

        body = sil_family(2).default_variant().package
        family = PackageFamily(
            "test/chip",
            (
                PackageVariant("small", "Small chip", body),
                PackageVariant("large", "Large chip", body),
            ),
            default_id="large",
        )
        families = {family.family_id: family}
        address = family.address("small")
        raw = {"name": "C", "meta_pins": ["A", "B"], "package_options": ["#" + address]}
        contributed: dict = {}
        definition = _component_from_dict(raw, Path("refs.yaml"), families, contributed)
        (option,) = definition.package_options
        assert option.ref == address
        assert option.name == "Small chip"
        assert option.pin_map == {1: (1,), 2: (2,)}
        assert not contributed

    def test_family_ref_is_normalized_to_canonical_address(self) -> None:
        from protoboard.domain.components.package.generated_families import (
            generate_inline_families,
        )

        families = generate_inline_families()
        definition = _component_from_dict(
            self._raw("@dip-4/std"), Path("typed.yaml"), families, {}
        )

        assert definition.package_options[0].ref == "dip-4/std"

    @pytest.mark.parametrize("ref", ["dip-4/std", "!dip-4/std", "@missing"])
    def test_bare_unknown_or_unresolved_ref_is_rejected(self, ref: str) -> None:
        from protoboard.domain.components.package.generated_families import (
            generate_inline_families,
        )

        with pytest.raises((SerializationError, ValueError)):
            _component_from_dict(
                self._raw(ref),
                Path("typed.yaml"),
                generate_inline_families(),
                {},
            )

    def test_package_and_package_options_are_mutually_exclusive(self) -> None:
        raw = self._raw("@dip-4/std")
        raw["package"] = {"kind": "sil"}

        with pytest.raises(SerializationError):
            _component_from_dict(raw, Path("typed.yaml"), {}, {})

    def test_option_rejects_geometry_outside_package(self) -> None:
        raw = self._raw("@dip-4/std")
        raw["package_options"][0]["dims"] = {"lx": 7.2}  # type: ignore[index]

        with pytest.raises(SerializationError, match="unknown field 'dims'"):
            _component_from_dict(raw, Path("typed.yaml"), {}, {})

    def test_component_without_declared_package_is_rejected(self) -> None:
        raw = {"name": "X", "meta_pins": ["A", "B"]}
        families: dict = {}

        with pytest.raises(SerializationError, match="requires 'package'"):
            _component_from_dict(raw, Path("typed.yaml"), families, families)

        assert families == {}

    def test_explicit_generic_package_keeps_pin_cloud_geometry(self) -> None:
        families: dict = {}
        definition = _component_from_dict(
            {
                "name": "X",
                "meta_pins": ["A", "B"],
                "package": {"kind": "generic"},
                "pin_map": {1: [1], 2: [2]},
            },
            Path("typed.yaml"),
            families,
            families,
        )

        footprint = definition.default_footprint(families)
        assert [(p.x, p.y) for p in footprint.pin_positions()] == [(0, 0), (0, 1)]
        assert definition.package_options[0].pin_map == {1: (1,), 2: (2,)}

    def test_kind_ref_materializes_internal_family(self) -> None:
        families: dict = {}
        contributed: dict = {}
        raw = self._raw("$sil")

        definition = _component_from_dict(
            raw, Path("typed.yaml"), families, contributed
        )

        assert definition.package_options[0].ref == "X-body-package/std"
        assert "X-body-package" in contributed

    def test_named_package_ref_materializes_internal_family(
        self, tmp_path: Path
    ) -> None:
        (tmp_path / "typed.yaml").write_text(
            "packages:\n"
            "  - name: named-body\n"
            "    extends: prism\n"
            "    dims: {ly: 5.0, lx: 5.0, lz: 1.0}\n"
            "    leads:\n"
            "      direction: [0, 0, -1]\n"
            "      body_offset: {unit: 2.5, value: [[0, 1]]}\n"
            "      board_offset: default\n"
            "components:\n"
            "  - name: X\n"
            "    meta_pins: [A, B]\n"
            "    package_options:\n"
            "      - name: body\n"
            "        ref: '#named-body'\n"
            "        pin_map: {1: [1], 2: [2]}\n"
        )

        lib = load_library([tmp_path], package_families={})

        assert lib.get("X").package_options[0].ref == "X-body-package/std"
        assert "X-body-package" in lib.package_families

    @pytest.mark.parametrize("legacy_field", ["pins", "pin_names", "footprints"])
    def test_legacy_component_fields_are_rejected(self, legacy_field: str) -> None:
        raw: dict[str, object] = {
            "name": "X",
            "meta_pins": ["A", "B"],
            "package": {"kind": "sil"},
            "pin_map": {1: [1], 2: [2]},
        }
        raw[legacy_field] = {} if legacy_field != "pins" else 2

        with pytest.raises(SerializationError, match=legacy_field):
            _component_from_dict(raw, Path("legacy.yaml"), {}, {})


class TestDevboardInlinePackage:
    """A dev-board module is a component with an inline prism package whose pins
    are declared as aggregated (run-length) consecutive offsets — no footprint
    block.  Pin positions come from the package."""

    _LIB = """\
components:
  - name: MOD_2x4
    component_class: devboard
    package:
      shape: prism
      dims: {ly: 12.5, lx: 12.5, lz: 1.6}
      leads:
        direction: [0, 0, -1]
        body_offset: {unit: 2.5, value: [[3, [0, 1]], [5, 0], [3, [0, -1]]]}
        board_offset: default
      bend: 0
    meta_pins: [A, P2, P3, P4, P5, P6, P7, B]
    pin_map: {1: [1], 2: [2], 3: [3], 4: [4], 5: [5], 6: [6], 7: [7], 8: [8]}
"""

    def test_loads_as_devboard_with_package_pins(self, tmp_path: Path) -> None:
        (tmp_path / "m.yaml").write_text(self._LIB)
        lib = load_library([tmp_path])
        defn = lib.get("MOD_2x4")
        assert defn.component_class is ComponentClass.DEVBOARD
        pins = defn.default_footprint(_families(lib)).pin_positions()
        # 8 pins, cumulative from pin 1 = (0,0): down col A, jump 5, down… up col B.
        assert len(pins) == 8
        coords = [(round(p.x), round(p.y)) for p in pins]
        assert coords == [
            (0, 0),
            (0, 1),
            (0, 2),
            (0, 3),
            (5, 3),
            (5, 2),
            (5, 1),
            (5, 0),
        ]


class TestFootprintsList:
    """A component offers a ``package_options:`` list (ref or inline) instead of a
    single fixed footprint; the default/first entry derives ``defn.default_footprint()``.
    """  # noqa: E501

    def test_footprints_only_derives_default_geometry(self, tmp_path: Path) -> None:
        # No footprint:/package: block — geometry comes from the first entry.
        (tmp_path / "ic.yaml").write_text(
            "components:\n"
            "  - name: U_DIP14\n"
            "    component_class: ic\n"
            "    symbol: U\n"
            "    package_options:\n"
            "      - name: DIP-14\n"
            "        package: {kind: dip_ic}\n"
            "      - name: WDIP-14\n"
            "        package: {kind: wdip_ic}\n"
            "    meta_pins: [P1, P2, P3, P4, P5, P6, GND, P8, P9, P10, P11, P12, P13, VCC]\n"  # noqa: E501
        )
        lib = load_library([tmp_path])
        defn = lib.get("U_DIP14")
        assert defn.default_footprint(_families(lib)).pin_count() == 14
        assert len(defn.package_options) == 4
        assert defn.package_options[0].name == "DIP-14"
        assert defn.package_options[1].ref in {
            f"{family_id}/{family.variants[0].variant_id}"
            for family_id, family in lib.package_families.items()
        }

    def test_footprint_style_default_and_per_entry_override(
        self, tmp_path: Path
    ) -> None:
        from protoboard.domain.components.appearance import Appearance

        (tmp_path / "r.yaml").write_text(
            "components:\n"
            "  - name: R\n"
            "    component_class: resistor\n"
            "    symbol: R\n"
            "    meta_pins: [P1, P2]\n"
            "    footprint_style: 'color: #228822'\n"
            "    package_options:\n"
            "      - name: A\n"
            "        package: {kind: sil}\n"
            "      - name: B\n"
            "        package: {kind: sil}\n"
            "        style: 'color: #333333'\n"
            ""
        )
        defn = load_library([tmp_path]).get("R")
        # entry A inherits the list default; entry B overrides the colour.
        assert defn.package_options[0].style == Appearance(color="#228822")
        assert defn.package_options[1].style == Appearance(color="#333333")

    def test_ref_entry_resolves_against_catalogue(self, tmp_path: Path) -> None:
        from protoboard.domain.components.package.generated_families import (
            generate_inline_families,
        )

        (tmp_path / "ic.yaml").write_text(
            "components:\n"
            "  - name: U_DIP16\n"
            "    component_class: ic\n    symbol: U\n"
            "    package_options:\n"
            "      - ref: '@dip-16/std'\n"
            "    meta_pins: [P1, P2, P3, P4, P5, P6, P7, P8, P9, P10, P11, P12, P13, P14, P15, P16]\n"  # noqa: E501
        )
        lib = load_library([tmp_path], package_families=generate_inline_families())
        defn = lib.get("U_DIP16")
        assert defn.default_footprint(_families(lib)).pin_count() == 16
        assert defn.package_options[0].ref == "dip-16/std"
        assert defn.package_options[0].name == "dip-16/std"  # name defaults to ref

    def test_inline_option_resolves_via_synthesized_family(
        self, tmp_path: Path
    ) -> None:
        # An inline footprint option is registered as an @defn/name family so an
        # instance can select it via the normal resolve_component_package path.
        from protoboard.domain.components.instance import ComponentInstance
        from protoboard.domain.components.package import (
            resolve_component_package,
        )

        (tmp_path / "ic.yaml").write_text(
            "components:\n"
            "  - name: U_DIP14\n"
            "    component_class: ic\n    symbol: U\n"
            "    meta_pins: [P1, P2, P3, P4, P5, P6, P7, P8, P9, P10, P11, P12, P13, P14]\n"  # noqa: E501
            "    package_options:\n"
            "      - name: DIP-14\n        package: {kind: dip_ic}\n"
            ""
        )
        lib = load_library([tmp_path])
        defn = lib.get("U_DIP14")
        families = _families(lib)
        addr = defn.package_options[0].ref
        assert addr in {f.address("std") for f in families.values()}
        inst = ComponentInstance.new(
            definition_ref="U_DIP14",
            refdes="U1",
            value="",
            package_variant=addr,
        )
        pkg = resolve_component_package(defn, inst, families)
        assert pkg is not None and pkg.pin_count() == 14
        # The address resolves to the option family's own package.
        family_id = addr.rsplit("/", 1)[0]
        assert pkg is families[family_id].variants[0].package


class TestLibraryFilePackagesAndFamilies:
    """Library files may carry ``packages:`` (reusable generics for ``extends``)
    and ``families:`` (catalogue entries for ``ref:``) alongside ``components:``
    — same file or same directory. Builtins win on a name clash."""

    _PRISM_BODY = (
        "    dims: {ly: 12.5, lx: 12.5, lz: 1.6}\n"
        "    leads:\n"
        "      direction: [0, 0, -1]\n"
        "      body_offset: {unit: 2.5, value: [[3, [0, 1]], [5, 0], [3, [0, -1]]]}\n"
        "      board_offset: default\n"
        "    bend: 0\n"
    )

    def test_component_extends_package_from_same_file(self, tmp_path: Path) -> None:
        (tmp_path / "mod.yaml").write_text(
            "packages:\n"
            "  - name: my_module_base\n"
            "    extends: prism\n" + self._PRISM_BODY + "components:\n"
            "  - name: MOD_A\n"
            "    component_class: devboard\n"
            "    package: {extends: my_module_base}\n"
            "    meta_pins: [A, P2, P3, P4, P5, P6, P7, P8]\n"
        )
        lib = load_library([tmp_path], package_families={})
        defn = lib.get("MOD_A")
        assert defn.default_footprint(_families(lib)).pin_count() == 8

    def test_ref_resolves_family_from_same_file(self, tmp_path: Path) -> None:
        (tmp_path / "d.yaml").write_text(
            "families:\n"
            "  - family: MY-DO\n"
            "    extends: cylinder_axial\n"
            "    label: My axial body\n"
            "    color: '#112233'\n"
            "    variants:\n"
            "      - id: std\n"
            "        dims: {diameter: 1.8, length: 3.7}\n"
            "        leads: {lead_r: 0.2, lead_length: 5.6}\n"
            "components:\n"
            "  - name: D_MY\n"
            "    component_class: diode\n"
            "    symbol: D\n"
            "    package_options:\n"
            "      - ref: '@MY-DO/std'\n"
            "    meta_pins: [A, K]\n"
        )
        lib = load_library([tmp_path], package_families={})
        defn = lib.get("D_MY")
        assert defn.default_footprint(_families(lib)).pin_count() == 2
        assert defn.package_options[0].ref == "MY-DO/std"
        # The family rides on the library so the session's picker offers it.
        assert "MY-DO" in lib.package_families
        assert lib.package_families["MY-DO"].variants[0].variant_id == "std"

    def test_family_extends_package_across_files(self, tmp_path: Path) -> None:
        # The family file sorts BEFORE the packages file — order-independent,
        # like cross-file component extends (two-pass load).
        (tmp_path / "aa_parts.yaml").write_text(
            "families:\n"
            "  - family: MY-MOD\n"
            "    extends: my_module_base\n"
            "    variants:\n"
            "      - id: std\n"
            "components:\n"
            "  - name: MOD_B\n"
            "    component_class: devboard\n"
            "    package_options:\n"
            "      - ref: '@MY-MOD/std'\n"
            "    meta_pins: [P1, P2, P3, P4, P5, P6, P7, P8]\n"
        )
        (tmp_path / "zz_bases.yaml").write_text(
            "packages:\n"
            "  - name: my_module_base\n"
            "    extends: prism\n" + self._PRISM_BODY
        )
        lib = load_library([tmp_path], package_families={})
        assert lib.get("MOD_B").default_footprint(_families(lib)).pin_count() == 8
        assert "MY-MOD" in lib.package_families

    def test_builtin_family_wins_on_id_clash(self, tmp_path: Path) -> None:
        from protoboard.domain.components.package.generated_families import (
            generate_inline_families,
        )

        (tmp_path / "clash.yaml").write_text(
            "families:\n"
            "  - family: dip-16\n"  # clashes with generated
            "    extends: prism\n" + self._PRISM_BODY + "    variants:\n"
            "      - id: std\n"
            "components:\n"
            "  - name: U_CLASH\n"
            "    component_class: ic\n    symbol: U\n"
            "    package_options:\n"
            "      - ref: '@dip-16/std'\n"
            "    meta_pins: [P1, P2, P3, P4, P5, P6, P7, P8, P9, P10, P11, P12, P13, P14, P15, P16]\n"  # noqa: E501
        )
        lib = load_library([tmp_path], package_families=generate_inline_families())
        # The builtin dip-16 (16 pins) won — not the 8-pin library imposter.
        assert lib.get("U_CLASH").default_footprint(_families(lib)).pin_count() == 16
        assert "dip-16" not in lib.package_families

    def test_unknown_top_level_section_warns(self, tmp_path: Path) -> None:
        from structlog.testing import capture_logs

        (tmp_path / "typo.yaml").write_text(
            "familes:\n"  # typo for 'families'
            "  - family: LOST\n"
            "components:\n"
            "  - name: R_OK\n"
            "    component_class: resistor\n    symbol: R\n"
            "    meta_pins: [P1, P2]\n    package: {kind: sil}\n"
            ""
        )
        with capture_logs() as logs:
            lib = load_library([tmp_path], package_families={})
        assert "R_OK" in lib
        assert any(
            e["event"] == "library.unknown_section" and e.get("section") == "familes"
            for e in logs
        )


class TestOpenComponentClass:
    """``component_class`` is an OPEN tag: known values normalize to the
    ComponentClass enum, unknown ones load as-is with a warning — one new
    class in a library must never sink the whole load."""

    def test_unknown_class_loads_with_warning(self, tmp_path: Path) -> None:
        from structlog.testing import capture_logs

        (tmp_path / "k.yaml").write_text(
            "components:\n"
            "  - name: RELAY1\n"
            "    component_class: relay\n"  # not in ComponentClass
            "    symbol: K\n"
            "    meta_pins: [P1, P2, P3, P4, P5]\n    package: {kind: sil}\n"
            ""
        )
        with capture_logs() as logs:
            lib = load_library([tmp_path], package_families={})
        defn = lib.get("RELAY1")
        assert defn.component_class == "relay"  # author's label survives
        assert defn.refdes_prefix == "K"  # symbol still wins
        assert any(
            e["event"] == "library.unknown_component_class"
            and e.get("component_class") == "relay"
            for e in logs
        )

    def test_unknown_class_without_symbol_gets_x_prefix(self, tmp_path: Path) -> None:
        (tmp_path / "k.yaml").write_text(
            "components:\n"
            "  - name: THING\n"
            "    component_class: frobnicator\n"
            "    meta_pins: [P1, P2]\n    package: {kind: sil}\n"
            ""
        )
        defn = load_library([tmp_path], package_families={}).get("THING")
        assert defn.refdes_prefix == "X"  # same neutral as OTHER

    def test_known_class_normalizes_to_enum_member(self, tmp_path: Path) -> None:
        (tmp_path / "r.yaml").write_text(
            "components:\n"
            "  - name: R1\n"
            "    component_class: resistor\n"
            "    meta_pins: [P1, P2]\n    package: {kind: sil}\n"
            ""
        )
        defn = load_library([tmp_path], package_families={}).get("R1")
        assert defn.component_class is ComponentClass.RESISTOR

    def test_empty_class_still_raises(self, tmp_path: Path) -> None:
        (tmp_path / "e.yaml").write_text(
            "components:\n"
            "  - name: E1\n"
            "    component_class: ''\n"
            "    meta_pins: [P1, P2]\n    package: {kind: sil}\n"
            ""
        )
        with pytest.raises(SerializationError):
            load_library([tmp_path], package_families={})


class TestCrossFileExtends:
    """`extends:` now resolves against a global index, so a base in one file can
    be extended from another (two-pass load)."""

    def test_child_extends_base_in_another_file(self, tmp_path: Path) -> None:
        (tmp_path / "_bases.yaml").write_text(
            "components:\n"
            "  - name: _DIP14_BASE\n"
            "    component_class: ic\n"
            "    symbol: U\n"
            "    meta_pins: [P1, P2, P3, P4, P5, P6, GND, P8, P9, P10, P11, P12, P13, VCC]\n"  # noqa: E501
            "    package: {kind: dip_ic}\n"
        )
        (tmp_path / "parts.yaml").write_text(
            "components:\n"
            "  - name: 74HC00\n"
            "    extends: _DIP14_BASE\n"
            "    meta_pins: [A1, B1, Y1, P4, P5, P6, GND, P8, P9, P10, P11, P12, P13, VCC]\n"  # noqa: E501
        )
        lib = load_library([tmp_path])
        defn = lib.get("74HC00")
        assert defn.default_footprint(_families(lib)).pin_count() == 14
        assert defn.refdes_prefix == "U"  # symbol inherited cross-file
        assert defn.meta_pin(1).labels[0] == "A1"
        assert defn.meta_pin(7).labels[0] == "GND"
        assert "_DIP14_BASE" not in lib  # templates not placeable

    def test_unknown_extends_still_raises(self, tmp_path: Path) -> None:
        (tmp_path / "p.yaml").write_text(
            "components:\n"
            "  - name: Orphan\n    extends: _NOPE\n"
            "    meta_pins: [P1, P2]\n    package: {kind: sil}\n\n"
        )
        with pytest.raises(SerializationError):
            load_library([tmp_path])


class TestKindPackage:
    """A ``kind:`` package field names a parameterized body; its geometry is the
    same prism the existing generator builds for the matching footprint."""

    def test_build_kind_dip_ic_matches_dual_row_prism(self) -> None:
        from protoboard.domain.components.package.kind import (
            GeneratorContext,
            build_kind_package,
        )

        # dip_ic + 14 pins == a narrow DIP-14 prism: two rows of 7 pins, 3 holes
        # apart, with the declared kind stamped on so the renderer can draw the
        # notch.
        ctx = build_kind_package("dip_ic", GeneratorContext(pin_count=14))
        built = ctx.package
        assert built is not None
        assert built.kind == "dip_ic"  # type: ignore[attr-defined]
        assert built.pin_count() == 14
        pins = built.pin_positions()
        xs = sorted({round(p.x, 1) for p in pins})
        assert xs == [0.0, 3.0]  # two rows 3 holes apart

    def test_kind_pin_count_from_component_pins(self, tmp_path: Path) -> None:
        # The component declares its pin count; the kind package builds from it.
        (tmp_path / "ic.yaml").write_text(
            "components:\n"
            "  - name: U_DIP14\n"
            "    component_class: ic\n"
            "    symbol: U\n"
            "    package: {kind: dip_ic}\n"
            "    meta_pins: [P1, P2, P3, P4, P5, P6, GND, P8, P9, P10, P11, P12, P13, VCC]\n"  # noqa: E501
        )
        lib = load_library([tmp_path])
        defn = lib.get("U_DIP14")
        assert defn.default_footprint(_families(lib)).pin_count() == 14
        assert defn.refdes_prefix == "U"

    def test_odd_pin_count_for_dip_is_rejected(self) -> None:
        from protoboard.domain.components.package import PackageDefError
        from protoboard.domain.components.package.kind import (
            GeneratorContext,
            build_kind_package,
        )

        with pytest.raises(PackageDefError):
            build_kind_package("dip_ic", GeneratorContext(pin_count=13))

    def test_unknown_kind_rejected(self) -> None:
        from protoboard.domain.components.package import PackageDefError
        from protoboard.domain.components.package.kind import (
            GeneratorContext,
            build_kind_package,
        )

        with pytest.raises(PackageDefError):
            build_kind_package("nope", GeneratorContext(pin_count=14))


class TestComponentStyle:
    """A component may carry a visual-only ``style:`` override string."""

    def test_parses_color_and_corner_radius(self, tmp_path: Path) -> None:
        from protoboard.domain.components.appearance import Appearance

        (tmp_path / "c.yaml").write_text(
            "components:\n"
            "  - name: R_BLACK\n"
            "    component_class: resistor\n"
            "    meta_pins: [P1, P2]\n    package: {kind: sil}\n"
            "    style: 'color: #1a1a1a; corner-radius: 0.4'\n"
            ""
        )
        defn = load_library([tmp_path]).get("R_BLACK")
        assert defn.appearance == Appearance(color="#1a1a1a", corner_radius_mm=(0.4,))

    def test_absent_style_is_none(self, tmp_path: Path) -> None:
        (tmp_path / "c.yaml").write_text(
            "components:\n"
            "  - name: R_PLAIN\n    component_class: resistor\n"
            "    meta_pins: [P1, P2]\n    package: {kind: sil}\n\n"
        )
        assert load_library([tmp_path]).get("R_PLAIN").appearance is None

    def test_short_hex_accepted(self, tmp_path: Path) -> None:
        from protoboard.domain.components.appearance import Appearance

        (tmp_path / "c.yaml").write_text(
            "components:\n"
            "  - name: R3\n    component_class: resistor\n"
            "    meta_pins: [P1, P2]\n    package: {kind: sil}\n    style: 'color: #abc'\n"  # noqa: E501
            ""
        )
        assert load_library([tmp_path]).get("R3").appearance == Appearance(color="#abc")

    def test_multi_value_corner_radius(self, tmp_path: Path) -> None:
        from protoboard.domain.components.appearance import Appearance

        (tmp_path / "c.yaml").write_text(
            "components:\n"
            "  - name: R4\n    component_class: resistor\n"
            "    meta_pins: [P1, P2]\n    package: {kind: sil}\n"
            "    style: 'corner-radius: 2 2 0 0'\n"
            ""
        )
        assert load_library([tmp_path]).get("R4").appearance == Appearance(
            corner_radius_mm=(2.0, 2.0, 0.0, 0.0)
        )

    def test_bad_hex_rejected(self, tmp_path: Path) -> None:
        (tmp_path / "c.yaml").write_text(
            "components:\n"
            "  - name: RBAD\n    component_class: resistor\n"
            "    meta_pins: [P1, P2]\n    package: {kind: sil}\n    style: 'color: red'\n"  # noqa: E501
            ""
        )
        with pytest.raises(SerializationError):
            load_library([tmp_path])

    def test_negative_radius_rejected(self, tmp_path: Path) -> None:
        (tmp_path / "c.yaml").write_text(
            "components:\n"
            "  - name: RNEG\n    component_class: resistor\n"
            "    meta_pins: [P1, P2]\n    package: {kind: sil}\n"
            "    style: 'corner-radius: -1'\n"
            ""
        )
        with pytest.raises(SerializationError):
            load_library([tmp_path])

    def test_unknown_property_rejected(self, tmp_path: Path) -> None:
        (tmp_path / "c.yaml").write_text(
            "components:\n"
            "  - name: RUNK\n    component_class: resistor\n"
            "    meta_pins: [P1, P2]\n    package: {kind: sil}\n    style: 'fill: #abc'\n"  # noqa: E501
            ""
        )
        with pytest.raises(SerializationError):
            load_library([tmp_path])

    def test_legacy_appearance_block_is_ignored(self, tmp_path: Path) -> None:
        # The old ``appearance:`` mapping is no longer read; only ``style:`` is.
        # A leftover block yields no override (silently ignored, not an error).
        (tmp_path / "c.yaml").write_text(
            "components:\n"
            "  - name: ROLD\n    component_class: resistor\n"
            "    meta_pins: [P1, P2]\n    package: {kind: sil}\n"
            "    appearance: {color: '#1a1a1a'}\n\n"
        )
        assert load_library([tmp_path]).get("ROLD").appearance is None


class TestConsolidatedPassives:
    """The shipped passives are consolidated to generic R / C / C_POL, each
    offering its bodies as a package_options: list. These assert the consolidation
    preserves the default geometry and identity (no silent regression)."""

    def _lib(self) -> "ComponentLibrary":
        from protoboard.paths import BUILTIN_LIBRARY_DIR
        from protoboard.services.library.package_family_loader import (
            load_full_package_catalogue,
        )

        return load_library([BUILTIN_LIBRARY_DIR], load_full_package_catalogue())

    def test_generic_R_default_geometry_and_offers(self) -> None:
        lib = self._lib()
        defn = lib.get("R")
        assert defn.refdes_prefix == "R"
        # Default body = the first offered footprint (DIN-0207 axial) now that the
        # dead ``footprint: TwoPin`` default was dropped — the neutral generic
        # default is gone, the picker's first real body wins.
        pins = [
            (round(p.x), round(p.y))
            for p in defn.default_footprint(_families(lib)).pin_positions()
        ]
        assert pins == [(0, 0), (3, 0)]
        names = [o.name for o in defn.package_options]
        assert "DIN-0207" in names and "SMD-0805" in names
        assert defn.default_value == "?"

    def test_generic_C_and_C_POL(self) -> None:
        lib = self._lib()
        c = lib.get("C")
        cp = lib.get("C_POL")
        assert c.refdes_prefix == "C" and cp.refdes_prefix == "C"
        assert (
            cp.meta_pin(1).labels[0] == "+" and cp.meta_pin(2).labels[0] == "-"
        )  # polarity kept
        from protoboard.domain.components.package.generated_families import (
            offered_package_options,
        )

        families = _families(lib)
        assert [o.name for o in offered_package_options(c, families)] == [
            "Disc-D5",
            "Disc-D7",
            "Disc-D10",
            "SMD-0805",
            "SMD-0603",
        ]
        (family,) = cp.package_options
        assert family.ref == "c-tht/radial-electrolytic"
        options = offered_package_options(cp, families)
        assert [o.name for o in options] == [
            v.package.display_label for v in families[family.ref].variants
        ]
        assert all(o.pin_map == {1: (1,), 2: (2,)} for o in options)
        assert all(o.group == "Metal electrolytic" for o in options)

    def test_foil_capacitor_builds_custom_prism(self) -> None:
        from protoboard.domain.components.package import Prism, resolve_variant

        lib = self._lib()
        definition = lib.get("C_FOIL")
        option = definition.package_options[0]
        assert option.name == "5mm/7.2x2.5x6.5"
        variant = resolve_variant(_families(lib), option.ref)
        assert variant is not None
        assert isinstance(variant.package, Prism)
        assert variant.package.size_mm is not None
        assert variant.package.size_mm.lx == pytest.approx(7.2)
        assert variant.package.size_mm.ly == pytest.approx(2.5)
        assert variant.package.size_mm.lz == pytest.approx(6.5)
        assert variant.package.leads.body_offset_mm[0].dx == pytest.approx(5.0)
        assert option.pin_map == {1: (1,), 2: (2,)}
        positions = variant.package.pin_positions()
        assert abs(positions[1].x - positions[0].x) == pytest.approx(2.0)

    def test_named_prism_options_build_independent_packages(self) -> None:
        from protoboard.domain.components.package import resolve_variant

        families: dict = {}
        definition = _component_from_dict(
            {
                "name": "X",
                "meta_pins": ["A", "B"],
                "package_options": [
                    {"name": "5mm@7.2x2.5x6.5", "ref": "$prism-kind-from-name"},
                    {"name": "7.5mm@10x3x8", "ref": "$prism-kind-from-name"},
                ],
            },
            Path("named-prisms.yaml"),
            families,
            families,
        )

        assert [option.pin_map for option in definition.package_options] == [
            {1: (1,), 2: (2,)},
            {1: (1,), 2: (2,)},
        ]
        first, second = (
            resolve_variant(families, option.ref)
            for option in definition.package_options
        )
        assert first is not None and second is not None
        assert first.package.pin_positions()[1].x == pytest.approx(2.0)
        assert second.package.pin_positions()[1].x == pytest.approx(3.0)

    @pytest.mark.parametrize("name", ["5-7-2-6", "5:7:2:6"])
    def test_radial_generator_uses_subclass_format(self, name: str) -> None:
        from protoboard.domain.components.package.generators.base import (
            GeneratorContext,
        )
        from protoboard.domain.components.package.generators.generic_prism import (
            GenericPrismGenerator,
        )

        class CustomPrism(GenericPrismGenerator):
            format = (
                r"(?P<raster>\d+)-(?P<lx>\d+)-(?P<ly>\d+)-(?P<lz>\d+)",
                r"(?P<raster>\d+):(?P<lx>\d+):(?P<ly>\d+):(?P<lz>\d+)",
            )

        ctx = GeneratorContext(
            2,
            values={
                "dims": {"lx": "auto", "ly": "auto", "lz": "auto"},
                "leads": {"body_offset": "auto"},
            },
            option={"name": name},
        )
        result = CustomPrism().generate(ctx)
        assert result.values["dims"] == {"lx": 7.0, "ly": 2.0, "lz": 6.0}
        assert result.values["leads"]["body_offset"] == [5.0, 0.0]

    def test_radial_generator_uses_named_groups_for_dimensions(self) -> None:
        from protoboard.domain.components.package.generators.base import (
            GeneratorContext,
        )
        from protoboard.domain.components.package.generators.generic_prism import (
            GenericPrismGenerator,
        )

        class CustomPrism(GenericPrismGenerator):
            format = (r"(?P<raster>\d+)-(?P<width>\d+)",)

        ctx = GeneratorContext(
            2,
            values={"dims": {"width": "auto"}, "leads": {"body_offset": "auto"}},
            option={"name": "5-7"},
        )
        assert CustomPrism().generate(ctx).values["dims"] == {"width": 7.0}

    @pytest.mark.parametrize(
        "name",
        ["5mm_7.2x2.5x6.5", "5mm@7.2x2.5", "0mm@7.2x2.5x6.5", "6mm@7.2x2.5x6.5"],
    )
    def test_named_prism_rejects_invalid_geometry(self, name: str) -> None:
        from protoboard.domain.components.package import PackageDefError

        with pytest.raises(PackageDefError, match="prism-kind-from-name option"):
            _component_from_dict(
                {
                    "name": "X",
                    "meta_pins": ["A", "B"],
                    "package_options": [{"name": name, "ref": "$prism-kind-from-name"}],
                },
                Path("named-prisms.yaml"),
                {},
                {},
            )

    def test_named_prism_requires_two_meta_pins(self) -> None:
        from protoboard.domain.components.package import PackageDefError

        with pytest.raises(PackageDefError, match="exactly two pins"):
            _component_from_dict(
                {
                    "name": "X",
                    "meta_pins": ["A", "B", "C"],
                    "package_options": [
                        {"name": "5mm@7.2x2.5x6.5", "ref": "$prism-kind-from-name"}
                    ],
                },
                Path("named-prisms.yaml"),
                {},
                {},
            )

    @pytest.mark.parametrize("name", ["C", "C_POL"])
    def test_radial_capacitor_packages_remain_rigid(self, name: str) -> None:
        from protoboard.domain.components.package.family import resolve_variant
        from protoboard.domain.components.package.generated_families import (
            offered_package_options,
        )
        from protoboard.domain.components.package.reach import package_to_bend_specs

        library = self._lib()
        families = _families(library)
        options = [
            option
            for option in offered_package_options(library.get(name), families)
            if option.ref.startswith("c-tht/")
        ]
        assert options
        for option in options:
            variant = resolve_variant(families, option.ref)
            assert variant is not None
            assert package_to_bend_specs(variant.package) == {}

    def test_consolidated_names_dropped_aliases_kept(self) -> None:
        lib = self._lib()
        # The per-size component names are gone…
        for gone in ("R_SMD_0805", "R_SMD_0603", "C_SMD_0805", "C_Disc"):
            assert gone not in lib


class TestMigratedICs:
    """ICs are migrated off footprint:{type:DIP} onto pins+kind:dip_ic; shared
    opamp pinouts stay as templates, the rest carry per-component meta_pin_labels.
    These guard that the migration kept every IC's geometry and pin labels."""

    def _lib(self) -> "ComponentLibrary":
        from protoboard.paths import BUILTIN_LIBRARY_DIR
        from protoboard.services.library.package_family_loader import (
            load_full_package_catalogue,
        )

        return load_library([BUILTIN_LIBRARY_DIR], load_full_package_catalogue())

    def test_override_children_keep_pinout(self) -> None:
        lib = self._lib()
        for name, pc, pin, label in (
            ("74HC00", 14, 7, "GND"),
            ("74HC00", 14, 14, "VCC"),
            ("CD4001", 14, 7, "VSS"),
            ("74HC245", 20, 10, "GND"),
        ):
            d = lib.get(name)
            assert d.default_footprint(_families(lib)).pin_count() == pc
            assert d.meta_pin(pin).labels[0] == label

    def test_kept_opamp_templates_still_feed_children(self) -> None:
        # Inherit-only children resolve their pinout through the surviving
        # _DUAL_OPAMP_* / _QUAD_OPAMP templates (a genuine shared pinout).
        lib = self._lib()
        assert lib.get("LM358").meta_pin(4).labels[0] == "GND"  # _DUAL_OPAMP_SS
        assert lib.get("TL072").meta_pin(4).labels[0] == "VEE"  # _DUAL_OPAMP_DS
        assert lib.get("LM324").meta_pin(11).labels[0] == "GND"  # _QUAD_OPAMP
        # Templates remain non-placeable (_-prefixed).
        assert "_DUAL_OPAMP_SS" not in lib

    def test_dropped_741_template_pinout_inlined(self) -> None:
        lib = self._lib()
        assert "_SINGLE_OPAMP_741" not in lib
        for name in ("uA741", "TL071", "LM741"):
            d = lib.get(name)
            assert d.default_footprint(_families(lib)).pin_count() == 8
            assert d.meta_pin(4).labels[0] == "VEE" and d.meta_pin(8).labels[0] == "NC"

    def test_dip_geometry_and_notch_via_kind(self) -> None:
        from typing import cast

        from protoboard.domain.components.package.shapes import Prism
        from protoboard.services.rendering.packages import (
            DipIcRenderer,
            PrismRenderer,
            renderer_for,
        )
        from protoboard.services.rendering.prism_silhouette import DipSilhouette

        lib = self._lib()
        d = lib.get("74HC00")
        prism = cast(Prism, d.default_footprint(_families(lib)))
        assert prism.kind == "dip_ic"
        # The declared kind dispatches the DIP-IC renderer (notched body).
        assert renderer_for(prism) is DipIcRenderer
        # White-box: _silhouette lives on PrismRenderer (DipIcRenderer's base);
        # the @register_renderer TypeVar widens the decorated class back to
        # type[PackageRenderer] for pyright, hiding the subtype method.
        renderer = renderer_for(prism)(prism)
        assert isinstance(renderer, PrismRenderer)
        assert isinstance(renderer._silhouette(prism), DipSilhouette)
        # DIP-28 parts are wide.
        wide = lib.get("ATmega328P").default_footprint(_families(lib))
        assert cast(Prism, wide).kind == "wdip_ic"

    def test_regulators_untouched(self) -> None:
        # TO92/TO220 regulators keep their footprint (not dip_ic) and pinouts.
        lib = self._lib()
        assert lib.get("7805").meta_pin(1).labels[0] == "IN"
        assert lib.get("LM317").meta_pin(1).labels[0] == "ADJ"
        assert lib.get("7805").default_footprint(_families(lib)).pin_count() == 3


class TestRigidPackageOption:
    """A rigid package reference (SMD) drives the footprint and drops bend;
    a bendable axial ref leaves the footprint and bend intact."""

    _LIB = """\
components:
  - name: R_SMD
    component_class: resistor
    meta_pins: [P1, P2]
    package_options:
      - {name: SMD-0805, ref: "@chip-smd/imperial/0805"}
  - name: R_AXIAL
    component_class: resistor
    meta_pins: [P1, P2]
    package_options:
      - {name: DIN-0207, ref: "@r-tht/DIN/0207"}
"""

    def _lib(self, tmp_path: Path) -> ComponentLibrary:
        from protoboard.services.library.package_family_loader import (
            load_full_package_catalogue,
        )

        (tmp_path / "p.yaml").write_text(self._LIB)
        return load_library([tmp_path], load_full_package_catalogue())

    def test_rigid_smd_ref_overrides_footprint_and_clears_bend(
        self,
        tmp_path: Path,
    ) -> None:
        from protoboard.domain.components.package import Package

        lib = self._lib(tmp_path)
        defn = lib.get("R_SMD")
        # The SMD body itself implements the footprint API: rigid 1-hole pin
        # spacing and no bendable leads.
        package = defn.default_footprint(_families(lib))
        assert isinstance(package, Package)
        xs = sorted({round(p.x, 1) for p in package.pin_positions()})
        assert xs == [0.0, 1.0]
        from protoboard.domain.components.package import effective_bend_specs

        assert set(effective_bend_specs(defn, families=_families(lib))) == {2}

    def test_bendable_axial_ref_keeps_footprint_and_bend(
        self,
        tmp_path: Path,
    ) -> None:
        lib = self._lib(tmp_path)
        defn = lib.get("R_AXIAL")
        # An axial cylinder is not rigid (it bends): the referenced variant IS
        # the default geometry now, and the bendable leads survive.
        from protoboard.domain.components.package import is_rigid_package
        from protoboard.domain.components.package.component_package import (
            resolve_component_package,
        )

        package = resolve_component_package(defn, None, _families(lib))
        assert not is_rigid_package(package)
        assert package.pin_count() == 2
        from protoboard.domain.components.package import effective_bend_specs

        assert set(effective_bend_specs(defn, families=_families(lib))) == {1, 2}

    def test_no_catalogue_skips_ref_only_parts(
        self,
        tmp_path: Path,
    ) -> None:
        # With an explicit empty catalogue the ref — the parts' ONLY geometry
        # source — cannot resolve: the parts are skipped with a warning
        # instead of sinking the library (same policy as a malformed package).

        (tmp_path / "p.yaml").write_text(self._LIB)
        with pytest.raises(SerializationError, match="did not resolve"):
            load_library([tmp_path], {})


class TestLoadLibrary:
    def test_load_single_directory(self) -> None:
        lib = load_library([FIXTURES])
        assert isinstance(lib, ComponentLibrary)
        names = sorted(lib.names())
        assert "R" in names and "C" in names and "LM358" in names and "BC547" in names

    def test_get_lm358(self) -> None:
        lib = load_library([FIXTURES])
        defn = lib.get("LM358")
        assert isinstance(defn, ComponentDefinition)
        assert defn.name == "LM358"
        # DIP-8 geometry: two rows of 4 pins, columns 3 holes apart.
        package = defn.default_footprint(_families(lib))
        assert package.pin_count() == 8
        xs = sorted({round(p.x, 1) for p in package.pin_positions()})
        assert xs == [0.0, 3.0]
        assert len(defn.meta_pins) == 8
        assert defn.meta_pin(1).labels[0] == "OUT_A"
        assert defn.meta_pin(8).labels[0] == "VCC"

    def test_get_resistor(self) -> None:
        lib = load_library([FIXTURES])
        defn = lib.get("R")
        # Two-pin declared generic prism: a single in-line pair of rigid pads.
        from protoboard.domain.components.package import is_rigid_package
        from protoboard.domain.components.package.component_package import (
            resolve_component_package,
        )

        package = resolve_component_package(defn, None, _families(lib))
        assert is_rigid_package(package)
        assert len(defn.meta_pins) == 2
        pins = [(round(p.x), round(p.y)) for p in package.pin_positions()]
        assert pins == [(0, 0), (0, 1)]
        # Pin names not declared → defaults.
        assert defn.meta_pin(1).labels[0] == "P1"
        assert defn.meta_pin(2).labels[0] == "P2"

    def test_get_to92_transistor(self) -> None:
        lib = load_library([FIXTURES])
        defn = lib.get("BC547")
        # TO-92 catalogue body → single in-line row of 3 pins (along x).
        package = defn.default_footprint(_families(lib))
        assert package.pin_count() == 3
        ys = {round(p.y) for p in package.pin_positions()}
        assert ys == {0}  # single row
        assert len(defn.meta_pins) == 3
        assert defn.meta_pin(1).labels[0] == "C"
        assert defn.meta_pin(2).labels[0] == "B"
        assert defn.meta_pin(3).labels[0] == "E"

    def test_unknown_component_raises(self) -> None:
        lib = load_library([FIXTURES])
        with pytest.raises(KeyError):
            lib.get("UNKNOWN")

    def test_contains(self) -> None:
        lib = load_library([FIXTURES])
        assert "LM358" in lib
        assert "NotThere" not in lib


class TestLibraryOverride:
    def test_first_directory_wins(self, tmp_path: Path) -> None:
        # User override directory contains a redefinition of LM358.
        override_dir = tmp_path / "override"
        override_dir.mkdir()
        (override_dir / "custom.yaml").write_text("""
components:
  - name: LM358
    description: "Customized op-amp"
    meta_pins: [P1, P2, P3, P4, P5, P6, P7, P8]
    package: {kind: dip_ic}
""")
        lib = load_library([override_dir, FIXTURES])
        defn = lib.get("LM358")
        assert defn.description == "Customized op-amp"

    def test_second_directory_supplements(self, tmp_path: Path) -> None:
        # Second directory introduces a component absent in the first.
        extra_dir = tmp_path / "extra"
        extra_dir.mkdir()
        (extra_dir / "more.yaml").write_text("""
components:
  - name: NEW_PART
    description: "New"
    meta_pins: [P1, P2, P3, P4]
    package: {kind: sil}
""")
        lib = load_library([FIXTURES, extra_dir])
        assert "NEW_PART" in lib
        assert "LM358" in lib  # still present from FIXTURES


class TestAliasInheritance:
    """An alias is the parent definition under a different name — it inherits
    every field, including footprints / default_value."""

    def test_alias_inherits_package_ref_and_value(
        self,
        tmp_path: Path,
    ) -> None:
        d = tmp_path / "lib"
        d.mkdir()
        (d / "parts.yaml").write_text("""
components:
  - name: R
    description: "Resistor"
    component_class: resistor
    meta_pins: [P1, P2]
    package_options:
      - {name: DIN-0207, ref: "@r-tht/DIN/0207", pin_map: {1: [1], 2: [2]}}
    default_value: "?"
    aliases:
      - R_Axial_DIN0207
      - R_0603_1608Metric
""")
        lib = load_library([d])
        parent = lib.get("R")
        for alias_name in ("R_Axial_DIN0207", "R_0603_1608Metric"):
            a = lib.get(alias_name)
            assert (
                a.default_package_ref()
                == parent.default_package_ref()
                == "r-tht/DIN/0207"
            )
            assert a.default_value == parent.default_value == "?"
            assert a.component_class == parent.component_class


class TestLibraryErrors:
    def test_invalid_yaml_raises(self, tmp_path: Path) -> None:
        bad_dir = tmp_path / "bad"
        bad_dir.mkdir()
        (bad_dir / "broken.yaml").write_text("this is: : not valid")
        with pytest.raises(SerializationError):
            load_library([bad_dir])

    def test_removed_footprint_field_skips_part(self, tmp_path: Path) -> None:
        # The legacy field is rejected per-part (skip + hint), not per-library.
        from structlog.testing import capture_logs

        bad_dir = tmp_path / "bad"
        bad_dir.mkdir()
        (bad_dir / "x.yaml").write_text("""
components:
  - name: X
    footprint:
      type: SIL
      pins: 4
""")
        with capture_logs() as logs:
            lib = load_library([bad_dir])
        assert "X" not in lib
        assert any(
            "'footprint:' field was removed" in str(e.get("error")) for e in logs
        )

    def test_missing_footprint_raises(self, tmp_path: Path) -> None:
        bad_dir = tmp_path / "bad"
        bad_dir.mkdir()
        (bad_dir / "x.yaml").write_text("""
components:
  - name: X
""")
        with pytest.raises(SerializationError):
            load_library([bad_dir])

    def test_dip_odd_pins_skips_part(self, tmp_path: Path) -> None:
        # An unrealisable kind (odd DIP) is a PackageDefError → part skipped.
        bad_dir = tmp_path / "bad"
        bad_dir.mkdir()
        (bad_dir / "x.yaml").write_text("""
components:
  - name: X
    meta_pins: [P1, P2, P3, P4, P5, P6, P7]
    package: {kind: dip_ic}
""")
        lib = load_library([bad_dir])
        assert "X" not in lib

    def test_nonexistent_directory_raises(self, tmp_path: Path) -> None:
        with pytest.raises(FileNotFoundError):
            load_library([tmp_path / "does_not_exist"])

    def test_empty_directory_yields_empty_library(self, tmp_path: Path) -> None:
        empty = tmp_path / "empty"
        empty.mkdir()
        lib = load_library([empty])
        assert list(lib.names()) == []


class TestExtendsResolution:
    """Tests for the 'extends' template inheritance mechanism."""

    def _make_lib(self, tmp_path: Path, yaml: str) -> "ComponentLibrary":
        d = tmp_path / "lib"
        d.mkdir(exist_ok=True)
        (d / "parts.yaml").write_text(yaml)
        return load_library([d])

    def test_extends_inherits_footprint_and_class(self, tmp_path: Path) -> None:
        lib = self._make_lib(
            tmp_path,
            """
components:
  - name: _BASE
    component_class: transistor_npn
    package_options: [{name: TO92, ref: "@q-tht/TO-92", pin_map: {1: [1], 2: [2], 3: [3]}}]
    meta_pins: [C, B, E]
  - name: MyNPN
    extends: _BASE
    description: "custom npn"
""",  # noqa: E501
        )
        defn = lib.get("MyNPN")
        from protoboard.domain.components.definition import ComponentClass

        # TO-92 catalogue body → single in-line row of 3 pins, inherited
        # via extends (the row runs along x in the package frame).
        package = defn.default_footprint(_families(lib))
        assert package.pin_count() == 3
        assert {round(p.y) for p in package.pin_positions()} == {0}
        assert len(defn.meta_pins) == 3
        assert defn.meta_pin(1).labels[0] == "C"
        assert defn.component_class == ComponentClass.TRANSISTOR_NPN
        assert defn.description == "custom npn"

    def test_template_not_placeable(self, tmp_path: Path) -> None:
        lib = self._make_lib(
            tmp_path,
            """
components:
  - name: _TMPL
    component_class: transistor_npn
    package_options: [{name: TO92, ref: "@q-tht/TO-92", pin_map: {1: [1], 2: [2], 3: [3]}}]
    meta_pins: [C, B, E]
  - name: RealPart
    extends: _TMPL
""",  # noqa: E501
        )
        assert "_TMPL" not in lib
        assert "RealPart" in lib

    def test_child_overrides_meta_pin_labels(self, tmp_path: Path) -> None:
        lib = self._make_lib(
            tmp_path,
            """
components:
  - name: _BASE
    component_class: transistor_npn
    package_options: [{name: TO92, ref: "@q-tht/TO-92", pin_map: {1: [1], 2: [2], 3: [3]}}]
    meta_pins: [C, B, E]
  - name: AltPinout
    extends: _BASE
    meta_pins: [E, B, C]
""",  # noqa: E501
        )
        defn = lib.get("AltPinout")
        assert defn.meta_pin(1).labels[0] == "E"
        assert defn.meta_pin(3).labels[0] == "C"

    def test_multilevel_extends(self, tmp_path: Path) -> None:
        lib = self._make_lib(
            tmp_path,
            """
components:
  - name: _NPN
    component_class: transistor_npn
    package_options: [{name: TO92, ref: "@q-tht/TO-92", pin_map: {1: [1], 2: [2], 3: [3]}}]
  - name: _NPN_CBE
    extends: _NPN
    meta_pins: [C, B, E]
  - name: BC547
    extends: _NPN_CBE
    description: "NPN 45V"
""",  # noqa: E501
        )
        defn = lib.get("BC547")
        assert defn.meta_pin(2).labels[0] == "B"
        assert defn.description == "NPN 45V"

    def test_circular_extends_raises(self, tmp_path: Path) -> None:
        with pytest.raises(SerializationError, match="circular"):
            self._make_lib(
                tmp_path,
                """
components:
  - name: A
    extends: B
    package_options: [{name: TO92, ref: "@q-tht/TO-92"}]
  - name: B
    extends: A
    package_options: [{name: TO92, ref: "@q-tht/TO-92"}]
""",
            )

    def test_unknown_extends_target_raises(self, tmp_path: Path) -> None:
        with pytest.raises(SerializationError, match="unknown template"):
            self._make_lib(
                tmp_path,
                """
components:
  - name: MyPart
    extends: _NONEXISTENT
    package_options: [{name: TO92, ref: "@q-tht/TO-92"}]
""",
            )

    def test_fixture_bc547_inherits_correctly(self) -> None:
        lib = load_library([FIXTURES])
        defn = lib.get("BC547")
        from protoboard.domain.components.definition import ComponentClass

        assert defn.meta_pin(1).labels[0] == "C"
        assert defn.component_class == ComponentClass.TRANSISTOR_NPN

    def test_empty_directory_yields_empty_library(self, tmp_path: Path) -> None:
        empty = tmp_path / "empty"
        empty.mkdir()
        lib = load_library([empty])
        assert list(lib.names()) == []


class TestParametricConnectors:
    def test_connectors_resolve_parametrically(self) -> None:
        # headers.yaml carries parametric entries (variable pin count); the
        # historical fixed-count names synthesize on lookup.  The pin-name
        # presets (UART/I2C/…) were deliberately dropped with that rewrite —
        # they return as generator-side per-count config (docs/todo.md).
        from protoboard.services.library.package_family_loader import (
            load_full_package_catalogue,
        )

        lib = load_library(
            [FIXTURES.parent.parent.parent / "library"],
            load_full_package_catalogue(),
        )
        assert lib.get("PinHeader").parametric_pins
        defn = lib.get("PinHeader_1x04")
        assert len(defn.meta_pins) == 4
        assert not defn.parametric_pins
        assert len(defn.meta_pins) == 4


class TestPackageInLibrary:
    """Components may declare a parametric ``package:`` instead of footprint."""

    def _write(self, tmp_path: Path, text: str) -> Path:
        d = tmp_path / "lib"
        d.mkdir()
        (d / "parts.yaml").write_text(text)
        return d

    def test_component_with_package_loads(self, tmp_path: Path) -> None:
        d = self._write(
            tmp_path,
            """
components:
  - name: C_POL
    component_class: capacitor_polar
    meta_pins: ["+", "-"]
    pin_map: {1: [1], 2: [2]}
    package:
      extends: cylinder_radial
      dims: {diameter: 6.3, length: 11.0}
      leads:
        body_offset: {unit: 2.5, value: [[1, 0]]}
      bend: 4.0
""",
        )
        lib = load_library([d])
        defn = lib.get("C_POL")
        assert defn.package_options[0].ref.startswith("C_POL-package/")
        assert len(defn.meta_pins) == 2
        # footprint pin positions come from the package
        assert defn.default_footprint(_families(lib)).pin_positions()[0].x == 0.0

    def test_package_component_needs_no_footprint(self, tmp_path: Path) -> None:
        d = self._write(
            tmp_path,
            """
components:
  - name: R
    component_class: resistor
    meta_pins: [P1, P2]
    pin_map: {1: [1], 2: [2]}
    package:
      extends: cylinder_axial
      dims: {diameter: 2.5, length: 6.3}
      leads: {lead_r: 0.27, lead_length: 32.0}
""",
        )
        lib = load_library([d])
        assert len(lib.get("R").meta_pins) == 2

    def test_malformed_package_skips_component_not_crash(self, tmp_path: Path) -> None:
        # Missing required dims (null) → package won't build → component skipped,
        # but the rest of the library still loads.
        d = self._write(
            tmp_path,
            """
components:
  - name: BadPart
    component_class: resistor
    package:
      extends: cylinder_axial
      leads: {lead_r: 0.27, lead_length: 32.0}
  - name: GoodPart
    meta_pins: [P1, P2]
    package: {kind: sil}
""",
        )
        lib = load_library([d])
        assert "BadPart" not in lib  # malformed package → skipped
        assert "GoodPart" in lib  # rest loads fine


class TestGroupedPins:
    @staticmethod
    def _load(raw: dict, generics: dict | None = None) -> ComponentDefinition:
        families: dict = {}
        return _component_from_dict(
            raw, Path("pins.yaml"), families, families, generics
        )

    def test_component_and_package_counts_are_independent(self) -> None:
        definition = self._load(
            {
                "name": "X",
                "pins": {"count": 2, "meta": ["A", "B"]},
                "package": {
                    "ref": "$sil",
                    "pins": {"count": 3, "map": {1: [1, 3], 2: 2}},
                },
            }
        )
        assert [pin.labels for pin in definition.meta_pins] == [("A",), ("B",)]
        assert definition.package_options[0].pin_map == {1: (1, 3), 2: (2,)}

    @pytest.mark.parametrize("mapping", [None, "auto", {1: 2, 2: 1}])
    def test_option_grouped_mapping(self, mapping: object) -> None:
        option = {"name": "Body", "package": {"ref": "$sil"}, "pins": {"count": None}}
        if mapping is not None:
            option["pins"]["map"] = mapping
        definition = self._load(
            {"name": "X", "pins": {"meta": ["A", "B"]}, "package_options": [option]}
        )
        expected = (
            {1: (2,), 2: (1,)} if isinstance(mapping, dict) else {1: (1,), 2: (2,)}
        )
        assert definition.package_options[0].pin_map == expected

    def test_count_without_meta_creates_default_labels(self) -> None:
        definition = self._load(
            {"name": "X", "pins": {"count": 3}, "package": {"ref": "$sil"}}
        )
        assert [pin.labels for pin in definition.meta_pins] == [
            ("P1",),
            ("P2",),
            ("P3",),
        ]

    @pytest.mark.parametrize(
        "pins",
        [
            {"count": 2, "meta": ["A"]},
            {"count": 0},
            {"count": True},
            {"count": "auto"},
            {"count": "auto", "meta": ["A"]},
            {"meta": "auto"},
            {"meta": "A"},
            {"meta": [True]},
        ],
    )
    def test_invalid_component_pins(self, pins: dict) -> None:
        with pytest.raises(SerializationError):
            self._load({"name": "X", "pins": pins, "package": {"ref": "$sil"}})

    @pytest.mark.parametrize(
        "pins",
        [
            {"count": 0},
            {"count": "auto"},
            {"map": {0: 1}},
            {"map": {1: True}},
            {"map": {1: [0]}},
            {"map": {1: "2"}},
        ],
    )
    def test_invalid_package_pins(self, pins: dict) -> None:
        with pytest.raises(SerializationError):
            self._load(
                {
                    "name": "X",
                    "pins": {"meta": ["A", "B"]},
                    "package": {"ref": "$sil", "pins": pins},
                }
            )

    def test_package_template_map_is_inherited_and_option_overrides_it(self) -> None:
        from protoboard.services.library.builtin_package_defs import (
            load_builtin_package_defs,
        )

        generics = {
            **load_builtin_package_defs(),
            "mapped": {
                "name": "mapped",
                "extends": "prism_radial",
                "dims": {"lx": 7.2, "ly": 2.5, "lz": 6.5},
                "leads": {"body_offset": 5},
                "pins": {"map": {1: 2, 2: 1}},
            },
        }
        raw = {
            "name": "X",
            "pins": {"meta": ["A", "B"]},
            "package_options": [
                {"name": "Inherited", "ref": "#mapped"},
                {"name": "Override", "ref": "#mapped", "pins": {"map": "auto"}},
            ],
        }
        definition = self._load(raw, generics)
        assert definition.package_options[0].pin_map == {1: (2,), 2: (1,)}
        assert definition.package_options[1].pin_map == {1: (1,), 2: (2,)}

    def test_cached_generator_package_metadata_is_not_shared(self) -> None:
        from protoboard.domain.components.package import resolve_variant

        families: dict = {}
        packages = []
        for name, mapping in [("A", {1: 2, 2: 1}), ("B", {1: 1, 2: 2})]:
            definition = _component_from_dict(
                {
                    "name": name,
                    "pins": {"count": 2},
                    "package": {"ref": "$generic", "pins": {"map": mapping}},
                },
                Path("pins.yaml"),
                families,
                families,
            )
            variant = resolve_variant(families, definition.default_package_ref())
            assert variant is not None
            packages.append(variant.package)
        assert packages[0] is not packages[1]
        assert packages[0].raw_values["pins"]["map"] == {1: 2, 2: 1}
        assert packages[1].raw_values["pins"]["map"] == {1: 1, 2: 2}

    def test_inherited_explicit_map_is_replaced_in_full(self) -> None:
        from protoboard.services.library.builtin_package_defs import (
            load_builtin_package_defs,
        )

        generics = {
            **load_builtin_package_defs(),
            "mapped": {
                "name": "mapped",
                "extends": "prism_radial",
                "dims": {"lx": 7.2, "ly": 2.5, "lz": 6.5},
                "leads": {"body_offset": 5},
                "pins": {"map": {1: 2, 2: 1}},
            },
            "child": {"name": "child", "extends": "mapped", "pins": {"map": {1: 2}}},
        }
        definition = self._load(
            {"name": "X", "pins": {"meta": ["A", "B"]}, "package": {"ref": "#child"}},
            generics,
        )
        assert definition.default_package_option().pin_map == {1: (2,)}

    def test_option_unresolved_count_reports_validation_error(self) -> None:
        with pytest.raises(SerializationError, match="pins.count"):
            self._load(
                {
                    "name": "X",
                    "pins": {"count": 2},
                    "package_options": [
                        {"name": "Body", "ref": "$sil", "pins": {"count": "auto"}}
                    ],
                }
            )
