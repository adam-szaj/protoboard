# SPDX-License-Identifier: MIT
"""Two-pin radial bodies whose pitch and dimensions come from an option name."""

from __future__ import annotations

import math
import re

from protoboard.domain.components.package.generators.base import (
    RASTER_MM,
    GeneratorContext,
    PackageGenerator,
    register_generator,
)
from protoboard.domain.components.package.loader import PackageDefError
from protoboard.domain.components.package.schema import AUTO

_NUMBER = r"(?:\d+(?:\.\d*)?|\.\d+)"


class RadialSizeGenerator(PackageGenerator):
    """Fill radial body dimensions and pitch from a named size option."""

    kind_name: str
    format: tuple[str, ...]

    def generate(self, ctx: GeneratorContext) -> GeneratorContext:
        if ctx.pin_count != 2:
            raise PackageDefError(f"{self.kind_name} needs exactly two pins")
        name = str(ctx.option.get("name", ""))
        match = next(
            (
                match
                for pattern in self.format
                if (match := re.fullmatch(pattern, name))
            ),
            None,
        )
        if match is None:
            raise PackageDefError(
                f"{self.kind_name} option name {name!r} does not match "
                "any supported format"
            )
        sizes = {key: float(value) for key, value in match.groupdict().items()}
        if any(value <= 0 for value in sizes.values()):
            raise PackageDefError(
                f"{self.kind_name} option {name!r} needs positive sizes"
            )
        raster = sizes.pop("raster")
        holes = raster / RASTER_MM
        if not math.isclose(holes, round(holes), abs_tol=1e-9):
            raise PackageDefError(
                f"{self.kind_name} option {name!r} raster must be a multiple "
                f"of {RASTER_MM:g} mm"
            )
        values = dict(ctx.values)
        dims = dict(values["dims"])
        for key, value in sizes.items():
            if dims.get(key) == AUTO:
                dims[key] = value
        leads = dict(values["leads"])
        if leads.get("body_offset") == AUTO:
            leads["body_offset"] = [raster, 0.0]
        values["dims"] = dims
        values["leads"] = leads
        return ctx.with_values(values)


@register_generator(kind="prism-kind-from-name")
class GenericPrismGenerator(RadialSizeGenerator):
    kind_name = "prism-kind-from-name"
    format = (
        rf"(?P<raster>{_NUMBER})mm[@/](?P<lx>{_NUMBER})x"
        rf"(?P<ly>{_NUMBER})x(?P<lz>{_NUMBER})",
    )


@register_generator(kind="cylinder-kind-from-name")
class GenericCylinderGenerator(RadialSizeGenerator):
    kind_name = "cylinder-kind-from-name"
    format = (
        rf"(?P<raster>{_NUMBER})mm[@/](?P<diameter>{_NUMBER})x"
        rf"(?P<length>{_NUMBER})",
    )
