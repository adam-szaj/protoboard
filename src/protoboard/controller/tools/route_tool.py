# SPDX-License-Identifier: MIT
"""Interactive routing session with per-click routing, backtracking and vias."""

from __future__ import annotations

import uuid
from typing import TYPE_CHECKING

import structlog

from protoboard.controller.editing.interactive_route import (
    InteractiveRoutePlanner,
    RouteLeg,
    pin_positions,
    route_wires,
)
from protoboard.controller.ports import LEFT_BUTTON, StatusEvent
from protoboard.controller.tools.base import ControllerTool
from protoboard.domain.components.resolution import resolve_instance_definition
from protoboard.domain.connectivity.incremental import ConnectivityGraph
from protoboard.domain.connectivity.wire_net_map import wire_net_ids_at
from protoboard.domain.layout.placement import pin_world_position
from protoboard.domain.routing.cost_model import RoutingCostModel
from protoboard.geometry import Point

if TYPE_CHECKING:
    from collections.abc import Callable

    from protoboard.controller.editing import EditingContext
    from protoboard.controller.editing.wire_nets import NetMergePrompt
    from protoboard.controller.ports import PointerInput
    from protoboard.controller.tools.base import _ViewProto
    from protoboard.controller.tools.route_preview import RoutePreview

_log = structlog.get_logger(__name__)

# Namespaced key actions RouteTool owns (Step 2b — seeded into the shipped
# `defaults:` resource; the tool itself declares no shortcut literals).
# Commit / cancel resolve through the generic globals instead of their own
# route-tool.action.* id: KeyMap `final` actions reserve ``Return``/``Esc`` —
# no other action id may (re)bind them (see GLOBAL_ACTIONS in gui/keymap.py).
# The old raw-key dispatch handled numpad Enter identically to Return and
# never handled Space; ``global.action.confirm`` additionally accepts Space
# (a harmless widening — Space previously did nothing while routing).
ACT_COMMIT = "global.action.confirm"
ACT_CANCEL = "global.action.cancel"
ACT_INSULATE = "route-tool.action.insulate"
ACT_SIDE_TOP = "route-tool.action.side_top"
ACT_SIDE_BOTTOM = "route-tool.action.side_bottom"
ACT_SIDE_TOGGLE = "route-tool.action.side_toggle"
ACT_BACK = "route-tool.action.back"
ACT_ALTBACK = "route-tool.action.altback"


