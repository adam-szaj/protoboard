# SPDX-License-Identifier: MIT
"""Edit the role and lifetime of a wire endpoint hub without changing its ID."""

from __future__ import annotations

import uuid
from dataclasses import dataclass, field, replace

from protoboard.domain.commands.base import (
    Command,
    CommandRejectedError,
    ComponentState,
)
from protoboard.domain.commands.component_cmds import (
    _pad_index_from_state,
    _wire_intended_net,
)
from protoboard.domain.layout.knot import JointKnot, WirePinKnot
from protoboard.domain.layout.wire_utils import (
    CollapseRecord,
    collapse_endpoint_joints,
    plated_through_pads,
    restore_collapse,
)


@dataclass
class SetWirePinPropertiesCommand(Command[ComponentState]):
    knot_id: uuid.UUID
    type: str
    auto: bool
    _before: JointKnot | WirePinKnot | None = field(default=None, init=False)
    _collapses: list[CollapseRecord] = field(default_factory=list, init=False)

    description = "Edit wire-pin properties"

    def apply(self, state: ComponentState) -> None:
        knot = state.layout.knots.get(self.knot_id)
        if not isinstance(knot, (JointKnot, WirePinKnot)):
            raise CommandRejectedError("Select a wire joint or terminal")
        if self.type not in ("joint", "terminal"):
            raise CommandRejectedError("Unknown wire-pin type")
        wires = [state.layout.wires[wid] for wid in knot.wire_ids]
        net = _wire_intended_net(state, wires[0]) if wires else None
        if self.type == "terminal" and knot.type != "terminal":
            if knot.position not in plated_through_pads(state.board):
                raise CommandRejectedError("A terminal requires a plated-through pad")
            index = _pad_index_from_state(state)
            pad = index.pad_at(knot.position) if index is not None else None
            if pad is not None:
                for side in ("top", "bottom"):
                    if any(
                        item.id not in knot.wire_ids
                        for item in pad.physically_blocked_on(side)
                    ):
                        raise CommandRejectedError(
                            "Another object occupies the terminal pad"
                        )
        self._before = knot
        if self.type == knot.type:
            updated = replace(knot, auto=self.auto)
        elif self.type == "joint":
            updated = JointKnot(knot.id, knot.position, knot.wire_ids, auto=self.auto)
        else:
            updated = WirePinKnot(
                knot.id, knot.position, net, knot.wire_ids, auto=self.auto
            )
        state.layout.knots[knot.id] = updated
        self._collapses = []
        if self.type == "joint" and self.auto and wires:
            self._collapses = collapse_endpoint_joints(
                wires[0], layout=state.layout, board=state.board
            )

    def revert(self, state: ComponentState) -> None:
        for record in reversed(self._collapses):
            restore_collapse(state.layout, record)
        if self._before is not None:
            state.layout.knots[self.knot_id] = self._before
