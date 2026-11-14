# SPDX-License-Identifier: MIT
"""Plan one interactive click, keeping electrical checks independent of the UI."""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from math import isclose
from typing import TYPE_CHECKING, Literal, cast

from protoboard.domain.board.pad_state import SHORT_CIRCUIT
from protoboard.domain.connectivity.wire_net_map import wire_net_ids_at
from protoboard.domain.layout.knot import WirePinKnot
from protoboard.domain.layout.wire import Fragment, Wire
from protoboard.geometry import Point, point_on_segment_interior, segments_cross_strict
from protoboard.types import Side

if TYPE_CHECKING:
    from protoboard.controller.editing.contexts import EditingContext
    from protoboard.domain.routing.cost_model import RoutingCostModel


@dataclass
class RouteLeg:
    """One accepted click, including all automatically generated vertices."""

    path: list[tuple[Point, str]]
    insulated: bool


def pin_positions(session: EditingContext) -> set[Point]:
    return {
        point
        for cid in session.layout.placements
        for _, point in session.iter_pin_positions(cid)
    } | {
        k.position for k in session.layout.knots.values() if isinstance(k, WirePinKnot)
    }


class InteractiveRoutePlanner:
    """Check direct steps and ask the configured pathfinder for longer legs."""

    def __init__(self, session: EditingContext, net_id: uuid.UUID | None) -> None:
        self.session = session
        self.net_id = net_id
        self.pads = session.pad_index()
        self.wire_nets = session.cached_wire_net_map()
        self.pins = pin_positions(session)
        self.vias = session.cached_plated_through_pads() | self.pins
        self.endpoints: set[Point] = set()
        # Unassigned wires have no net UUID, but their metal still occupies
        # copper. PadIndex's net comparison alone cannot reject these contacts.
        self.unassigned_contacts: set[tuple[Point, str]] = set()
        for wire in session.layout.wires:
            if self.wire_nets.get(wire.id) is not None:
                continue
            for fragment in wire.fragments:
                for a, b in zip(fragment.path, fragment.path[1:]):
                    for pad in self.pads.pads_near_segment(a.x, a.y, b.x, b.y):
                        if wire.insulated and pad.position not in (
                            wire.path[0],
                            wire.path[-1],
                        ):
                            continue
                        sides = (
                            ("top", "bottom")
                            if pad.layers.plated_through
                            else (fragment.side,)
                        )
                        self.unassigned_contacts.update(
                            (pad.position, side) for side in sides
                        )

    def _pad_safe(self, point: Point, side: str, insulated: bool) -> bool:
        if (
            not insulated
            and point not in self.endpoints
            and (point, side) in self.unassigned_contacts
        ):
            return False
        net = self.net_id
        pad = self.pads.pad_at(point)
        if pad is not None:
            electrical_net = pad.electrical_net_on(side)
            if electrical_net is SHORT_CIRCUIT:
                return False
            if point in self.endpoints:
                # Intentional endpoints may extend/merge nets on confirmation.
                net = cast("uuid.UUID | None", electrical_net)
                contacts = wire_net_ids_at(
                    point, side, self.session.layout.wires, self.wire_nets
                )
                if len(contacts) > 1:
                    return False
                net = next(iter(contacts), net)
            elif point in self.pins and (
                self.net_id is None or electrical_net != self.net_id
            ):
                return False
        wire_type: Literal["insulated", "bare"] = "insulated" if insulated else "bare"
        return self.pads.can_route_through(point, side, net, wire_type)

    def _can_switch(self, point: Point) -> bool:
        return point in self.vias and all(
            self._pad_safe(point, side, False) for side in ("top", "bottom")
        )

    def _safe(self, a: Point, b: Point, side: str, insulated: bool) -> bool:
        valid = self.session.board.pad_positions_for_side(side)
        if a not in valid or b not in valid:
            return False
        for pad in self.pads.pads_near_segment(a.x, a.y, b.x, b.y):
            if not self._pad_safe(pad.position, side, insulated):
                return False
        if insulated:
            return True
        for wire in self.session.layout.wires:
            if wire.insulated:
                continue
            if self.net_id is not None and self.wire_nets.get(wire.id) == self.net_id:
                continue
            for c, d in (
                (c, d)
                for fragment in wire.fragments
                if fragment.side == side
                for c, d in zip(fragment.path, fragment.path[1:])
            ):
                if (
                    segments_cross_strict(a, b, c, d)
                    or (a not in self.endpoints and point_on_segment_interior(a, c, d))
                    or (b not in self.endpoints and point_on_segment_interior(b, c, d))
                    or point_on_segment_interior(c, a, b)
                    or point_on_segment_interior(d, a, b)
                    or (a not in self.endpoints and a in (c, d))
                    or (b not in self.endpoints and b in (c, d))
                ):
                    return False
        return True

    def _assign_sides(
        self, points: list[Point], current: str, preferred: str, insulated: bool
    ) -> list[tuple[Point, str]] | None:
        """Prefer the requested side at each edge if the remaining path is viable.

        Backwards reachability avoids a greedy return trapping the next step
        on a pad where switching layers is impossible.
        """
        sides = (preferred, "bottom" if preferred == "top" else "top")
        options: list[dict[str, str]] = [{} for _ in points[:-1]]
        viable = set(sides)
        for i in range(len(points) - 2, -1, -1):
            a, b = points[i : i + 2]
            safe = {side for side in sides if self._safe(a, b, side, insulated)}
            for incoming in sides:
                for side in sides:
                    if side in safe and side in viable:
                        if incoming == side or self._can_switch(a):
                            options[i][incoming] = side
                            break
            viable = set(options[i])
        if current not in viable:
            return None
        result = [(points[0], current)]
        for i, b in enumerate(points[1:]):
            side = options[i][current]
            if side != current:
                result.append((points[i], side))
            result.append((b, side))
            current = side
        if current != preferred and self._can_switch(points[-1]):
            result.append((points[-1], preferred))
        return result

    def plan(
        self,
        source: Point,
        target: Point,
        *,
        current: str,
        preferred: str,
        insulated: bool,
        cost_model: RoutingCostModel,
    ) -> RouteLeg | None:
        self.endpoints = {source, target}
        dx, dy = abs(target.x - source.x), abs(target.y - source.y)
        if all(isclose(d, 0, abs_tol=1e-9) or isclose(d, 1) for d in (dx, dy)):
            path = self._assign_sides([source, target], current, preferred, insulated)
            return None if path is None else RouteLeg(path, insulated)

        occupied: dict[tuple[Point, str], uuid.UUID] = {}
        sentinel = uuid.UUID(int=1)
        for pad in self.pads.iter_pads():
            for side in ("top", "bottom"):
                if not self._pad_safe(pad.position, side, insulated):
                    occupied[(pad.position, side)] = sentinel
        bare: set[tuple[Point, Point, str, uuid.UUID | None]] = {
            (a, b, fragment.side, self.wire_nets.get(w.id))
            for w in self.session.layout.wires
            if not w.insulated
            for fragment in w.fragments
            for a, b in zip(fragment.path, fragment.path[1:])
        }
        results = self.session.edit_controller.find_paths(
            graph=self.session.connectivity_graph(),
            source=source,
            targets=[target],
            side=current,
            cost_model=cost_model,
            k=1,
            insulated=insulated,
            occupied_pads=occupied,
            bare_wire_segments=bare,
            plated_through_pads={p for p in self.vias if self._can_switch(p)},
            active_net_id=self.net_id,
        )
        for result in results:
            points: list[Point] = []
            for point, _ in result.path:
                if not points or points[-1] != point:
                    points.append(point)
            if len(points) < 2 or points[0] != source or points[-1] != target:
                continue
            path = self._assign_sides(points, current, preferred, insulated)
            if path is not None:
                return RouteLeg(path, insulated)
        return None


def route_wires(legs: list[RouteLeg], pins: set[Point]) -> list[Wire]:
    """Keep side changes as fragments; end the conductor at each pin-pad."""
    wires: list[Wire] = []
    fragments: list[Fragment] = []
    insulated = False

    def flush() -> None:
        if fragments:
            wires.append(
                Wire(
                    id=uuid.uuid4(),
                    fragments=list(fragments),
                    insulated=insulated,
                )
            )
            fragments.clear()

    for leg in legs:
        if fragments and leg.insulated != insulated:
            flush()
        insulated = leg.insulated
        for (a, side), (b, next_side) in zip(leg.path, leg.path[1:]):
            if a == b:
                continue
            assert side == next_side
            if fragments and fragments[-1].side == side:
                fragments[-1].path.append(b)
            else:
                fragments.append(Fragment([a, b], cast("Side", side)))
            if b in pins:
                flush()
    flush()
    return wires
