# DRC — Design Rule Check

```python
class DRCEngine:
    def check(self, project: Project) -> list[DRCIssue]: ...
    def check_with_graph(self, project: Project,
                        graph: ConnectivityGraph) -> list[DRCIssue]: ...

class DRCIssue:
    severity: Literal["error", "warning", "info"]
    code: str
    message: str
    locations: list[Point]
    affected_nets: list[UUID]
    affected_pins: list[PinRef]
    affected_wires: list[UUID]
    affected_components: list[UUID]
    axis_labels: tuple[str, str] = ("X", "Y")
```

## Implemented checks

| Code | Severity | Description |
|---|---|---|
| `OVERLAP` | error | Two components share a pad and at least one conflicting package pin is not bendable. |
| `BODY_OVERLAP` | error | Rendered component bodies intersect on the same side, a pin enters a blocking body, or rigid pins collide in a through-hole from opposite sides. |
| `SHORT` | error | Pads of different nets are electrically connected. |
| `FLOATING_PIN` | warning | A placed component has a pin with no `PinRef` in any net. |
| `BARE_WIRE_CROSS` | error | Two bare wires of different nets cross at the same point. |
| `BARE_WIRE_INTERIOR_CROSS` | error | A bare wire's *interior* (mid-segment) crosses a different-net bare wire. |
| `MISSING_NET` | error | A net from the schematic isn't fully realised on the board. |
| `OFF_PAD_JOINT` | error | A `JointKnot` sits at a position with no underlying pad. |
| `OFF_BOARD_PIN` | error | A component pin lands off the board outline. |
| `GROUP_INVALID_EXPORT` | error | `G.exported_pins` contains a pin that is neither a direct member of `G` nor re-exported by a direct child group. |
| `GROUP_MISSING_EXPORT` | warning | A net crosses the group boundary but no pin on either side is exposed via the export chain. |
| `GROUP_BOGUS_EXPORT` | warning | An exported pin belongs to a net that is internal to the group (doesn't reach outside). |
| `WIRE_PIN_OFF_PLATED_THROUGH` | error | A `WirePinKnot` sits on a non-plated-through pad. |
| `HALF_ORPHAN_WIRE` | warning | A wire endpoint is a free `JointKnot` (no pin, no mate, no `WirePinKnot`) — the wire has no deliberate terminal. Rule 9 from [pad-pin-wire-junction-semantics.md](pad-pin-wire-junction-semantics.md). |

## Inspecting issues

Clicking an issue highlights its affected objects, centres the board and returns
keyboard focus to the board. A primary click on the board or the `cancel` action
ends this inspection; panning and zooming keep the issue highlighted. Clicking
the same issue again toggles it off. Background DRC refreshes clear stale issue
highlights without taking keyboard focus from an edited field.

## Body collisions

Body checks have two stages. A conservative raster mask of each rendered
body's world-space bounding box and its actual pin positions finds candidate
pairs. Only candidates undergo vector intersection of the filled body outlines.
Sharing a raster cell alone is not a body collision; touching outline boundaries
without overlapping area is allowed.

`PackageRenderer.collision_path()` uses the same `render_body()` implementation
as the board view, including renderer plugins, rotation, reflection, upright
mounting and the actual pad axis of diagonal SMD parts. It extracts vector fills
without pen strokes, unfilled leads or text, and does not create value labels.
The Qt geometry adapter lives in services; the domain model remains Qt-free.
Temporary graphics primitives are not attached to a scene, so background DRC
workers can perform the same check without accessing the GUI scene.

Pin sharing on the same side remains the responsibility of `OVERLAP`, avoiding
a duplicate `BODY_OVERLAP` report. Existing bendable/shared-pin exemptions still
apply to opposite-side pin collisions. Blocking bodies are checked against exact
pin positions as well as against other bodies.

## Performance

`DRCEngine.check_with_graph()` accepts an already-built `ConnectivityGraph`
instead of building one from scratch. `session.connectivity_graph()` returns
a cached graph that is invalidated whenever the layout changes
(`session.invalidate_graph()`), so a repeated DRC pass on an unchanged
layout costs ~1.5 ms instead of ~7.8 ms.

Empty stripboard nodes (a strip with no pins attached) are ignored by DRC —
they do not produce `FLOATING_PIN`.

See [performance.md](performance.md) for the history of the DRC speed-ups.
