# Changing a placed component's package

Package changes are implemented as terminal floating transactions.

## Current behavior

Properties emits a component UUID and target address.
`EditController.begin_package_change` creates a `PackageChangeTransform` with an
independent candidate instance map and layout. MainWindow commits a clear change
immediately; otherwise `PackageChangeTool` keeps it floating. Existing symbolic
armed-transform commands provide movement, rotation, confirmation and cancellation;
clicking a pad relocates the candidate anchor. Leaving the tool cancels its preview
and restores the Properties selector.

For packages with flexible leads, first try to preserve every logical pin's
existing pad using the full placement reach interval, including non-horizontal
mounting. Offsets are recomputed for the target package rather than copied.
If this fit fails, use the place-component sequence: choose the anchor pad,
then each bendable nonanchor pin. Valid landing pads are highlighted; hover
previews a lead and a click fixes it. Confirmation is blocked until this
sequence is complete and DRC accepts the placement.

In this unfittable case, attached wires are discarded from the floating preview
instead of following the component. Committing removes them in the same undo
step as the package and placement change; cancellation preserves them. Logical
nets remain available for subsequent autorouting. A successful fit preserves
the wires.

Logical MetaPins, pin identities, schematic nets and PinKnot references are
separate from physical package pins. A package change must preserve those
logical identities and the component UUID. Do not remove and re-place the
component or rebuild its pin identities.

## Transaction

1. Resolve an offered target package and validate its mapping for every connected
   logical pin. Reject a target that cannot represent an existing connection.
2. Build an uncommitted candidate instance and placement. Preserve anchor,
   rotation, side and group membership. Reset physical `pin_offsets` when they
   cannot be fitted to the target package.
3. Reconcile attached wire endpoints using both old and new logical-to-physical
   pin mappings. Leave unrelated wires that merely share old coordinates alone.
4. Classify the complete candidate using DRC and electrical routing constraints.
   A clear candidate may commit immediately. On collision it remains floating.
5. While floating, allow movement and cancellation. Acceptance revalidates the
   candidate; a collision keeps it floating. Cancel discards the candidate and
   restores the Properties selection without adding history or dirtying state.
6. Commit the package, placement, wire fragments and affected knot geometry as
   one undoable operation. Undo and redo must restore the whole transaction.

Saving during floating must serialize committed state. No persistent floating
flag is needed. A classifier failure must block acceptance rather than allowing
an unchecked placement.

## Existing mechanisms and gaps

`PackageChangeTransform` specializes `ArmedTransform`; `PackageChangeTool`
specializes the GUI armed tool. They terminate on accept/cancel instead of
re-arming, and a package-only change counts as pending without any movement.

`PreviewState` carries candidate instances consistently through spatial reads,
snapping, PadIndex and DRC body checks. `SceneComposer` draws those instances and
the authoritative candidate layout, rebuilding cached geometry when the package
changes even at an unchanged placement. New relevant DRC errors and mounting-side
body/wire obstructions block acceptance. Unrelated existing DRC errors do not.

The domain `package_change` helpers reconcile original and candidate pin
positions using logical PinKnot references. The first physical pin of a logical
mapping is the canonical endpoint anchor. Only attached wire endpoints move;
interior vertices, layer transitions and unrelated far joints stay fixed. Skewed
endpoint segments gain orthogonal bends. Every move recomputes from the original
route to avoid accumulated edits. Collapsed fragments stay pending until a move
makes them representable. Failed flexible-pin fitting instead uses an unwired
placement preview and the existing undoable `DropWiresCommand`.

The accepted transaction is one macro containing
`SetComponentPackageVariantCommand` and `TransformDragSetCommand`. Existing
recording codecs cover both. Project persistence stores the accepted package and
geometry; saving while floating reads the unchanged committed state. Tests cover
recording replay and reloading accepted package addresses.

## Verification

Cover unchanged logical identities and net membership; changed pin numbering and
spacing; missing connected pin mappings; both wire endpoint orientations;
multiple wires per logical pin; multiple physical pins per logical pin; unrelated
coincident wires; reset physical offsets; collision at the original location;
blocked acceptance; move then accept; cancel restoring exact state and selector;
one-step undo/redo; groups; preview/render/DRC agreement; save during preview;
accepted project round-trip and command replay.
