# SPDX-License-Identifier: MIT
"""A package replacement floats with its instance and attached wire geometry."""

from __future__ import annotations

import uuid
from collections.abc import Callable
from typing import TYPE_CHECKING, cast

import structlog

from protoboard.controller.editing.armed_transform import ArmedTransform
from protoboard.controller.editing.drag_commit import classify_drag_commit
from protoboard.controller.editing.preview_state import PreviewState
from protoboard.domain.commands.base import MacroCommand
from protoboard.domain.commands.component_cmds import (
    DropWiresCommand,
    SetComponentPackageVariantCommand,
)
from protoboard.domain.components.package.reach import effective_bend_specs
from protoboard.domain.layout.drag_analysis import (
    DragAnalysis,
    DragSeverity,
)
from protoboard.domain.layout.package_change import (
    fit_package_placement,
    prepare_package_change,
    reconcile_package_wires,
)
from protoboard.domain.layout.placement import pin_world_position, placement_transform
from protoboard.geometry import Transform2D

if TYPE_CHECKING:
    from protoboard.controller.editing.contexts import PreviewProjectContext
    from protoboard.domain.commands.base import Command, ComponentState
    from protoboard.domain.components.instance import ComponentInstance
    from protoboard.domain.layout.layout import Layout
    from protoboard.geometry import Point

_log = structlog.get_logger(__name__)


