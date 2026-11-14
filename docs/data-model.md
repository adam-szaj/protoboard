# Data model

## 1. Units

```python
# protoboard/units.py
class RasterUnit(NewType("RasterUnit", float)):
    """Raster unit. 1.0 = one hole pitch (typically 2.54 mm)."""

class Millimeter(NewType("Millimeter", float)):
    """Absolute physical dimension."""
```

- Internally all positions are `RasterUnit` (float — *not* int; fractional and
  negative gaps are legal).
- Conversion `RasterUnit ↔ mm` goes through `Board.raster_pitch_mm` (default 2.54).
- The UI offers a display unit toggle: HP (raster units), mm, inches.

## 2. Board box model

A board is a tree of TeX-style boxes; layout is computed in `RasterUnit`.

```python
# protoboard/domain/board/boxes.py
class SizePolicy(Enum):
    FIXED = "fixed"      # explicit width / height
    HUG   = "hug"        # fit to contents
    FILL  = "fill"       # stretch to fill the parent

@dataclass(frozen=True, slots=True)
class Box:
    width_policy: SizePolicy
    height_policy: SizePolicy
    width: float | None  = None  # required when policy=FIXED
    height: float | None = None
    margin: Insets = Insets.zero()  # may be negative

@dataclass(frozen=True, slots=True)
class HBox(Box):
    children: list[Box]
    gap: float = 1.0  # fractional, negative and zero values are legal

@dataclass(frozen=True, slots=True)
class VBox(Box):
    children: list[Box]
    gap: float = 1.0

@dataclass(frozen=True, slots=True)
class BoardGrid(Box):
    cell: Box            # cell template
    rows: int
    cols: int
    row_gap: float = 1.0
    col_gap: float = 1.0

# Atoms (tree leaves):
@dataclass(frozen=True, slots=True)
class PadAtom(Box):
    """A single hole."""
    layers: PadLayers   # see §3
    label: str | None = None

@dataclass(frozen=True, slots=True)
class StripAtom(Box):
    """A continuous strip of N galvanically connected holes."""
    length: int | Literal["fill"]
    orientation: Literal["horizontal", "vertical"]
    layers: PadLayers
    cuttable: bool = True   # whether the strip may be cut
    isolated: bool = False  # True = the copper between this atom and its
                            # siblings has been cut/scraped out
    label: str | None = None

@dataclass(frozen=True, slots=True)
class GapAtom(Box):
    """Empty space — no pads."""
```

A strip is built-in board copper, electrically equivalent to a bare wire
joining its pads. It is not a `Layout` wire: ordinary Delete cannot remove it
and routing does not add new strips. The intended interaction also allows
selecting a strip; ordinary selection currently supports components, wires
and groups only, so strip selection remains an implementation gap.

A **stripboard cut between pads** splits the original `StripAtom` into two
conductive segments. A cut **on a pad** produces up to three segments: the
two remaining conductive lengths and one `isolated=True` hole where copper
has been removed. Cutting near an end shortens the connected copper length
without moving any holes or changing the board dimensions. Separate segments
can carry different nets; a wire bridging the cut reconnects them.
There is no separate `cuts: list[StripCut]` field on `Layout` — cuts are part
of the board tree and are persisted in `board.yaml`. Undo restores the
original board tree.

**Layout engine (pure function):**

```python
def layout(box: Box, available: Size) -> LayoutResult:
    """Return the position of every atom in RasterUnit."""
```

Two-pass algorithm: (1) intrinsic-size pass — compute HUG sizes bottom-up;
(2) layout pass — distribute FILL space.

**Examples:**

```yaml
# 30 × 20 perfboard:
type: BoardGrid
rows: 20
cols: 30
row_gap: 1.0
col_gap: 1.0
cell:
  type: PadAtom
  layers: {top: true, bottom: true, plated_through: true}

# 30 × 20 stripboard:
type: VBox
gap: 1.0
children:
  - {type: StripAtom, length: 30, orientation: horizontal, layers: ...}
  # ... repeated 20 times (or via BoardGrid with StripAtom as the cell)

# breadboard with power rails (gap < 1 between rails, gap > 1 between blocks):
type: VBox
gap: 0.0
children:
  - {type: StripAtom, length: fill, orientation: horizontal, label: "+"}
  - {type: StripAtom, length: fill, orientation: horizontal, label: "−", margin: {top: -0.5}}
  - {type: GapAtom, height: 1.5}
  - {type: BoardGrid, rows: 5, cols: 30, cell: {type: StripAtom, length: 5, orientation: vertical}}
  # ...
```

## 3. Pads and layers

```python
@dataclass
class PadLayers:
    top: bool = True              # pad exists on the top layer
    bottom: bool = False          # pad exists on the bottom layer
    plated_through: bool = False  # galvanically connects top ↔ bottom
    # plated_through only makes sense when top=True and bottom=True
```

