# Application and command icons

The original SVG artwork is licensed under the project's MIT license.

[Preview on light and dark backgrounds](images/icons-preview.svg)

- `src/protoboard/gui/assets/icons/pb-*.svg`: 66 toolbar/menu icons, 24 × 24
  viewBox, 1.75-unit rounded strokes and transparent backgrounds.
- `src/protoboard/gui/assets/icons/protoboard.svg`: application/window icon,
  a green pad grid with a gold routed wire, 64 × 64 viewBox.
- `src/protoboard/gui/actions.py`: `_ACTION_ICONS` assigns artwork to symbolic
  action identifiers. Every default toolbar action has an icon. Existing
  labels, tooltips, shortcuts and toolbar arrangements remain available.
- Toolbar buttons with an icon display only that icon; buttons without one
  display text. Menus retain both icons and labels. Tooltips include the current
  shortcut and update when its binding changes.
- [Actions without icons](icons-missing.md) lists the remaining registry entries.
- `Preferences → Paths → Rendering → Toolbar icon size` sets the toolbar size
  from 16 to 64 logical pixels (default 24). Apply updates existing toolbars
  immediately, and newly created toolbars inherit the same size. The value is
  saved as `render.toolbar_icon_size` in `app_settings.yaml`. Menu icons retain
  their system size.
- `src/protoboard/gui/icons.py`: loads bundled artwork. The SVG's `#202428`
  stroke is replaced with the current Qt button-text colour when painting;
  disabled and selected icons use their corresponding palette colours.
  `QIconEngine` paints the vector artwork at the requested size, including
  high-DPI displays. Other icon names still resolve through the desktop theme.
- `src/protoboard/app.py`: sets the application icon before opening dialogs.

Assets live inside the Python package so wheel installations include them.
To add a command icon, create a `pb-<name>.svg` in the same style and add an
entry to `_ACTION_ICONS`. Keep the `#202428` stroke for palette adaptation.
