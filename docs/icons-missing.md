# Actions without icons

17 actions in `protoboard.gui.actions.ALL_ACTIONS` have no icon.

This list covers the shared menu/toolbar action registry. Tool-local commands
and contextual options created outside this registry are not included.
Every action on the default toolbars already has an icon.

The remaining entries describe specialized editing operations, layer variants
or relation modes without an unambiguous conventional symbol.

## Edit → Design → Component

| Action ID | Label |
| --- | --- |
| `redrag_pins` | Re-drag Pins |

## Edit → Design → Wire

| Action ID | Label |
| --- | --- |
| `unweave_wires` | Unweave Selected Wires |

## Edit → Design → Group → Exported Pins

| Action ID | Label |
| --- | --- |
| `group_export_auto` | Group: Export Auto (external nets) |
| `group_export_all` | Group: Export All Pins |
| `group_export_clear` | Group: Clear Exported Pins |

## Edit → Generate

| Action ID | Label |
| --- | --- |
| `gen_shortcut_config` | Generate Shortcut Config File |

## View → Layers

| Action ID | Label |
| --- | --- |
| `layer_2` | Components Top |
| `layer_3` | Components Bottom |
| `layer_4` | Wires Top |
| `layer_5` | Wires Bottom |
| `layer_7` | Pin Names |
| `layer_10` | Pin Modifiers |

## Outside the main menu

| Action ID | Label |
| --- | --- |
| `relation_none` | Relation: None |
| `relation_logical_net` | Relation: Same Logical Net |
| `relation_physical_net` | Relation: Same Physical Net |
| `relation_unconnected` | Relation: Unconnected Pins |
| `relation_neighbors` | Relation: Neighbors |
