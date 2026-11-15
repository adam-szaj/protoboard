# SPDX-License-Identifier: MIT
"""Builtin generators for the connector kinds: pin-header and JST.

Pin headers use a pin-cloud margin; JST housings have explicit dimensions
and an asymmetric offset perpendicular to their single pin row.
"""

from __future__ import annotations

import re
from collections.abc import Mapping
from dataclasses import replace
from typing import Any, cast

from protoboard.domain.components.footprints import DIL, SIL
from protoboard.domain.components.package.generators.base import (
    RASTER_MM,
    GeneratorContext,
    PackageGenerator,
    prism_from_footprint,
    register_generator,
)
from protoboard.domain.components.package.loader import PackageDefError
from protoboard.domain.components.package.schema import parse_schema
from protoboard.domain.components.package.shapes import Package, Prism
from protoboard.geometry import Size3D, Vector

# Connector row spacing in holes (0.1" pitch — pins on adjacent raster holes).
CONNECTOR_ROWS = 1.0


def _connector_body(pins: int, rows: int) -> Package:
    """A 1×N (single row) or 2×N (dual row) connector prism from *pins*."""
    if rows == 1:
        if pins < 2:
            raise PackageDefError(
                f"a connector kind cannot build a body for {pins} pins " f"(needs >= 2)"
            )
        pkg = prism_from_footprint(SIL(n=pins))
    elif rows == 2:
        if pins < 2 or pins % 2 != 0:
            raise PackageDefError(
                f"a 2xN connector cannot build a body for {pins} pins "
                f"(needs an even count >= 2)"
            )
        pkg = prism_from_footprint(DIL(n=pins, rows_spacing=CONNECTOR_ROWS))
    else:
        raise PackageDefError(f"connector 'rows' must be 1 or 2, got {rows}")
    if pkg is None:
        raise PackageDefError(f"a connector kind cannot build a body for {pins} pins")
    return pkg


@register_generator(kind="pin_header")
class PinHeaderGenerator(PackageGenerator):
    """Gold-pin header, 1×N or 2×N (the ``rows`` parameter)."""

    code_params = parse_schema({"rows": {"type": "int", "default": 1}})
    color = "#222222"  # near-black plastic strip

    def generate(self, ctx: GeneratorContext) -> GeneratorContext:
        rows = int(ctx.values.get("rows", 1))
        return ctx.with_package(_connector_body(ctx.pin_count, rows))

    def variant_suffix(
        self,
        pin_count: int,
        values: Mapping[str, Any],
    ) -> str:
        # The historical catalogue names: PinHeader_1x05, PinHeader_2x08 —
        # ``{rows}x{pins-per-row:02d}``.
        rows = int(values.get("rows", 1) or 1)
        per_row = pin_count // rows if rows > 0 else pin_count
        return f"{rows}x{per_row:02d}"

    def parse_variant_suffix(
        self,
        suffix: str,
    ) -> tuple[int, dict[str, Any]] | None:
        m = re.fullmatch(r"([12])x(\d+)", suffix)
        if m is None:
            return None
        rows, per_row = int(m.group(1)), int(m.group(2))
        if per_row < 1:
            return None
        return rows * per_row, {"rows": rows}


@register_generator(kind="jst")
class JstGenerator(PackageGenerator):
    """JST connector — always a single row, light housing."""

    color = "#dddddd"

    def generate(self, ctx: GeneratorContext) -> GeneratorContext:
        pkg = replace(
            cast(Prism, _connector_body(ctx.pin_count, rows=1)),
            size_mm=Size3D(RASTER_MM * (ctx.pin_count + 1), 5.8, 7.2),
            margin_mm=None,
            body_offset_mm=Vector(0.7, 0.0),
        )
        return ctx.with_package(pkg)