class RouteTool(ControllerTool):
    """Route through clicked pads; confirm commits and cancel discards the session.

    Net-aware throughout: every commit goes through
    ``resolve_wire_nets`` and the only dialog the user ever sees is the
    NetMergeDialog when two *different* nets would be merged.  Net
    creation (BOTH_UNCONNECTED) and net extension (ONE_UNCONNECTED) are
    silent — they only mutate the schematic when the user confirms the
    wire commit (Enter).  Per-click confirmations were a usability
    mistake — at the time of the first click neither the second
    endpoint nor the wire's full net implication is known.
    """

    def __init__(
        self,
        insulated: bool = False,
        side: str = "bottom",
        preview: RoutePreview | None = None,
        merge_prompt: NetMergePrompt | None = None,
        set_insulated: Callable[[bool], None] | None = None,
        set_side: Callable[[str], None] | None = None,
        update_status: Callable[[bool, str], None] | None = None,
        cost_model: RoutingCostModel | None = None,
    ) -> None:
        super().__init__()
        self._insulated = insulated
        self._side = side
        self._points: list[Point] = []
        self._legs: list[RouteLeg] = []
        self._start_side = side
        self._cost_model = cost_model if cost_model is not None else RoutingCostModel()
        # Transient overlay (committed segments, live segment, hints, dim)
        # behind the semantic preview seam.  An injected preview (tests)
        # survives re-activation; the default Qt one binds the current view's
        # scene on activate().
        self._preview: RoutePreview | None = preview
        self._preview_injected = preview is not None
        # The net-merge decision (qt-ports D4) — injected callable; the
        # default Qt prompt (NetMergeDialog) binds the view's window on
        # activate().
        self._merge_prompt: NetMergePrompt | None = merge_prompt
        self._merge_prompt_injected = merge_prompt is not None
        self._set_insulated_callback = set_insulated
        self._set_side_callback = set_side
        self._update_status_callback = update_status
        # Track whether the transient highlight + dim overlay are
        # currently pushed so commit/cancel can pop exactly once.
        self._route_highlight_active: bool = False

    def bind_route_options(
        self,
        *,
        set_insulated: Callable[[bool], None] | None,
        set_side: Callable[[str], None] | None,
        update_status: Callable[[bool, str], None] | None,
    ) -> None:
        """Bind GUI-owned persistence for the route options toolbar."""
        self._set_insulated_callback = set_insulated
        self._set_side_callback = set_side
        self._update_status_callback = update_status

    def activate(self, session: EditingContext, view: object) -> None:
        super().activate(session, view)  # type: ignore[arg-type]
        # No transient highlight on bare activation — RouteTool only
        # dims when the user is actively pulling a wire (i.e. after the
        # first click).  Standby mode keeps the normal view so the user
        # can scan the layout for the starting pad.
        self._route_highlight_active = False

    @property
    def preview(self) -> RoutePreview:
        assert self._preview is not None  # set by activate() / injection
        return self._preview

    @property
    def _route_view(self) -> _ViewProto:
        """The bound view, narrowed away from None for the post-activate
        event handlers (same idiom as :attr:`preview`)."""
        assert self._view is not None  # set by activate()
        return self._view

    def deactivate(self) -> None:
        self._clear_route_highlight()
        self._cancel()

    def on_press(self, inp: PointerInput) -> bool:
        if inp.button != LEFT_BUTTON:
            return False
        pt = inp.scene_pos
        if self._route_view.is_locked_pin(pt):
            self._route_view.notify_status(
                StatusEvent(
                    "route.locked_pin",
                    {
                        "text": "Pad belongs to a group — export it first (right-click → Export pin)",  # noqa: E501
                        "timeout_ms": 3000,
                    },
                )
            )
            return True  # consume event, block routing
        snapped = self._route_view.snap(pt)

        if self._points:
            if snapped == self._points[-1]:
                return True
            leg = InteractiveRoutePlanner(
                self._session, self._session.routing_net_id
            ).plan(
                self._points[-1],
                snapped,
                current=self._legs[-1].path[-1][1] if self._legs else self._start_side,
                preferred=self._side,
                insulated=self._insulated,
                cost_model=self._cost_model,
            )
            if leg is None:
                self._route_view.notify_status(
                    StatusEvent(
                        "route.no_path",
                        {"text": "Cannot route: no safe path", "timeout_ms": 3000},
                    )
                )
                return True
            self._legs.append(leg)
        else:
            self._start_side = self._side
        self._points.append(snapped)
        self._redraw_segments()
        self._sync_route_net()
        if len(self._points) == 1:
            _log.debug(
                "route.started",
                start=(snapped.x, snapped.y),
                insulated=self._insulated,
                side=self._side,
            )
            self._show_routing_hints(snapped)
        # Immediately show live segment from new point to current cursor.
        self.preview.show_live(snapped, snapped)
        return True

    def on_move(self, inp: PointerInput) -> None:
        if not self._points:
            return
        snapped = self._route_view.snap(inp.scene_pos)
        self.preview.show_live(self._points[-1], snapped)

    def _set_insulated(self, insulated: bool) -> None:
        """Update insulation, delegating persistence to the GUI when bound."""
        self._insulated = insulated
        if self._set_insulated_callback is not None:
            self._set_insulated_callback(insulated)
            return
        self.notify_status()

    def _set_side(self, side: str) -> None:
        self._side = side
        if self._set_side_callback is not None:
            self._set_side_callback(side)
            return
        self.notify_status()

    def set_options(
        self, *, insulated: bool | None = None, side: str | None = None
    ) -> None:
        """Update route presentation options from the owning GUI."""
        if insulated is not None:
            self._insulated = insulated
        if side is not None:
            self._side = side
        self.notify_status()

    def notify_status(self) -> None:
        """Update the main window status bar with current wire options."""
        if self._update_status_callback is not None:
            self._update_status_callback(self._insulated, self._side)

    def key_actions(self) -> dict[str, str | None]:
        return dict.fromkeys(
            (
                ACT_INSULATE,
                ACT_SIDE_TOP,
                ACT_SIDE_BOTTOM,
                ACT_SIDE_TOGGLE,
                ACT_BACK,
                ACT_ALTBACK,
            )
        )

    def key_claims(self) -> tuple[tuple[str, Callable[[], bool]], ...]:
        # Keep application shortcuts from consuming route options and backtracking.
        return tuple((action_id, lambda: True) for action_id in self.key_actions())

    def command_table(self) -> dict[str, Callable[[], object]]:
        """``action_id -> command`` — the data ``EditController.dispatch_tool_
        command`` runs (the GUI subclass's ``on_key`` resolves a key to one of
        these ids via the KeyMap and calls it)."""
        return {
            ACT_COMMIT: self._key_commit,
            ACT_CANCEL: self._key_cancel,
            ACT_INSULATE: self._key_toggle_insulated,
            ACT_SIDE_TOP: self._key_side_top,
            ACT_SIDE_BOTTOM: self._key_side_bottom,
            ACT_SIDE_TOGGLE: self._key_side_toggle,
            ACT_BACK: self._back,
            ACT_ALTBACK: self._back_to_pin,
        }

    def _key_commit(self) -> bool:
        return self.commit_op()

    def _key_cancel(self) -> bool:
        self._cancel()
        return True

    def has_pending_op(self) -> bool:
        return len(self._points) > 0

    def can_exit(self) -> bool:
        return not self.has_pending_op()

    def commit_op(self) -> bool:
        return self._commit()

    def cancel_op(self) -> bool:
        had = self.has_pending_op()
        self._cancel()  # clears points, stays routing
        return had

    def can_commit(self) -> bool:
        return bool(self._legs)

    def _back(self) -> bool:
        if not self._points:
            return False
        if not self._legs:
            self._cancel()
            return True
        self._legs.pop()
        self._points.pop()
        self._sync_route_net()
        self._redraw_segments()
        self.preview.show_live(self._points[-1], self._points[-1])
        return True

    def _back_to_pin(self) -> bool:
        if not self._legs:
            return self._back()
        pins = pin_positions(self._session)
        endpoint = self._points[-1]
        leaving_endpoint = True
        # Exclude the current endpoint: altback at a pin goes to the previous pin.
        for i in range(len(self._legs) - 1, -1, -1):
            path = self._legs[i].path
            for j in range(len(path) - 2, -1, -1):
                point, _ = path[j]
                if leaving_endpoint and point == endpoint:
                    continue
                leaving_endpoint = False
                if point not in pins:
                    continue
                insulated = self._legs[i].insulated
                self._legs = self._legs[:i]
                self._points = self._points[: i + 1]
                if j > 0 and point != path[0][0]:
                    self._legs.append(RouteLeg(path[: j + 1], insulated))
                    self._points.append(point)
                self._sync_route_net()
                self._redraw_segments()
                self.preview.show_live(point, point)
                return True
        while self._legs:
            self._back()
        return True

    def _redraw_segments(self) -> None:
        self.preview.clear_segments()
        self.preview.clear_live()
        self.preview.clear_hints()
        for leg in self._legs:
            for (a, side), (b, _) in zip(leg.path, leg.path[1:]):
                if a != b:
                    self.preview.add_segment(a, b, side=side)

    def _key_toggle_insulated(self) -> bool:
        self._set_insulated(not self._insulated)
        return True

    def _key_side_top(self) -> bool:
        self._set_side("top")
        return True

    def _key_side_bottom(self) -> bool:
        self._set_side("bottom")
        return True

    def _key_side_toggle(self) -> bool:
        self._set_side("bottom" if self._side == "top" else "top")
        return True

    # ------------------------------------------------------------------

    def _commit(self) -> bool:
        """Confirm every pin-to-pin conductor together, retaining a rejected route."""
        if not self._legs:
            self._cancel()
            return True
        wires = route_wires(self._legs, pin_positions(self._session))
        if not self._session.edit_controller.add_route(
            wires,
            terminal_wire_pin=self._points[-1] not in pin_positions(self._session),
            merge_prompt=self._merge_prompt,
        ):
            return False
        self._cancel()
        _log.info("route.committed", wires=len(wires))
        return True

    def _cancel(self) -> None:
        # Clear state first so on_scene_cleared() (triggered by refresh below)
        # sees empty _points and does not try to redraw deleted C++ objects.
        self._points.clear()
        self._legs.clear()
        self.preview.clear_segments()
        self.preview.clear_live()
        self.preview.clear_hints()
        self._clear_route_highlight()
        self._session.set_routing_net(None)

    def _show_routing_hints(self, source: Point) -> None:
        """Compute and render top-3 routing hint paths from source."""

        self.preview.clear_hints()
        session = self._session
        graph = ConnectivityGraph(
            board=session.board,
            layout=session.layout,
            components=session.components,
            instances=session.instances,
        )
        source_node = graph.node_for_pad(source, self._side)
        if source_node is None:
            return
        targets: list[Point] = []
        for net in session.schematic.nets.values():
            for pin_ref in net.pins:
                resolved = resolve_instance_definition(
                    pin_ref.component_id,
                    session.instances,
                    session.components,
                )
                if resolved is None:
                    continue
                inst, _ = resolved
                placement = session.layout.placements.get(pin_ref.component_id)
                if placement is None:
                    continue
                pin_pos = pin_world_position(
                    inst.resolved_footprint(),
                    placement,
                    pin_ref.pin_number,
                )
                pin_node = graph.node_for_pad(pin_pos, placement.side)
                if pin_node is not None and pin_node == source_node:
                    # This net contains our source — collect the other pads.
                    for other_ref in net.pins:
                        if other_ref == pin_ref:
                            continue
                        other_resolved = resolve_instance_definition(
                            other_ref.component_id,
                            session.instances,
                            session.components,
                        )
                        if other_resolved is None:
                            continue
                        other_inst, _ = other_resolved
                        other_pl = session.layout.placements.get(other_ref.component_id)
                        if other_pl is None:
                            continue
                        targets.append(
                            pin_world_position(
                                other_inst.resolved_footprint(),
                                other_pl,
                                other_ref.pin_number,
                            )
                        )
                    break
        if not targets:
            return
        results = self._session.edit_controller.find_paths(
            graph=graph,
            source=source,
            targets=targets,
            side=self._side,
            cost_model=self._cost_model,
            k=3,
            active_net_id=self._session.routing_net_id,
        )
        _log.debug("route.hints", paths_found=len(results), targets=len(targets))
        self.preview.show_hints(results)

    def _sync_route_net(self) -> None:
        """Use the first existing net touched by the retained clicks."""
        endpoints = [(self._points[0], self._start_side)] + [
            leg.path[-1] for leg in self._legs
        ]
        net_id = next(
            (
                nid
                for point, side in endpoints
                if (nid := self._net_at(point, side)) is not None
            ),
            None,
        )
        if net_id != self._session.routing_net_id:
            self._clear_route_highlight()
            self._session.set_routing_net(net_id)
        self._set_route_highlight(net_id=net_id)

    def _net_at(self, source: Point, side: str) -> uuid.UUID | None:
        """Resolve a pin or existing conductor at a retained route endpoint."""
        graph = self._session.connectivity_graph()
        source_node = graph.node_for_pad(source, side)
        if source_node is not None:
            for ref, net in self._session.schematic.pin_net_map().items():
                if graph.node_for_pin(ref) == source_node:
                    return net.id
        contacts = wire_net_ids_at(
            source,
            side,
            self._session.layout.wires,
            self._session.cached_wire_net_map(),
        )
        return next(iter(contacts)) if len(contacts) == 1 else None

    # ------------------------------------------------------------------
    # Route-active visual treatment (Etap 2 + 3)
    # ------------------------------------------------------------------

    def _set_route_highlight(self, *, net_id: uuid.UUID | None) -> None:
        """Push transient highlight entry + show background dim overlay.

        Idempotent — repeat calls within the same drag are no-ops.
        Cleared by :meth:`_clear_route_highlight`.
        """
        if self._route_highlight_active:
            return
        from protoboard.controller.highlight_entry import (
            PROFILE_ROUTE_ACTIVE,
            HighlightEntry,
        )

        comp_ids: frozenset[uuid.UUID] = frozenset()
        if net_id is not None:
            net = self._session.schematic.nets.get(net_id)
            if net is not None:
                comp_ids = frozenset(ref.component_id for ref in net.pins)
        self._session.highlight_stack.push_transient(
            HighlightEntry(
                comp_ids=comp_ids,
                net_id=net_id,
                profile=PROFILE_ROUTE_ACTIVE,
                label="Route active",
                transient=True,
            )
        )
        self.preview.show_dim()
        self._route_highlight_active = True

    def _clear_route_highlight(self) -> None:
        """Pop transient highlight + remove background dim overlay."""
        if not self._route_highlight_active:
            return
        self._session.highlight_stack.pop_transient()
        self.preview.clear_dim()
        self._route_highlight_active = False

    def on_scene_cleared(self) -> None:
        """Called after every refresh() — redraw committed lines from _points."""
        # Scene items were destroyed under us — the preview drops its refs,
        # then the tool re-renders from its own state (_points is tool state).
        self.preview.on_scene_cleared()

        self._redraw_segments()
        # Live line is NOT redrawn here — it will be recreated on the next
        # mouseMoveEvent via on_move() → show_live().
        # Re-add the background dim overlay if a route is in flight; the
        # scene clear wiped it.
        if self._route_highlight_active:
            self.preview.show_dim()
