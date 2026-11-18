# SPDX-License-Identifier: MIT
"""Terminal floating input adapter for a prepared package replacement."""

from __future__ import annotations

from collections.abc import Callable
from typing import TYPE_CHECKING

from protoboard.controller.ports import LEFT_BUTTON
from protoboard.gui.tools.gui_tools import ArmedTransformTool

if TYPE_CHECKING:
    import uuid

    from protoboard.controller.editing.contexts import EditingContext
    from protoboard.controller.editing.package_change import PackageChangeTransform
    from protoboard.controller.ports import PointerInput
    from protoboard.geometry import Point


class PackageChangeTool(ArmedTransformTool):
    def __init__(
        self,
        operation: PackageChangeTransform,
        *,
        active_group_id: uuid.UUID,
        return_to: Callable[[], None],
        on_finish: Callable[[], None],
    ) -> None:
        super().__init__(
            operation.comp_ids,
            None,
            active_group_id=active_group_id,
            mode="move",
            pivot=None,
            return_to=return_to,
        )
        self._operation = operation
        self._on_finish = on_finish

    def _begin_transform(self, session: EditingContext) -> PackageChangeTransform:
        self._operation.set_feedback(self._on_preview, self._status)
        return self._operation

    def deactivate(self) -> None:
        if self._preview is not None:
            self._preview.clear_redrag()
        super().deactivate()
        self._on_finish()

    def _rearm_or_park(self) -> None:
        self._after_verb()  # A package transaction ends once accepted/cancelled.

    def on_press(self, inp: PointerInput) -> bool:
        armed = self._armed
        controller = self._controller
        if armed is None or controller is None or inp.button != LEFT_BUTTON:
            return False
        context = armed.preview_context()
        cid = next(iter(armed.comp_ids))
        current = context.layout.placements[cid].position
        target: Point = controller.snap(
            inp.scene_pos, active_group_id=self._active_group_id
        )
        if self._operation.placement_pending:
            if self._operation.placement_pin is None:
                self._operation.place_anchor(target)
            else:
                self._operation.place_pin(target, confirm=True)
            self._status(self._operation.status_hint())
            self._draw_placement_pads()
            return True
        controller.move_armed(target.x - current.x, target.y - current.y)
        return True

    def on_move(self, inp: PointerInput) -> None:
        if not self._operation.placement_pending or self._controller is None:
            return
        target = self._controller.snap(
            inp.scene_pos, active_group_id=self._active_group_id
        )
        if self._operation.placement_pin is None:
            self._operation.place_anchor(target, confirm=False)
            return
        ok = self._operation.place_pin(target, confirm=False)
        if self._preview is not None:
            self._preview.show_redrag_live(target, ok)

    def _draw_placement_pads(self) -> None:
        preview, view = self._preview, self._view
        if preview is None or view is None:
            return
        preview.clear_redrag()
        if self._operation.placement_pin is not None:
            for point in view.board_pad_positions():
                if self._operation.can_place_pin(point):
                    preview.show_redrag_pad(point)

    def on_scene_cleared(self) -> None:
        super().on_scene_cleared()
        self._draw_placement_pads()
