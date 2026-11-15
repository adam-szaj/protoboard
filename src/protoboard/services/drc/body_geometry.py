# SPDX-License-Identifier: MIT
"""Broad raster candidates and narrow vector contacts for placed bodies."""

from dataclasses import dataclass
from math import floor

from PySide6.QtCore import QPointF
from PySide6.QtGui import QPainterPath

from protoboard.domain.components.definition import ComponentDefinition
from protoboard.domain.components.instance import ComponentInstance
from protoboard.domain.components.package.mask import PadCell
from protoboard.domain.layout.placement import (
    ComponentPlacement,
    iter_footprint_pin_positions,
)
from protoboard.geometry import Point
from protoboard.services.rendering.body_shapes import body_shape_for


@dataclass
class PlacedBodyGeometry:
    outline: QPainterPath
    pins: dict[Point, int]
    side: str
    blocks: bool
    mask: dict[Point, PadCell]

    def body_contacts(self, other: "PlacedBodyGeometry") -> set[Point]:
        """Exact same-side body/body and blocking-body/pin contacts."""
        if self.side != other.side:
            return set()
        contacts: set[Point] = set()
        intersection = self.outline.intersected(other.outline)
        bounds = intersection.boundingRect()
        if not bounds.isEmpty():
            centre = bounds.center()
            contacts.add(Point(centre.x(), centre.y()))
        for body, neighbor in ((self, other), (other, self)):
            if body.blocks:
                contacts.update(
                    pin
                    for pin in neighbor.pins
                    if body.outline.contains(QPointF(pin.x, pin.y))
                )
        return contacts


def placed_body_geometry(
    definition: ComponentDefinition,
    instance: ComponentInstance,
    placement: ComponentPlacement,
) -> PlacedBodyGeometry:
    blocks = (
        definition.body_blocks_routing
        or instance.resolved_package().body_blocks_routing
    )
    positions = list(
        iter_footprint_pin_positions(instance.resolved_footprint(), placement)
    )
    pins = {position: number for number, position in positions}
    renderer = body_shape_for(definition, placement, instance)
    outline = renderer.collision_path([position for _, position in positions])
    body_bit = PadCell.BODY_TOP if placement.side == "top" else PadCell.BODY_BOTTOM
    pin_bit = PadCell.PIN_TOP if placement.side == "top" else PadCell.PIN_BOTTOM
    mask: dict[Point, PadCell] = {}
    bounds = outline.boundingRect()
    if not bounds.isEmpty():
        # Conservative cells of the actual world outline: includes diagonal
        # SMDs, moved leads, upright parts and renderer-plugin extensions.
        for x in range(floor(bounds.left()), floor(bounds.right()) + 1):
            for y in range(floor(bounds.top()), floor(bounds.bottom()) + 1):
                mask[Point(x, y)] = body_bit | (pin_bit if blocks else PadCell(0))
    for pin in pins:
        cell = Point(floor(pin.x), floor(pin.y))
        mask[cell] = mask.get(cell, PadCell(0)) | PadCell.PIN | pin_bit
    return PlacedBodyGeometry(outline, pins, placement.side, blocks, mask)
