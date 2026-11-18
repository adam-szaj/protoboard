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
    dimensions: tuple[str, ...]

    def generate(self, ctx: GeneratorContext) -> GeneratorContext:
        if ctx.pin_count != 2:
            raise PackageDefError(f"{self.kind_name} needs exactly two pins")
        name = str(ctx.option.get("name", ""))
        dimension_pattern = "x".join(
            rf"(?P<{key}>{_NUMBER})" for key in self.dimensions
        )
        match = re.fullmatch(rf"(?P<raster>{_NUMBER})mm[@/]{dimension_pattern}", name)
        if match is None:
            raise PackageDefError(
                f"{self.kind_name} option name {name!r} must be "
                f"'<raster>mm@{'x'.join(self.dimensions)}' (or / instead of @)"
            )
        sizes = {key: float(value) for key, value in match.groupdict().items()}
        if any(value <= 0 for value in sizes.values()):
            raise PackageDefError(
                f"{self.kind_name} option {name!r} needs positive sizes"
            )
        holes = sizes["raster"] / RASTER_MM
        if not math.isclose(holes, round(holes), abs_tol=1e-9):
            raise PackageDefError(
                f"{self.kind_name} option {name!r} raster must be a multiple "
                f"of {RASTER_MM:g} mm"
            )
        values = dict(ctx.values)
        dims = dict(values["dims"])
        for key in self.dimensions:
            if dims.get(key) == AUTO:
                dims[key] = sizes[key]
        leads = dict(values["leads"])
        if leads.get("body_offset") == AUTO:
            leads["body_offset"] = [sizes["raster"], 0.0]
        values["dims"] = dims
        values["leads"] = leads
        return ctx.with_values(values)


@register_generator(kind="generic-prism")
class GenericPrismGenerator(RadialSizeGenerator):
    kind_name = "generic-prism"
    dimensions = ("lx", "ly", "lz")


@register_generator(kind="generic-cylinder")
class GenericCylinderGenerator(RadialSizeGenerator):
    kind_name = "generic-cylinder"
    dimensions = ("diameter", "length")