**Connectivity implications:**

- `top=True, bottom=False`: one node on the top layer.
- `top=True, bottom=True, plated=True`: one node (top and bottom are electrically
  the same).
- `top=True, bottom=True, plated=False`: **two independent nodes**; the user
  must connect them manually.

Layers are addressed by `LayerId` strings: `"top"`, `"bottom"`, and (future)
`"tape:top+1"`, `"tape:bottom+1"` for kapton-tape layers. The MVP only uses
`"top"` and `"bottom"`.

## 4. Components and packages

Full geometry — including rotation, flip and bbox — is documented in
[geometry.md](geometry.md). The package model, YAML definitions and generator
flow are documented in
[Komponenty i pakiety](components-and-packages.md).

```python
@dataclass(frozen=True, slots=True)
class MetaPin:
    labels: tuple[str, ...]

@dataclass(frozen=True, slots=True)
class PackageOption:
    name: str
    ref: str
    pin_map: dict[int, tuple[int, ...]]

@dataclass(frozen=True, slots=True)
class ComponentDefinition:
    name: str
    meta_pins: tuple[MetaPin, ...]
    package_options: tuple[PackageOption, ...]
    # classification, metadata and visual defaults omitted here

@dataclass(frozen=True, slots=True)
class ComponentInstance:
    id: UUID
    definition_ref: str
    refdes: str
    value: str
    package_variant: str | None = None
```

MetaPins express logical terminals and aliases. They have ordinals, not
physical package numbers. Every package option contains the complete mapping
for that physical variant. A logical terminal may map to zero or many physical
pins; a physical pin may map to only one logical terminal.

Library: a `library/` directory of YAML files (`opamps.yaml`,
`transistors.yaml`, `connectors.yaml`). Custom user library:
`~/.config/protoboard-designer/library/`.

### 4.1 Placement geometry — the source of truth (decided 2026-06-28)

A **placed** component resolves geometry through its instance selection, never
by inferring a package from logical pin count. Instance-less previews may call
`default_footprint()`, which resolves the first declared option.

**The mechanism — the instance carries its definition.** Rather than thread a
`families` catalogue through a dozen signatures, a placed instance holds a live
back-reference to the definition it was placed from and the package-family
catalogue. These fields are bound by `instance.bind(definition, families)` when
the instance enters a project (the same ritual as `build_pin_identities`) and are
**never serialized** — the loader reconstructs them from `definition_ref` + the
session catalogue. So the instance can resolve its own variant geometry:

- `instance.resolved_footprint()` — the single source of truth for "the footprint
  this placed component actually uses". Requires `bind()`; an **unbound** instance
  raises `UnboundInstanceError` (falling back to the definition default in a
  placement context is the exact silent-wrong-body bug this removes).
  `instance.resolved_package()` returns the selected catalogue `Package`, which
  directly implements `Footprint`; no geometry adapter is needed. Without an
  instance override, resolution uses the first declared `PackageOption`.
  An unresolved selected or default address raises `ValueError`.

**Resolution precedence** (`resolve_component_package`):

```
instance.package_variant  →  first declared PackageOption
```

Both addresses must resolve through the package-family catalogue and belong to
a declared option. `resolve_package_option(definition, package_variant, families)`
is the shared selector for geometry, MetaPin mapping, rendering and pre-placement
mechanics. A concrete option permits its exact address; a family option permits
that family's existing variants. The selector returns the declaring option, so
its `pin_map` and style remain the same after expanding a family variant.
Every runtime definition has at least one package option, so
`default_package_option()` and `default_package_ref()` always return a choice.
The definition stores no inline `Package`: authored `package:` blocks are
registered in the catalogue and normalized to an option. A missing package
declaration is an error; an explicit `package: {kind: generic}` and previews for
partially applied or variable-count generators remain supported.

## 5. Schematic — the logical graph (netlist)

```python
@dataclass
class PinRef:
    component_id: UUID
    pin_number: int

@dataclass
class Net:
    id: UUID
    name: str                # "VCC", "N$12"
    pins: set[PinRef]
    color: str | None = None
    is_global: bool = False  # rails like VCC/GND — treated as automatically
                             # exported by every group

@dataclass
class Schematic:
    components: dict[UUID, ComponentInstance]
    nets: dict[UUID, Net]
    # No geometry — this is the pure requirements graph.
```

## 6. Layout — the physical realisation

