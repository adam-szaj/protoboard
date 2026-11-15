# SPDX-License-Identifier: MIT
"""Knots — endpoint hubs where Wires terminate.

A Knot is the *named* end of a Wire.  Two flavours:

* ``PinKnot`` — anchored to a component pin (``PinRef``).  Its world
  position is resolved lazily from the layout's placement of the
  component.
* ``JointKnot`` — a free t-joint where multiple wires of the same net
  meet.  Its world position is explicit and **must** equal a board pad
  position (off-pad joints are forbidden — validated in DRC).

Knots hold back-references (``wire_ids``) to all wires terminating at
them.  Mutating ``wire_ids`` is the responsibility of ``Layout`` helpers
(``add_wire``, ``remove_wire``); consumers must not poke at the back-refs
directly.

The ``Knot`` protocol allows code that doesn't care about the flavour to
type-check uniformly.  ``KnotRef`` (in ``wire.py``) is the stable id-only
reference held inside ``Wire``.
"""

from __future__ import annotations

import uuid
from collections.abc import Callable
from dataclasses import dataclass, field, replace
from typing import Protocol, runtime_checkable

from protoboard.domain.schematic.net import PinRef
from protoboard.geometry import Point


@runtime_checkable
class Knot(Protocol):
    """Common interface for endpoint hubs.

    ``id`` / ``wire_ids`` are declared as read-only properties (not plain
    attributes) so the ``frozen=True`` dataclass implementers satisfy the
    Protocol — a settable-attribute member would reject a frozen field.
    """

    @property
    def id(self) -> uuid.UUID: ...

    @property
    def wire_ids(self) -> frozenset[uuid.UUID]: ...

    def with_wire_ids(self, wire_ids: frozenset[uuid.UUID]) -> Knot:
        """Return a copy of this knot with its ``wire_ids`` replaced.

        Each kind preserves its own identity fields (``pin`` / ``position`` /
        ``net_id``); only the wire back-references change. Lets ``Layout`` and
        wire-edit helpers add/remove a wire without branching on knot kind.
        """
        ...

    def world_position(self, resolve_pin: Callable[[PinRef], Point]) -> Point:
        """Resolve this knot's world position.

        ``JointKnot`` / ``WirePinKnot`` own their ``position`` directly and
        ignore ``resolve_pin``; ``PinKnot`` has no stored position and resolves
        through the supplied callback (``resolve_pin(self.pin)``) so it stays
        correct across component moves. Named ``world_position`` (not
        ``position``) to avoid colliding with the stored ``position`` field on
        the joint kinds. Callers pass a resolver (not a whole ``Layout``) to
        keep this Qt-free and decoupled from the aggregate.
        """
        ...

    def moved_to(self, position: Point) -> Knot:
        """Return a copy of this knot relocated to ``position``.

        ``JointKnot`` / ``WirePinKnot`` own their position, so they return a
        copy at the new coordinate; ``PinKnot`` returns ``self`` unchanged —
        its position is derived from the component placement, not stored, so a
        group rotation that moves the placement already moves the pin. Lets
        rotation/translation reposition free knots without branching on kind.
        """
        ...


@dataclass(frozen=True, eq=False)
class PinKnot:
    """Knot anchored to a component pin.

    ``position`` is *not* stored — it is resolved through the layout via
    ``Layout.pin_world_position(self.pin)`` to keep the knot stable across
    component moves/rotations.  Storing only ``pin`` (a ``PinRef``) means
    the knot survives layout edits to the underlying placement.
    """

    id: uuid.UUID
    pin: PinRef
    wire_ids: frozenset[uuid.UUID] = field(default_factory=frozenset)

    def __hash__(self) -> int:
        return hash(self.id)

    def __eq__(self, other: object) -> bool:
        if not isinstance(other, PinKnot):
            return NotImplemented
        return self.id == other.id

    def with_wire_ids(self, wire_ids: frozenset[uuid.UUID]) -> PinKnot:
        return replace(self, wire_ids=wire_ids)

    def world_position(self, resolve_pin: Callable[[PinRef], Point]) -> Point:
        return resolve_pin(self.pin)

    def moved_to(self, position: Point) -> PinKnot:
        # Position is derived from the component placement, not stored —
        # relocating happens via the placement, so this is a no-op.
        return self


@dataclass(frozen=True, eq=False)
class JointKnot:
    """T-joint where multiple wires of one net meet.

    The UI exposes this hub as a wire-pin with ``type=joint``. ``auto``
    controls reduction only: false preserves a two-wire solder point; it
    never changes physical pin, routing, or electrical semantics.

    ``position`` is the world coordinate of the joint.  It *must* coincide
    with a board pad (enforced by DRC's ``_check_off_pad_joint``).  Joints
    with one or zero incident wires are orphan and removed by
    ``Layout.remove_wire``.
    """

    id: uuid.UUID
    position: Point
    wire_ids: frozenset[uuid.UUID] = field(default_factory=frozenset)

    auto: bool = True

    @property
    def type(self) -> str:
        return "joint"

    def __hash__(self) -> int:
        return hash(self.id)

    def __eq__(self, other: object) -> bool:
        if not isinstance(other, JointKnot):
            return NotImplemented
        return self.id == other.id

    def with_wire_ids(self, wire_ids: frozenset[uuid.UUID]) -> JointKnot:
        return replace(self, wire_ids=wire_ids)

    def world_position(self, resolve_pin: Callable[[PinRef], Point]) -> Point:
        return self.position

    def moved_to(self, position: Point) -> JointKnot:
        return replace(self, position=position)


@dataclass(frozen=True, eq=False)
class WirePinKnot:
    """Deliberate terminal at a wire endpoint — the wire's own "goldpin".

    Unlike :class:`JointKnot`, a wire-pin is the *intentional* end of a
    single wire: the user converted a half-orphan endpoint into a
    persistent solder point on the pad.  Unlike :class:`PinKnot` there
    is no component anchor; the wire-pin owns its position directly.

    Invariants (enforced by command layer + DRC):

    * ``wire_ids`` contains the incident wires. A terminal can accept
      additional wires without losing its deliberate pin role.
      Removing the last wire deletes the knot via the same orphan cleanup
      path :meth:`Layout.remove_wire` already uses.
    * ``position`` lies on a board pad whose ``plated_through`` flag is
      set — the wire-pin is a through-hole terminal (rule 5).
    * ``net_id`` snapshots the owning wire's net at conversion time and
      tracks it: when ``SetWireNetCommand`` (or any net-changing edit)
      mutates the wire's net, the wire-pin's net follows.

    See ``docs/archive/wire-pin-implementation.md`` and rule 9 in
    ``docs/pad-pin-wire-junction-semantics.md``.
    """

    id: uuid.UUID
    position: Point
    net_id: uuid.UUID | None
    wire_ids: frozenset[uuid.UUID] = field(default_factory=frozenset)

    auto: bool = False

    @property
    def type(self) -> str:
        return "terminal"

    def __hash__(self) -> int:
        return hash(self.id)

    def __eq__(self, other: object) -> bool:
        if not isinstance(other, WirePinKnot):
            return NotImplemented
        return self.id == other.id

    def with_wire_ids(self, wire_ids: frozenset[uuid.UUID]) -> WirePinKnot:
        return replace(self, wire_ids=wire_ids)

    def world_position(self, resolve_pin: Callable[[PinRef], Point]) -> Point:
        return self.position

    def moved_to(self, position: Point) -> WirePinKnot:
        return replace(self, position=position)
