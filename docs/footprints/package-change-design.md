# Changing a placed component's package

This is an implementation analysis, not an implemented interaction.

## Current behavior

Properties already offers package choices and emits a component UUID and target
address. `MainWindow._on_package_variant_changed` directly executes
`SetComponentPackageVariantCommand`. That command replaces the instance's
`package_variant` and supports undo, but does not reconcile wire geometry or
validate the resulting placement.

Logical MetaPins, pin identities, schematic nets and PinKnot references are
separate from physical package pins. A package change must preserve those
logical identities and the component UUID. Do not remove and re-place the
component or rebuild its pin identities.

## Required transaction

1. Resolve an offered target package and validate its mapping for every connected
   logical pin. Reject a target that cannot represent an existing connection.
2. Build an uncommitted candidate instance and placement. Preserve anchor,
   rotation, side and group membership. Reset physical `pin_offsets` when they
   cannot be transferred to the target package.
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

`ArmedTransform` and `ArmedTransformTool` provide preview, move/rotate/flip,
confirmation and cancellation. Package changes need a terminal accept/cancel
policy, because normal armed transforms can re-arm after completion. A
package-only change must count as pending even if placement coordinates do not
change.

`PreviewState` currently replaces layout while retaining live instances and a
live-session body-collision callback. Extend preview context to include candidate
instances consistently for rendering, pin positions, snapping, PadIndex and DRC.
`SceneComposer` must render that same candidate context. Otherwise visuals and
collision checks may use different packages.

`update_wires_for_move` calculates old and new pin positions from one resolved
footprint. A package replacement needs two instance/package contexts, so it
requires endpoint reconciliation rather than being treated as a plain move.
Resolve attachment through logical PinKnot references, including a logical pin
mapped to multiple physical pins. Do not inherit automatic wire-dropping behavior
from ordinary drag conflict handling.

`TransformDragSetCommand` already snapshots placement and wire geometry. It may
be combined with the package command in a validated macro, or extended to record
candidate instances. `package_variant`, placement offsets and package commands
already have persistence/recording support; any new command needs a recording
codec. Generated addresses need a reload test proving their catalogue entries
can be reconstructed.

## Verification

Cover unchanged logical identities and net membership; changed pin numbering and
spacing; missing connected pin mappings; both wire endpoint orientations;
multiple wires per logical pin; multiple physical pins per logical pin; unrelated
coincident wires; reset physical offsets; collision at the original location;
blocked acceptance; move then accept; cancel restoring exact state and selector;
one-step undo/redo; groups; preview/render/DRC agreement; save during preview;
accepted project round-trip and command replay.
