# SPDX-License-Identifier: MIT
"""Properties panel — selected component editor."""

from __future__ import annotations

import uuid
from collections.abc import Callable
from typing import TYPE_CHECKING, Any

from PySide6.QtCore import Qt, QTimer, Signal
from PySide6.QtGui import QKeyEvent
from PySide6.QtWidgets import (
    QApplication,
    QCheckBox,
    QComboBox,
    QDoubleSpinBox,
    QFormLayout,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPushButton,
    QScrollArea,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from protoboard.domain.commands.wire_pin_cmds import SetWirePinPropertiesCommand
from protoboard.domain.components.appearance import Appearance, parse_style
from protoboard.domain.components.definition import ComponentDefinition
from protoboard.domain.components.instance import ComponentInstance
from protoboard.domain.components.package import meta_pin_for_package_pin
from protoboard.domain.components.package.bend import PinBendSpec
from protoboard.domain.components.package.component_package import (
    resolve_component_package,
)
from protoboard.domain.components.package.family import PackageFamily
from protoboard.domain.components.package.reach import effective_bend_specs
from protoboard.domain.layout.knot import JointKnot, WirePinKnot
from protoboard.domain.layout.placement import ComponentPlacement, pin_world_position
from protoboard.errors import UnboundInstanceError
from protoboard.geometry import Vector
from protoboard.gui.keymap import AbstractKeyMap, KeyMap
from protoboard.gui.panel_commands import PanelCommandHost
from protoboard.instrumentation.debug_trace import traced

if TYPE_CHECKING:
    from protoboard.gui.session import EditorSession


def _package_pin_detail_label(
    defn: ComponentDefinition,
    instance: ComponentInstance | None,
    package_pin_number: int,
) -> str:
    """Build the detailed label for a physical package pin."""
    physical_label = f"Pin {package_pin_number}"
    meta_pin_index = meta_pin_for_package_pin(defn, instance, package_pin_number)
    if meta_pin_index is None:
        return physical_label
    labels = " / ".join(defn.meta_pin(meta_pin_index).labels)
    return f"{physical_label} ({labels})"


class PropertiesPanel(QWidget):
    """Shows editable fields for the selected component."""

    # id, refdes, value, tolerance, rotation, label_offset_x, label_offset_y
    component_changed = Signal(uuid.UUID, str, str, str, int, float, float)
    # id, {pin_number: Vector} — emitted when Apply is clicked and offsets changed
    pin_offsets_changed = Signal(uuid.UUID, object)
    # id, package_variant (str "family/variant_id" or None for default)
    package_variant_changed = Signal(uuid.UUID, object)
    # id, Appearance or None (None = clear the per-instance style override).
    # Emitted from Apply, only when the fields differ from the shown value.
    appearance_changed = Signal(uuid.UUID, object)

    @traced()
    def __init__(self, parent: object = None) -> None:
        super().__init__(parent)  # type: ignore[arg-type]
        contents = QWidget()
        layout = QVBoxLayout(contents)
        self._scroll = QScrollArea()
        self._scroll.setWidgetResizable(True)
        self._scroll.setWidget(contents)
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.addWidget(self._scroll)
        layout.setContentsMargins(4, 4, 4, 4)

        # Component properties group.
        grp = QGroupBox("Component")
        form = QFormLayout(grp)
        self._refdes_edit = QLineEdit()
        self._value_edit = QLineEdit()
        self._tolerance_edit = QLineEdit()
        self._tolerance_edit.setPlaceholderText("e.g. 5% — empty = unspecified")
        self._tolerance_edit.setToolTip(
            "Manufacturing tolerance of the value (e.g. 5%, 1%). Drives the "
            "tolerance colour band on axial resistors/inductors; 20% renders "
            "as no band (its IEC encoding).",
        )
        self._rotation_combo = QComboBox()
        self._rotation_combo.addItems(["0°", "90°", "180°", "270°"])

        self._label_x_spin = QDoubleSpinBox()
        self._label_x_spin.setRange(-20.0, 20.0)
        self._label_x_spin.setSingleStep(0.5)
        self._label_x_spin.setDecimals(2)
        self._label_x_spin.setToolTip("Label X offset relative to component bbox")

        self._label_y_spin = QDoubleSpinBox()
        self._label_y_spin.setRange(-20.0, 20.0)
        self._label_y_spin.setSingleStep(0.5)
        self._label_y_spin.setDecimals(2)
        self._label_y_spin.setToolTip("Label Y offset relative to component bbox")

        self._reset_label_btn = QPushButton("↺")
        self._reset_label_btn.setFixedWidth(28)
        self._reset_label_btn.setToolTip("Reset label offset to default (0.05, 0.05)")
        self._reset_label_btn.clicked.connect(self._on_reset_label)

        label_x_row = QHBoxLayout()
        label_x_row.addWidget(self._label_x_spin)
        label_x_row.addWidget(self._reset_label_btn)

        self._apply_btn = QPushButton("Apply")

        self._footprint_label = QLabel()
        self._footprint_label.setWordWrap(True)
        self._footprint_label.setStyleSheet("color: #888; font-size: 10px;")

        self._body_variant_combo = QComboBox()
        self._body_variant_combo.setToolTip(
            "Physical body package (e.g. DO-35, DIN-0207).  Picking a "
            "variant overrides the library default for this instance only.",
        )

        # Per-instance visual style override (Appearance): body fill colour +
        # corner radius.  Text fields, committed via Apply like refdes/value;
        # an EMPTY field means "no override" (falls back to the option /
        # definition style, then the package / theme defaults).
        self._style_color_edit = QLineEdit()
        self._style_color_edit.setPlaceholderText("#RRGGBB[AA] — empty = default")
        self._style_color_edit.setToolTip(
            "Body fill colour override for this instance (CSS hex, alpha "
            "last).  Clear the field to fall back to the package colour.",
        )
        self._style_radius_edit = QLineEdit()
        self._style_radius_edit.setPlaceholderText("mm (1–4 values) — empty = default")
        self._style_radius_edit.setToolTip(
            "Body corner radius override in millimetres — 1 to 4 values in "
            "CSS border-radius order (0 = sharp corners).  Clear the field "
            "to fall back to the package edge style.",
        )

        form.addRow("RefDes:", self._refdes_edit)
        form.addRow("Value:", self._value_edit)
        form.addRow("Tolerance:", self._tolerance_edit)
        form.addRow("Rotation:", self._rotation_combo)
        form.addRow("Label X:", label_x_row)
        form.addRow("Label Y:", self._label_y_spin)
        form.addRow("Footprint:", self._footprint_label)
        self._body_variant_form_row_label = QLabel("Body:")
        form.addRow(self._body_variant_form_row_label, self._body_variant_combo)
        form.addRow("Body color:", self._style_color_edit)
        form.addRow("Corner radius:", self._style_radius_edit)
        self._component_grp = grp
        layout.addWidget(grp)
        self._wire_pin_grp = QGroupBox("Wire-pin")
        pin_form = QFormLayout(self._wire_pin_grp)
        self._wire_pin_point = QComboBox()
        self._wire_pin_type = QComboBox()
        self._wire_pin_type.addItems(["joint", "terminal"])
        self._wire_pin_auto = QCheckBox("Remove when redundant")
        self._wire_pin_auto.setToolTip(
            "For joints: merge compatible wires automatically when only two remain"
        )
        self._wire_pin_error = QLabel()
        self._wire_pin_error.setWordWrap(True)
        pin_form.addRow("Point:", self._wire_pin_point)
        pin_form.addRow("Type:", self._wire_pin_type)
        pin_form.addRow("Auto:", self._wire_pin_auto)
        pin_form.addRow(self._wire_pin_error)
        self._wire_pin_point.currentIndexChanged.connect(self._populate_wire_pin)
        self._wire_pin_grp.hide()
        self._selected_wires: set[uuid.UUID] = set()
        self._layout_changed_slot = self._on_layout_changed
        self._shown_package_variant: str | None = None
        layout.addWidget(self._wire_pin_grp)
        layout.addWidget(self._apply_btn)

        self._body_variant_form_row_label.setVisible(False)
        self._body_variant_combo.setVisible(False)

        self._apply_btn.clicked.connect(self._on_apply)
        self._body_variant_combo.currentIndexChanged.connect(
            self._on_package_variant_changed,
        )
        self._current_id: uuid.UUID | None = None
        # The appearance the style fields were last populated with — Apply
        # compares against it so an unchanged form emits no no-op command.
        self._shown_appearance: Appearance | None = None
        # Set via set_session(); the panel fetches inst/placement/defn itself now
        # that it subscribes to selection directly (no MainWindow fan-out).
        self._session: EditorSession | None = None
        self._selection_changed_slot = self._on_session_selection
        self._body_variant_addresses: list[str | None] = []

        # Pin offsets group — dynamically populated, hidden when empty.
        self._pin_offsets_grp = QGroupBox("Pin Offsets (bent leads)")
        self._pin_offsets_form = QFormLayout(self._pin_offsets_grp)
        self._pin_offset_spins: dict[int, tuple[QDoubleSpinBox, QDoubleSpinBox]] = {}
        self._pin_bend_widgets: dict[int, _BendWidget] = {}
        layout.addWidget(self._pin_offsets_grp)
        self._pin_offsets_grp.setVisible(False)

        # Package parameters — schema-driven, shown when the selected component
        # has a package carrying a ParamSchema. Editability comes from the
        # schema's fields_view (a hole/null field is RW; a set/default/auto value
        # is read-only). Read-only is signalled non-colour (a "(set)"/"(auto)"
        # suffix + a non-editable field) — the user can have trouble with colour.
        self._params_grp = QGroupBox("Parameters")
        self._params_form = QFormLayout(self._params_grp)
        # path -> editor widget, rebuilt per selection.
        self._param_widgets: dict[str, QLineEdit] = {}
        layout.addWidget(self._params_grp)
        self._params_grp.setVisible(False)

        # Geometry debug table — read-only, shown when component selected.
        self._geo_grp = QGroupBox("Geometry")
        geo_layout = QVBoxLayout(self._geo_grp)
        geo_layout.setContentsMargins(2, 2, 2, 2)
        self._geo_table = QTableWidget(0, 2)
        self._geo_table.setHorizontalHeaderLabels(["Parameter", "Value"])
        self._geo_table.horizontalHeader().setStretchLastSection(True)
        self._geo_table.verticalHeader().setVisible(False)
        self._geo_table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        self._geo_table.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
        self._geo_table.setAlternatingRowColors(True)
        self._geo_table.setMinimumHeight(120)
        geo_layout.addWidget(self._geo_table)
        layout.addWidget(self._geo_grp)
        self._geo_grp.setVisible(False)

        layout.addStretch()
        self._popup_return = False
        self._command_host = PanelCommandHost(
            self,
            self.key_actions(),
            self.command_table(),
            accepts_event=self._accepts_command_event,
        )
        self.refresh_shortcut_ui()

    @property
    def keymap(self) -> KeyMap:
        return self._command_host.keymap

    def set_parent_keymap(self, parent: AbstractKeyMap) -> None:
        self._command_host.set_parent_keymap(parent)
        self.refresh_shortcut_ui()

    def refresh_shortcut_ui(self) -> None:
        shortcut = self.keymap.resolve_display("properties-panel.action.apply")
        self._apply_btn.setToolTip(
            f"Apply component changes ({shortcut})"
            if shortcut
            else "Apply component changes"
        )

    def key_actions(self) -> dict[str, str | None]:
        return {"properties-panel.action.apply": "Return|Enter"}

    def command_table(self) -> dict[str, Callable[[], object]]:
        return {"properties-panel.action.apply": self._apply_from_keyboard}

    def _apply_from_keyboard(self) -> None:
        for spin in self.findChildren(QDoubleSpinBox):
            spin.interpretText()
        self._on_apply()

    def _editable_fields(self) -> list[QWidget]:
        # Bend widgets are read-only labels; lead offsets are edited on the board.
        if self._wire_pin_grp.isVisible():
            return [self._wire_pin_point, self._wire_pin_type, self._wire_pin_auto]
        fields: list[QWidget] = [
            self._refdes_edit,
            self._value_edit,
            self._tolerance_edit,
            self._rotation_combo,
            self._label_x_spin,
            self._label_y_spin,
            self._body_variant_combo,
            self._style_color_edit,
            self._style_radius_edit,
        ]
        fields.extend(
            edit for edit in self._param_widgets.values() if not edit.isReadOnly()
        )
        return fields

    def focusNextPrevChild(self, next: bool) -> bool:
        fields = [
            field
            for field in self._editable_fields()
            if field.isVisible() and field.isEnabled()
        ]
        if not fields:
            return super().focusNextPrevChild(next)
        focused = QApplication.focusWidget()
        index = -1 if next else 0
        for i, field in enumerate(fields):
            if focused is not None and (
                field is focused or field.isAncestorOf(focused)
            ):
                index = i
                break
        target = fields[(index + (1 if next else -1)) % len(fields)]
        target.setFocus(
            Qt.FocusReason.TabFocusReason if next else Qt.FocusReason.BacktabFocusReason
        )
        self._scroll.ensureWidgetVisible(target)
        return True

    def _end_popup_return(self) -> None:
        self._popup_return = False

    def _accepts_command_event(self, event: QKeyEvent) -> bool:
        if not self.keymap.matches(
            event.key(), event.modifiers(), "properties-panel.action.apply"
        ):
            return False
        if QApplication.activePopupWidget() is not None:
            # Qt closes a combo popup before propagating its key to the combo.
            # Preserve the popup gesture until this dispatch has finished.
            self._popup_return = True
            QTimer.singleShot(0, self._end_popup_return)
        return not self._popup_return

    # ------------------------------------------------------------------

    @traced()
    def set_session(self, session: EditorSession) -> None:
        """Bind the session and subscribe to its selection broadcasts.

        The panel owns its own board -> panel sync (no MainWindow fan-out): it
        listens to ``selection_changed`` and pulls the selected instance's
        placement/definition straight off the session.  Re-binding on a session
        swap moves the subscription off the dead session.
        """
        if self._session is session:
            return
        if self._session is not None:
            try:
                self._session.selection_changed.disconnect(self._selection_changed_slot)
                self._session.layout_changed.disconnect(self._layout_changed_slot)
            except (TypeError, RuntimeError):
                pass
        self._session = session
        try:
            session.selection_changed.connect(self._selection_changed_slot)
            session.layout_changed.connect(self._layout_changed_slot)
        except (TypeError, RuntimeError):
            pass

    @traced()
    def _on_session_selection(
        self, comp_ids: object, _wire_ids: object, _net_id: object
    ) -> None:
        """Board -> panel: show the single selected component, else clear.

        Mirrors the old ``MainWindow._sync_properties_panel`` — moved here so the
        panel drives itself.  Only a lone component selection populates the
        editor; anything else (multi-select, wire, group, empty) clears it.
        """
        ids = (
            list(comp_ids)
            if isinstance(comp_ids, (set, frozenset, list, tuple))
            else []
        )
        self._selected_wires = (
            set(_wire_ids)
            if isinstance(_wire_ids, (set, frozenset, list, tuple))
            else set()
        )
        if len(ids) != 1 or self._session is None:
            self.clear_component()
            self._refresh_wire_pins()
            return
        self._wire_pin_grp.hide()
        self._component_grp.show()
        cid = ids[0]
        placed = self._session.placed_component(cid)
        if placed is None:
            self.clear_component()
            return
        self.show_component(
            placed.instance,
            placed.placement,
            placed.definition,
            package_families=self._session.package_families,
        )

    def _on_layout_changed(self) -> None:
        if self._session is not None and self._current_id is not None:
            placed = self._session.placed_component(self._current_id)
            if placed is None:
                self.clear_component()
            elif placed.instance.package_variant != self._shown_package_variant:
                self.show_component(
                    placed.instance,
                    placed.placement,
                    placed.definition,
                    package_families=self._session.package_families,
                )
        self._refresh_wire_pins()

    def _refresh_wire_pins(self) -> None:
        if (
            self._session is None
            or not self._selected_wires
            or self._current_id is not None
        ):
            return
        previous = self._wire_pin_point.currentData()
        knots = {}
        for wid in sorted(self._selected_wires):
            wire = self._session.layout.wires.get(wid)
            if wire is None:
                continue
            for ref in (wire.a, wire.b):
                knot = (
                    self._session.layout.knots.get(ref.id) if ref is not None else None
                )
                if isinstance(knot, (JointKnot, WirePinKnot)):
                    knots[knot.id] = knot
        self._wire_pin_point.blockSignals(True)
        self._wire_pin_point.clear()
        for knot in knots.values():
            self._wire_pin_point.addItem(
                f"({knot.position.x:g}, {knot.position.y:g}) "
                f"· {len(knot.wire_ids)} wires",
                knot.id,
            )
        index = self._wire_pin_point.findData(previous)
        self._wire_pin_point.setCurrentIndex(max(0, index))
        self._wire_pin_point.blockSignals(False)
        self._wire_pin_grp.setVisible(bool(knots))
        self._component_grp.setVisible(not knots)
        self._populate_wire_pin()

    def _populate_wire_pin(self) -> None:
        if self._session is None:
            return
        knot = self._session.layout.knots.get(self._wire_pin_point.currentData())
        if isinstance(knot, (JointKnot, WirePinKnot)):
            self._wire_pin_type.setCurrentText(knot.type)
            self._wire_pin_auto.setChecked(knot.auto)
            self._wire_pin_error.clear()

    @traced()
    def show_component(
        self,
        inst: ComponentInstance,
        placement: ComponentPlacement | None = None,
        defn: ComponentDefinition | None = None,
        package_families: dict[str, PackageFamily] | None = None,
    ) -> None:
        self._component_grp.show()
        self._wire_pin_grp.hide()
        self._shown_package_variant = inst.package_variant
        self._current_id = inst.id
        self._populate_basic_fields(inst, placement)
        self._rebuild_pin_offsets(
            defn,
            placement.pin_offsets if placement is not None else {},
            inst,
            package_families or {},
        )
        self._update_geometry_table(placement, defn, inst, package_families or {})
        self._rebuild_body_variant_combo(
            defn,
            inst.package_variant,
            package_families or {},
        )
        self._rebuild_parameters(defn, inst, package_families or {})

    @traced()
    def _populate_basic_fields(
        self,
        inst: ComponentInstance,
        placement: ComponentPlacement | None,
    ) -> None:
        """Write the refdes/value/footprint and (if placed) rotation/label fields."""
        self._refdes_edit.setText(inst.refdes)
        self._value_edit.setText(inst.value)
        self._tolerance_edit.setText(inst.tolerance or "")
        self._footprint_label.setText(inst.definition_ref)
        self._populate_appearance_fields(inst.appearance)
        if placement is not None:
            idx = placement.rotation // 90
            self._rotation_combo.setCurrentIndex(idx)
            self._label_x_spin.setValue(placement.label_offset.dx)
            self._label_y_spin.setValue(placement.label_offset.dy)

    @traced()
    def clear_component(self) -> None:
        self._current_id = None
        self._wire_pin_grp.hide()
        self._component_grp.show()
        self._refdes_edit.clear()
        self._value_edit.clear()
        self._tolerance_edit.clear()
        self._footprint_label.clear()
        self._populate_appearance_fields(None)
        self._rebuild_pin_offsets(None, {})
        self._rebuild_body_variant_combo(None, None, {})
        self._rebuild_parameters(None, None, {})
        self._geo_table.setRowCount(0)
        self._geo_grp.setVisible(False)

    # ------------------------------------------------------------------
    # Pin offsets section
    # ------------------------------------------------------------------

    @traced()
    def _rebuild_pin_offsets(
        self,
        defn: ComponentDefinition | None,
        current_offsets: dict[int, Vector],
        instance: ComponentInstance | None = None,
        package_families: dict[str, PackageFamily] | None = None,
    ) -> None:
        while self._pin_offsets_form.rowCount():
            self._pin_offsets_form.removeRow(0)
        self._pin_offset_spins.clear()
        self._pin_bend_widgets = {}

        # Package-aware specs: the chosen footprint variant (incl. an SMD chip's
        # discrete mount points) drives bending. We pass the placed instance +
        # the catalogue so a part whose bodies live in ``package_options:``
        # (e.g. ``R`` as ``SMD-0805``) shows the SMD mount picker, matching the
        # place tool — not the legacy axial ``bendable_pins``.
        specs = (
            effective_bend_specs(defn, instance, package_families)
            if defn is not None
            else {}
        )
        if defn is None or not specs:
            self._pin_offsets_grp.setVisible(False)
            return

        for pin_num in sorted(specs.keys()):
            spec: PinBendSpec = specs[pin_num]
            current = current_offsets.get(pin_num, spec.default_offset)

            if spec.is_free():
                widget: _BendWidget = _FreeBendWidget(spec, current)
            else:
                continue

            widget.value_changed.connect(self._on_bend_changed)
            self._pin_bend_widgets[pin_num] = widget
            self._pin_offsets_form.addRow(
                f"{_package_pin_detail_label(defn, instance, pin_num)}:", widget
            )

        self._pin_offsets_grp.setVisible(bool(self._pin_bend_widgets))

    @traced()
    def _rebuild_parameters(
        self,
        defn: ComponentDefinition | None,
        inst: ComponentInstance | None,
        packages: dict[str, Any],
    ) -> None:
        """Show the resolved package's schema-declared parameters.

        Resolves the selected component's package (instance override → definition
        default → inline) and renders one row per ``schema`` field via
        ``fields_view``. Editability is read off each field's status: a null /
        ``REQUIRED_EMPTY`` field is editable (a hole the author left for the
        user); a concrete value, a filled default, or ``auto`` is read-only.
        Read-only is signalled *without colour* — a status suffix on the label
        (``(set)`` / ``(auto)``) and a non-editable field — because the user can
        have trouble distinguishing colours. Hidden when the package has no
        schema (synthetic bodies, or parts not yet on the schema format).
        """
        self._clear_params_form()
        if defn is None:
            self._params_grp.setVisible(False)
            return
        package = resolve_component_package(defn, inst, packages)
        schema = getattr(package, "schema", None)
        raw_values = getattr(package, "raw_values", None)
        if schema is None or raw_values is None:
            self._params_grp.setVisible(False)
            return
        views = schema.fields_view(raw_values)
        if not views:
            self._params_grp.setVisible(False)
            return

        for view in views:
            self._add_param_row(view)
        self._params_grp.setVisible(True)

    @traced()
    def _clear_params_form(self) -> None:
        self._param_widgets = {}
        while self._params_form.rowCount():
            self._params_form.removeRow(0)

    @traced()
    def _add_param_row(self, view: Any) -> None:
        """One label+editor row for a FieldView (read-only signalled non-colour)."""
        from protoboard.domain.components.package.schema import FieldStatus

        leaf = view.path.rsplit(".", 1)[-1]
        suffix = {
            FieldStatus.REQUIRED_EMPTY: "",  # editable → no suffix
            FieldStatus.SET: "  (set)",
            FieldStatus.AUTO: "  (auto)",
        }[view.status]
        label = QLabel(f"{leaf}{suffix}")
        edit = QLineEdit()
        edit.setText("" if view.value is None else str(view.value))
        edit.setReadOnly(not view.editable)
        if not view.editable:
            # Non-colour read-only cue: a clear-button-less, non-editable field
            # plus the label suffix. A tooltip explains why it cannot be edited.
            reason = (
                "computed by the package generator"
                if view.status is FieldStatus.AUTO
                else "fixed by the package definition"
            )
            edit.setToolTip(f"Read-only — {reason}.")
        else:
            edit.setToolTip("Editable — left open by the package definition.")
        self._params_form.addRow(label, edit)
        self._param_widgets[view.path] = edit

    @traced()
    def _update_geometry_table(
        self,
        placement: ComponentPlacement | None,
        defn: ComponentDefinition | None,
        inst: ComponentInstance | None = None,
        package_families: dict[str, PackageFamily] | None = None,
    ) -> None:
        self._geo_table.setRowCount(0)
        if placement is None:
            self._geo_grp.setVisible(False)
            return

        rows: list[tuple[str, str]] = []

        # Placement fields.
        rows.append(("origin.x", f"{placement.position.x:.4f}"))
        rows.append(("origin.y", f"{placement.position.y:.4f}"))
        rows.append(("rotation", f"{placement.rotation}°"))
        rows.append(("side", placement.side))
        rows.append(("vertical_flipped", str(placement.vertical_flipped)))

        # Per-pin geometry — resolved against the instance's chosen variant.
        if defn is not None:
            if inst is None:
                raise UnboundInstanceError(
                    f"geometry table called for {defn.name!r} without an instance"
                )
            fp = inst.resolved_footprint()
            fp_positions = fp.pin_positions()
            for i, fp_pos in enumerate(fp_positions):
                pin_num = i + 1
                off = placement.pin_offsets.get(pin_num, Vector(0.0, 0.0))
                world = pin_world_position(fp, placement, pin_num)
                rows.append(
                    (f"── pin {pin_num} fp_pos", f"({fp_pos.x:g}, {fp_pos.y:g})")
                )
                if off.dx != 0.0 or off.dy != 0.0:
                    rows.append(
                        (f"   pin {pin_num} offset", f"({off.dx:g}, {off.dy:g})")
                    )
                rows.append(
                    (f"   pin {pin_num} world", f"({world.x:.3f}, {world.y:.3f})")
                )

        self._geo_table.setRowCount(len(rows))
        for row_idx, (param, value) in enumerate(rows):
            param_item = QTableWidgetItem(param)
            param_item.setFont(self._geo_table.font())
            value_item = QTableWidgetItem(value)
            self._geo_table.setItem(row_idx, 0, param_item)
            self._geo_table.setItem(row_idx, 1, value_item)

        self._geo_table.resizeColumnToContents(0)
        self._geo_table.resizeRowsToContents()
        # Resize table height to fit content (capped at 400px).
        row_h = sum(
            self._geo_table.rowHeight(r) for r in range(self._geo_table.rowCount())
        )
        header_h = self._geo_table.horizontalHeader().height()
        self._geo_table.setMaximumHeight(min(row_h + header_h + 4, 400))
        self._geo_grp.setVisible(True)

    @traced()
    def _on_bend_changed(self) -> None:
        if self._current_id is not None:
            self.pin_offsets_changed.emit(self._current_id, self._collect_pin_offsets())

    @traced()
    def _collect_pin_offsets(self) -> dict[int, Vector]:
        result: dict[int, Vector] = {}
        for pin_num, widget in self._pin_bend_widgets.items():
            pt = widget.current_value()
            if pt.dx != 0.0 or pt.dy != 0.0:
                result[pin_num] = pt
        # Also collect legacy spin-box values (harmless if dict is empty)
        for pin_num, (sx, sy) in self._pin_offset_spins.items():
            x, y = sx.value(), sy.value()
            if x != 0.0 or y != 0.0:
                result[pin_num] = Vector(x, y)
        return result

    # ------------------------------------------------------------------

    @traced()
    def _rebuild_body_variant_combo(
        self,
        defn: ComponentDefinition | None,
        current_variant: str | None,
        packages: dict[str, PackageFamily],
    ) -> None:
        """Repopulate the body-variant dropdown for the current instance.

        ``packages`` is the package-family catalogue (family_id →
        :class:`PackageFamily`).  Shown whenever the footprint has body choices
        (two-pin catalogue bodies, or the generated ``dip-N`` / ``wdip-N`` /
        ``sil-N`` for multi-pin in-line parts) and a catalogue is available.
        The list is:

        * ``Default`` — fall back to the definition's default package option
          (or the inline package when neither default nor instance override
          resolves).
        * The variants of the **definition's default family** first.
        * The remaining offered families' variants, so the user can swap a
          DIP-16 between narrow / wide (or a resistor's body to a brick)
          without leaving the panel.
        """
        from protoboard.domain.components.package.generated_families import (
            offered_package_options,
        )

        self._body_variant_combo.blockSignals(True)
        self._body_variant_combo.clear()
        self._body_variant_addresses = []

        offered = (
            offered_package_options(defn, packages)
            if defn is not None and packages
            else []
        )
        show = len(offered) > 1
        self._body_variant_form_row_label.setVisible(show)
        self._body_variant_combo.setVisible(show)
        if not show or defn is None:
            self._body_variant_combo.blockSignals(False)
            return

        # Default entry first.
        self._body_variant_combo.addItem("Default (library)")
        self._body_variant_addresses.append(None)

        for option in offered:
            self._body_variant_combo.addItem(option.name)
            self._body_variant_addresses.append(option.ref)

        # Select the current value.
        if current_variant is None:
            self._body_variant_combo.setCurrentIndex(0)
        else:
            for i, addr in enumerate(self._body_variant_addresses):
                if addr == current_variant:
                    self._body_variant_combo.setCurrentIndex(i)
                    break
        self._body_variant_combo.blockSignals(False)

    @traced()
    def _on_package_variant_changed(self, index: int) -> None:
        if (
            self._current_id is None
            or index < 0
            or index >= len(self._body_variant_addresses)
        ):
            return
        self.package_variant_changed.emit(
            self._current_id,
            self._body_variant_addresses[index],
        )

    @traced()
    def _on_reset_label(self) -> None:
        self._label_x_spin.setValue(0.05)
        self._label_y_spin.setValue(0.05)

    @traced()
    def _populate_appearance_fields(self, appearance: Appearance | None) -> None:
        """Write *appearance* into the style fields (empty field = no override)."""
        self._shown_appearance = appearance
        color = appearance.color if appearance is not None else None
        self._style_color_edit.setText(color or "")
        radii = appearance.corner_radius_mm if appearance is not None else None
        self._style_radius_edit.setText(
            " ".join(f"{v:g}" for v in radii) if radii is not None else ""
        )

    @traced()
    def _collect_appearance(self) -> tuple[bool, Appearance | None]:
        """``(valid, appearance)`` from the style fields.

        Empty fields mean "no override" → ``(True, None)``.  Validation is the
        domain's (``parse_style``); a bad colour / radius yields
        ``(False, None)`` and the caller must not emit.
        """
        parts: list[str] = []
        color = self._style_color_edit.text().strip()
        radius = self._style_radius_edit.text().strip()
        if color:
            parts.append(f"color: {color}")
        if radius:
            parts.append(f"corner-radius: {radius}")
        if not parts:
            return True, None
        try:
            return True, parse_style("; ".join(parts), ctx="properties panel")
        except ValueError:
            return False, None

    @traced()
    def _on_apply(self) -> None:
        if self._wire_pin_grp.isVisible() and self._session is not None:
            command = SetWirePinPropertiesCommand(
                self._wire_pin_point.currentData(),
                self._wire_pin_type.currentText(),
                self._wire_pin_auto.isChecked(),
            )
            if not self._session.edit_controller.execute_command(command):
                self._wire_pin_error.setText(
                    "Cannot change type: a terminal requires a plated-through pad "
                    "free of other objects."
                )
            return
        if self._current_id is None:
            return
        rotation = self._rotation_combo.currentIndex() * 90
        self.component_changed.emit(
            self._current_id,
            self._refdes_edit.text(),
            self._value_edit.text(),
            self._tolerance_edit.text(),
            rotation,
            self._label_x_spin.value(),
            self._label_y_spin.value(),
        )
        if self._pin_bend_widgets or self._pin_offset_spins:
            self.pin_offsets_changed.emit(
                self._current_id,
                self._collect_pin_offsets(),
            )
        valid, new_appearance = self._collect_appearance()
        if valid and new_appearance != self._shown_appearance:
            self._shown_appearance = new_appearance
            self.appearance_changed.emit(self._current_id, new_appearance)


# ---------------------------------------------------------------------------
# Bend widgets — inline controls for PinBendSpec
# ---------------------------------------------------------------------------


class _BendWidget(QWidget):
    """Abstract base for bend-spec controls."""

    value_changed = Signal()

    @traced()
    def current_value(self) -> Vector:
        raise NotImplementedError


class _FreeBendWidget(_BendWidget):
    """Read-only display for a free-range (2D) PinBendSpec.

    The actual offset is set interactively via Ctrl+R drag on the canvas.
    This widget just shows the current (dx, dy) and the allowed reach range.
    """

    @traced()
    def __init__(
        self, spec: PinBendSpec, current: Vector, parent: object = None
    ) -> None:
        super().__init__(parent)  # type: ignore[arg-type]
        self._spec = spec
        self._current = current
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(2)
        self._val_label = QLabel(self._fmt(current))
        self._val_label.setStyleSheet("font-family: monospace;")
        reach_label = QLabel(f"reach: {spec.min_reach:g}–{spec.max_reach:g} cells")
        reach_label.setStyleSheet("color: #888; font-size: 10px;")
        hint = QLabel("Edit: Ctrl+R on board")
        hint.setStyleSheet("color: #666; font-size: 10px;")
        layout.addWidget(self._val_label)
        layout.addWidget(reach_label)
        layout.addWidget(hint)

    @traced()
    def set_current(self, pt: Vector) -> None:
        self._current = pt
        self._val_label.setText(self._fmt(pt))

    @traced()
    def current_value(self) -> Vector:
        return self._current

    @staticmethod
    @traced()
    def _fmt(pt: Vector) -> str:
        import math as _math

        d = _math.hypot(pt.dx, pt.dy)
        return f"dx={pt.dx:g}  dy={pt.dy:g}  |d|={d:.2f}"
