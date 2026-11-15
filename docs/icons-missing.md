# Actions without icons

57 actions in `protoboard.gui.actions.ALL_ACTIONS` have no icon.

This list covers the shared menu/toolbar action registry. Tool-local commands
and contextual options created outside this registry are not included.
Every action on the default toolbars already has an icon.

## File

| Action ID | Label |
| --- | --- |
| `close_project` | Close Project |
| `quit` | Quit |

## Edit → Design → Component

| Action ID | Label |
| --- | --- |
| `rotate_around_point` | Rotate Around Point |
| `flip` | Flip |
| `component_move_to_side` | Move to Other Side |
| `redrag_pins` | Re-drag Pins |

## Edit → Design → Wire

| Action ID | Label |
| --- | --- |
| `simplify_wire` | Simplify Selected Wires |
| `unweave_wires` | Unweave Selected Wires |
| `merge_wires` | Merge Wires |
| `wire_convert_from_wire_pin` | Wire: Convert Wire-pin Back to Endpoint |

## Edit → Design → Net

| Action ID | Label |
| --- | --- |
| `net_new` | Net: New… |
| `net_rename` | Net: Rename… |
| `net_set_color` | Net: Set Color… |
| `net_clear_color` | Net: Clear Color |
| `net_toggle_global` | Net: Toggle Global |
| `net_delete` | Net: Delete |
| `pin_assign_net` | Pin: Assign to Net… |
| `disconnect_pin` | Disconnect Pin from Net… |

## Edit → Design → Group

| Action ID | Label |
| --- | --- |
| `exit_group` | Exit Group |
| `group_rename` | Group: Rename Active… |

## Edit → Design → Group → Exported Pins

| Action ID | Label |
| --- | --- |
| `group_export_auto` | Group: Export Auto (external nets) |
| `group_export_all` | Group: Export All Pins |
| `group_export_clear` | Group: Clear Exported Pins |

## Edit → Board

| Action ID | Label |
| --- | --- |
| `board_resize` | Resize Board… |
| `board_spread` | Spread Components |

## Edit → Generate

| Action ID | Label |
| --- | --- |
| `gen_shortcut_config` | Generate Shortcut Config File |

## Select

| Action ID | Label |
| --- | --- |
| `select_all` | Select All |
| `deselect_all` | Deselect All |
| `select_all_components` | Select All Components |
| `deselect_all_components` | Deselect All Components |
| `select_all_wires` | Select All Wires |
| `deselect_all_wires` | Deselect All Wires |
| `clear_highlight` | Clear Highlight |

## View → Layers

| Action ID | Label |
| --- | --- |
| `layer_1` | Board |
| `layer_2` | Components Top |
| `layer_3` | Components Bottom |
| `layer_4` | Wires Top |
| `layer_5` | Wires Bottom |
| `layer_6` | Labels |
| `layer_7` | Pin Names |
| `layer_8` | Connections |
| `layer_9` | Pin Pads |
| `layer_10` | Pin Modifiers |
| `layers_reset` | Reset All Layers |

## View

| Action ID | Label |
| --- | --- |
| `fullscreen` | Full Screen |
| `customize_toolbars` | Customize Toolbars… |

## Outside the main menu

| Action ID | Label |
| --- | --- |
| `filter_toggle_components` | Filter: Toggle Components |
| `filter_toggle_wires` | Filter: Toggle Wires |
| `filter_toggle_groups` | Filter: Toggle Groups |
| `highlight_cycle` | Cycle Relation Class |
| `relation_cycle_back` | Cycle Relation Class (Back) |
| `relation_none` | Relation: None |
| `relation_logical_net` | Relation: Same Logical Net |
| `relation_physical_net` | Relation: Same Physical Net |
| `relation_unconnected` | Relation: Unconnected Pins |
| `relation_neighbors` | Relation: Neighbors |
| `highlight_toggle` | Highlight Toggle |