```python
@dataclass
class ComponentPlacement:
    component_id: UUID
    position: Point          # world position of pin 1 (more precisely: of
                             # the component origin — see geometry.md)
    rotation: Literal[0, 90, 180, 270]
    side: Literal["top", "bottom"]
    pin_offsets: dict[int, Point] = field(default_factory=dict)
    shared_pins: frozenset[int] = field(default_factory=frozenset)
    label_offset: Point = field(default_factory=Point.origin)
    vertical_flipped: bool = False
    locked: bool = False     # ignored by drag / autoroute when True

@dataclass
class Layout:
    placements: dict[UUID, ComponentPlacement]
    wires: WireCollection          # dict-keyed wires (see §6.1)
    groups: dict[UUID, ComponentGroup]
    knots: dict[UUID, Knot]        # endpoint hubs — see §6.1
    pin_knots: dict[PinRef, UUID]  # fast PinRef → PinKnot lookup
```

`Layout` has no `cuts` field — strip cuts are encoded in the board tree via
`StripAtom.isolated=True` (see §2).

### 6.1 Wire model — `Wire`, `Fragment` and `Knot`

A wire is the atomic *artefact to be soldered*. One physical piece of
insulated or bare wire — even when it traverses two board sides through a
plated-through pad — is **one** `Wire` instance with multiple `Fragment`s.

```python
@dataclass(frozen=True, slots=True)
class Fragment:
    path: tuple[Point, ...]
    side: Literal["top", "bottom"]

@dataclass(frozen=True, slots=True)
class KnotRef:
    id: UUID

@dataclass
class Wire:
    id: UUID                          # stable id (survives path edits)
    a: KnotRef                        # endpoint 0
    b: KnotRef                        # endpoint 1
    fragments: list[Fragment]         # ≥ 1; fragment boundary = plated-through via
    insulated: bool                   # per-wire — one artefact = one value
    color: str | None = None
```

A **knot** is the shared end-point hub through which multiple wires terminate.
There are three concrete kinds:

```python
@dataclass
class PinKnot:
    id: UUID
    pin: PinRef                       # identity; position resolved lazily
    wire_ids: frozenset[UUID]

@dataclass
class JointKnot:
    id: UUID
    position: Point                   # must coincide with a pad (DRC: OFF_PAD_JOINT)
    wire_ids: frozenset[UUID]

@dataclass
class WirePinKnot:
    id: UUID
    position: Point                   # must coincide with a plated-through pad
    net_id: NetId | None              # snapshotted from the owning wire
    wire_ids: frozenset[UUID]         # exactly one
```

A `WirePinKnot` is a *virtual goldpin* — a deliberate solder terminal at a
wire endpoint, equivalent to soldering a 1×01 pin-header into the hole.
See [pad-pin-wire-junction-semantics.md](pad-pin-wire-junction-semantics.md)
for the full semantics.

**Invariants:**

- A `Wire` has exactly two endpoints. Branching is realised by `JointKnot`s.
  Routing either endpoint onto an existing same-net wire's intermediate pad
  splits that wire into two and anchors all three conductors to one shared
  knot. The pad need not already be a stored path vertex: a simplified segment
  is split at the joining pad. Side checks use the local fragments, not the
  wire's first side. Undo restores the original path and terminal identities;
  redo preserves the split-wire IDs.
- A fragment boundary appears **only** where the wire physically crosses from
  one side of the board to the other through a plated-through pad (a real via).
- `insulated` is per-wire: an insulated jumper that crosses through a via stays
  one artefact (one value).
- A `JointKnot.position` must coincide with a pad — off-pad joints are not
  allowed (`_check_off_pad_joint` in DRC).
- `WirePinKnot.position` must coincide with a plated-through pad (DRC:
  `WIRE_PIN_OFF_PLATED_THROUGH`).
- `Layout.add_wire` / `remove_wire` own the back-reference invariant:
  `Knot.wire_ids == {w.id for w in wires if knot in (w.a, w.b)}`.
- `Layout.replace_wire_fragments(wire_id, frags)` **preserves** `wire.id` — this
  is the fix that closed the segment-proliferation bug in commit `d33ea56`.

**Auto-collapse `JointKnot` (degree 2):** `Layout.try_collapse_joint(knot_id, …)`
collapses a joint into a single wire when both incident wires share the same
`insulated` value **and** either (a) the same `side` at the boundary, or
(b) the joint position is plated-through (the via is preserved as a fragment
boundary). If neither holds, the joint stays and the user can remove it
manually via "Simplify joints".

## 7. ConnectivityGraph

```python
class ConnectivityGraph:
    """The electrical graph derived from Board + Layout.
    Every node represents one electrically distinct point."""

    def __init__(self, board: Board, layout: Layout,
                 components: dict[UUID, ComponentDefinition]): ...

    def electrical_nets(self) -> list[set[PinRef]]: ...
    def shorts(self) -> list[Short]: ...
```

**DRC = compare `Schematic.nets` against `ConnectivityGraph.electrical_nets()`**.