class PackageChangeTransform(ArmedTransform):
    """Fit existing connections, or replace using a fresh unwired placement."""

    def __init__(
        self,
        ctx: PreviewProjectContext,
        component_id: uuid.UUID,
        new_variant: str | None,
        *,
        snap: Callable[[Point], Point | None],
        execute: Callable[[Command[ComponentState]], bool],
    ) -> None:
        preview, instances, wires = prepare_package_change(
            ctx.layout,
            ctx.instances,
            component_id,
            new_variant,
            schematic=ctx.schematic,
            defer_wires=True,
        )
        self._component_id = component_id
        self._new_variant = new_variant
        self._candidate_instances = instances
        self._package_wire_ids = wires
        self._geometry_error: str | None = None
        candidate = instances[component_id]
        assert candidate.definition is not None
        self._bend_specs = effective_bend_specs(candidate.definition, candidate)
        pins = sorted(
            pin for pin, spec in self._bend_specs.items() if pin != 1 and spec.is_free()
        )
        needs_placement = (
            new_variant != ctx.instances[component_id].package_variant
            and bool(pins)
            and fit_package_placement(
                ctx.layout, ctx.instances, component_id, candidate
            )
            is None
        )
        self._placement_pins = pins if needs_placement else []
        self._needs_anchor = needs_placement
        self._discard_wire_ids = wires if needs_placement else frozenset()
        if self._discard_wire_ids:
            self._package_wire_ids = frozenset()
        super().__init__(
            ctx,
            comp_ids=frozenset({component_id}),
            group_id=None,
            snap=snap,
            execute=execute,
            matches=lambda _input, _action: False,
            mode="move",
        )
        self._preview_layout = preview
        if self._discard_wire_ids:
            DropWiresCommand(self._discard_wire_ids).apply(
                cast("ComponentState", self.preview_context())
            )
        self._reconcile_wires()

    def preview_instances(self) -> dict[uuid.UUID, ComponentInstance]:
        return self._candidate_instances

    def preview_context(self) -> PreviewState:
        return PreviewState(
            self._ctx, self._preview_layout, instances=self._candidate_instances
        )

    def set_feedback(
        self,
        preview: Callable[[DragAnalysis | None], None],
        status: Callable[[str], None],
    ) -> None:
        self._preview = preview
        self._status = status

    def status_hint(self) -> str:
        if self._needs_anchor:
            return "Package change · choose anchor pad · cancel to discard"
        if self.placement_pin is not None:
            return f"Package change · choose pad for pin {self.placement_pin}"
        return "Package change · " + super().status_hint()

    @property
    def placement_pending(self) -> bool:
        return self._needs_anchor or bool(self._placement_pins)

    @property
    def placement_pin(self) -> int | None:
        if self._needs_anchor or not self._placement_pins:
            return None
        return self._placement_pins[0]

    def place_anchor(self, target: Point, *, confirm: bool = True) -> None:
        """Move or fix the anchor before placing leads, as in PlaceTool."""
        if not self._needs_anchor:
            return
        current = pin_world_position(
            self._candidate_instances[self._component_id].resolved_footprint(),
            self._preview_layout.placements[self._component_id],
            1,
        )
        if confirm:
            self._needs_anchor = False
        self._move(target.x - current.x, target.y - current.y)

    def can_place_pin(self, target: Point) -> bool:
        pin = self.placement_pin
        if pin is None:
            return False
        placement = self._preview_layout.placements[self._component_id]
        footprint = self._candidate_instances[self._component_id].resolved_footprint()
        # Like PlaceTool, placement reach is measured from the anchor, not
        # from the default lead endpoint (which need not be on a board pad).
        return self._bend_specs[pin].is_reachable_from_pin_default(
            pin_world_position(footprint, placement, 1), target
        )

    def place_pin(self, target: Point, *, confirm: bool) -> bool:
        """Preview or finish a lead placement without touching committed state."""
        pin = self.placement_pin
        if pin is None or not self.can_place_pin(target):
            return False
        cid = self._component_id
        footprint = self._candidate_instances[cid].resolved_footprint()
        placement = self._preview_layout.placements[cid]
        offset = (
            placement_transform(footprint, placement).inverse().apply(target)
            - footprint.pin_positions()[pin - 1]
        )
        local = self._preview_layout.placements.local_get(cid)
        assert local is not None
        local.pin_offsets = {**local.pin_offsets, pin: offset}
        self._preview_layout.placements[cid] = local
        if confirm:
            self._placement_pins.pop(0)
        self._emit_preview()
        return True

    def _affected_wire_ids(self, layout: Layout | None = None) -> frozenset[uuid.UUID]:
        return self._package_wire_ids

    def _transform_wires(self, op: Transform2D) -> None:
        # Only attached endpoints move. Rebuild them from the original route
        # in _emit_preview, rather than rigidly moving the far endpoints.
        pass

    def _reconcile_wires(self) -> None:
        if self._discard_wire_ids:
            return
        try:
            reconcile_package_wires(
                self._live_layout,
                self._preview_layout,
                self._ctx.instances,
                self._candidate_instances,
                self._component_id,
            )
            self._geometry_error = None
        except ValueError as exc:
            self._geometry_error = str(exc)

    def _emit_preview(self) -> None:
        self._reconcile_wires()
        super()._emit_preview()

    def _is_transformed(self) -> bool:
        return (
            self._new_variant != self._ctx.instances[self._component_id].package_variant
            or super()._is_transformed()
        )

    def _classify(self) -> DragAnalysis:
        if self.placement_pending:
            return self._blocked()
        if not self._is_transformed():
            return DragAnalysis(DragSeverity.CLEAR)
        if self._geometry_error is not None:
            return self._blocked()
        try:
            context = self.preview_context()
            decision = classify_drag_commit(
                context,
                {self._component_id},
                self._package_wire_ids,
                # This operation reconnects endpoints; it does not disconnect
                # group-owned wires as an ordinary rigid drag would.
                drag_set_members=None,
            )
            conflicts = self._ctx.package_change_conflicts(
                self._preview_layout,
                self._candidate_instances,
                self._component_id,
                self._package_wire_ids,
            )
            if conflicts:
                return self._blocked(tuple(conflicts))
            if not decision.is_clear:
                # A soft drag conflict normally drops/reroutes wires. Package
                # replacement preserves them and waits for a valid pose.
                return DragAnalysis(
                    DragSeverity.HARD,
                    reasons=decision.reasons,
                    blocking_pad_positions=(
                        decision.blocking_pad_positions + decision.overlay_pad_positions
                    ),
                )
            return decision
        except Exception as exc:  # noqa: BLE001 — never accept an unchecked pose
            _log.warning("package_change.validation_failed", error=str(exc))
            return self._blocked()

    @staticmethod
    def _blocked(points: tuple[Point, ...] = ()) -> DragAnalysis:
        return DragAnalysis(
            DragSeverity.HARD,
            blocking_pad_positions=points,
        )

    def _build_commit_command(
        self, decision: DragAnalysis | None
    ) -> Command[ComponentState] | None:
        geometry = super()._build_commit_command(decision)
        if geometry is None:
            return None
        commands: list[Command[ComponentState]] = []
        if self._discard_wire_ids:
            commands.append(DropWiresCommand(self._discard_wire_ids))
        commands.extend(
            [
                SetComponentPackageVariantCommand(
                    self._component_id, self._new_variant
                ),
                geometry,
            ]
        )
        return MacroCommand(
            commands,
            description="Change component package",
        )

    def _resolve_soft_drops(self, decision: DragAnalysis | None) -> set[uuid.UUID]:
        return set()