The implementation is a union-find structure with rollback; see
[connectivity.md](connectivity.md) for details.

## 8. Pad conflicts and automatic net creation

### Placement / drag conflicts

`domain/layout/pad_conflict.py` — pure domain helpers:

- `find_conflicts()` — detects when a new component's pin lands on an
  existing component's pad.
- `find_wire_conflicts()` — detects when a new component's pin lands on a
  point of a `Wire.path`.
- `find_wires_crossing_pads()` — detects bare wires running through the new
  pad in a forbidden direction.
- `find_skewed_wires()` — detects wires that would lose their ortho/diagonal
  shape after the move (deprecated path; the unified drag model classifies
  them upstream).

`ConflictKind`:

| Value | Meaning | Action |
|---|---|---|
| `SAME_NET` | both pins on the same net | auto-OK |
| `DIFFERENT_NETS` | different nets | block |
| `ONE_UNCONNECTED` | one pin has no net | dialog |
| `BOTH_UNCONNECTED` | neither pin has a net | dialog — creates a new net |
| `PIN_ON_WIRE_SAME_NET` | pin and wire on the same net | auto-OK |
| `PIN_ON_WIRE_DIFFERENT_NET` | different nets | block |
| `PIN_ON_WIRE_WITH_NET` | wire has a net, pin doesn't (or vice versa) | auto-join, no dialog |
| `PIN_ON_WIRE_UNCONNECTED` | neither has a net | auto-create a new net |

`ComponentPlacement.shared_pins: frozenset[int]` records which pins were
deliberately shared with another component.

`gui/placement_conflict.py::check_and_resolve()` runs the domain helpers,
opens a `PadConflictDialog` if needed, mutates `session.schematic.nets`, and
returns the resolved `ComponentPlacement` (or `None` if blocked).

### Automatic net creation while drawing wires

`domain/schematic/wire_net_ops.py`:

- `find_pin_at(pt, session)` — returns `(comp_id, pin_num)` if the point
  lands on a pin (tolerance 1e-4).
- `classify_wire_nets(wire, session)` → `WireNetKind`.

`gui/wire_net_resolver.py::resolve_wire_nets(session, wire, cmd)` mutates the
schematic and records the diff via `cmd.record_net_change()` so that undo
restores both layout and schematic atomically.

**Flow:** `RouteTool._commit()` → `AddWireWithNetsCommand` →
`resolve_wire_nets()` → `stack.execute(cmd)`.

When an interactive route is confirmed, its last clicked pad automatically
receives a `WirePinKnot` if no component pin or wire-pin exists there. The
terminal retains the routed net and shares the endpoint hub when joining an
existing wire. Creation is part of the same undo/redo operation as the route;
cancelling the preview creates no terminal.

## 9. Component groups (`ComponentGroup`)

```python
@dataclass(frozen=True)
class ExportedPin:
    component_id: uuid.UUID
    pin_number: int

@dataclass(frozen=True)
class ComponentGroup:
    id: uuid.UUID
    name: str
    component_ids: frozenset[uuid.UUID]
    child_group_ids: frozenset[uuid.UUID]
    exported_pins: frozenset[ExportedPin]
    lock_internal_wires: bool = False
```

**Root group:** `ROOT_GROUP_ID = UUID("00000000-0000-0000-0000-000000000001")`.
Created by `Layout.ensure_root_group()`; not shown in `GroupsPanel`.

**GUI — `SelectTool._group_stack`:**

- `[ROOT_GROUP_ID]` — root level; everything accessible.
- `[ROOT_GROUP_ID, g1]` — inside g1; the rest is dimmed (alpha 0.2/0.45).
- Double-click → push; Esc → pop.

**Encapsulated `exported_pins`:** every `ExportedPin ep ∈ G.exported_pins`
must satisfy either
(a) `ep.component_id ∈ G.component_ids` (direct ownership), **or**
(b) `∃ child ∈ G.child_group_ids: ep ∈ child.exported_pins` (re-exported
through a direct child's interface).

`domain/layout/group.py::exposable_surface(groups, gid)` returns the legal
exportable set; `validate_exported_pins(groups, gid)` returns the invalid
entries. Both are consumed by the DRC check (`GROUP_INVALID_EXPORT`) and by
the persistence loader, which silently strips violations on load.

**`lock_internal_wires`:** when `True`, owned wires of the group are added
to the *hard* collision mask. A foreign drag that would touch them is HARD-blocked
instead of being resolved as SOFT (auto-remove). See
[drag-pipeline-architecture.md](drag-pipeline-architecture.md).

**Persistence:** `layout.yaml` serialises every group with `id`, `name`,
`component_ids`, `child_group_ids`, `exported_pins`, and
`lock_internal_wires`.
