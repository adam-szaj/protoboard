# SPDX-License-Identifier: MIT
"""ComponentsPanel — list of all component instances imported from a netlist.

Shows every ComponentInstance in the session with:
  - RefDes (e.g. R1, U3)
  - Placement status  ✓ placed / ✗ not yet on board
  - Value  (e.g. 10k, LM358)
  - Definition ref / footprint  (e.g. R_0603_1608Metric)

Double-clicking an unplaced row emits ``place_requested(uuid.UUID)`` so that
MainWindow can activate PlaceTool for that specific instance.
Clicking any row emits ``instance_selected(uuid.UUID)`` for board highlight.

"Place selected" / "Place all" buttons emit ``auto_place_selected_requested``
/ ``auto_place_all_requested`` with a list of UUIDs for auto-placement.

Flat, symbol, and net grouping share the same filtering and placement actions.
Search box filters by RefDes, value, or definition_ref.
Sort columns by clicking the header.
"""

from __future__ import annotations

import uuid
from typing import TYPE_CHECKING

from PySide6.QtCore import QItemSelectionModel, QSignalBlocker, Qt, Signal
from PySide6.QtGui import QBrush, QColor
from PySide6.QtWidgets import (
    QAbstractItemView,
    QComboBox,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPushButton,
    QSizePolicy,
    QTreeWidget,
    QTreeWidgetItem,
    QTreeWidgetItemIterator,
    QVBoxLayout,
    QWidget,
)

from protoboard.gui.panels.tree_panel_mixin import TreePanelMixin
from protoboard.gui.panels.tree_state import preserve_tree_state

if TYPE_CHECKING:
    from protoboard.domain.components.instance import ComponentInstance

_PLACED_COLOR = QColor("#1A8C1A")  # green
_UNPLACED_COLOR = QColor("#AAAAAA")  # grey
_PLACED_MARK = "✓"
_UNPLACED_MARK = "✗"

# Column indices
_COL_REFDES = 0
_COL_STATUS = 1
_COL_VALUE = 2
_COL_FOOTPRINT = 3

_HEADERS = ["RefDes", "", "Value", "Footprint / Definition"]


class ComponentsPanel(TreePanelMixin, QWidget):
    """Panel listing all netlist-imported component instances."""

    instance_selected = Signal(uuid.UUID)
    place_requested = Signal(uuid.UUID)
    auto_place_selected_requested = Signal(list)  # list[uuid.UUID]
    auto_place_all_requested = Signal(list)  # list[uuid.UUID]

    def __init__(self, parent: object = None) -> None:
        super().__init__(parent)  # type: ignore[arg-type]
        layout = QVBoxLayout(self)
        layout.setContentsMargins(4, 4, 4, 4)
        layout.setSpacing(4)

        # Header row: title + counters
        hdr = QHBoxLayout()
        self._title = QLabel("Components")
        self._title.setSizePolicy(
            QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed
        )
        hdr.addWidget(self._title)
        layout.addLayout(hdr)

        self._mode_combo = QComboBox()
        self._mode_combo.addItems(
            ["Flat (by RefDes)", "Symbol → Instances", "Net → Symbol → Instances"]
        )
        layout.addWidget(self._mode_combo)

        # Search bar
        self._search = QLineEdit()
        self._search.setPlaceholderText("Filter by RefDes / value / footprint…")
        self._search.setClearButtonEnabled(True)
        layout.addWidget(self._search)

        # Tree — extended selection so "Place selected" works for multiple rows
        self._tree = QTreeWidget()
        self._tree.setHeaderLabels(_HEADERS)
        self._tree.setColumnWidth(_COL_REFDES, 180)
        self._tree.setColumnWidth(_COL_STATUS, 22)
        self._tree.setColumnWidth(_COL_VALUE, 70)
        self._tree.setAlternatingRowColors(True)
        self._tree.setSortingEnabled(True)
        self._tree.sortByColumn(_COL_REFDES, Qt.SortOrder.AscendingOrder)
        self._tree.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
        layout.addWidget(self._tree)

        # Manual single-place button
        self._place_btn = QPushButton("Place on board")
        self._place_btn.setEnabled(False)
        self._place_btn.setToolTip(
            "Activate PlaceTool for the selected component (click to position)"
        )
        layout.addWidget(self._place_btn)

        # Auto-place buttons
        auto_row = QHBoxLayout()
        self._auto_selected_btn = QPushButton("Place selected")
        self._auto_selected_btn.setEnabled(False)
        self._auto_selected_btn.setToolTip(
            "Auto-place all selected unplaced components"
        )
        self._auto_all_btn = QPushButton("Place all")
        self._auto_all_btn.setEnabled(False)
        self._auto_all_btn.setToolTip(
            "Auto-place every unplaced component in the project"
        )
        auto_row.addWidget(self._auto_selected_btn)
        auto_row.addWidget(self._auto_all_btn)
        layout.addLayout(auto_row)

        self._mode_combo.currentIndexChanged.connect(self._on_mode_changed)
        self._search.textChanged.connect(self._on_filter)
        self._tree.itemSelectionChanged.connect(self._on_selection_changed)
        self._tree.itemDoubleClicked.connect(self._on_double_click)
        self._place_btn.clicked.connect(self._on_place_btn)
        self._auto_selected_btn.clicked.connect(self._on_auto_place_selected)
        self._auto_all_btn.clicked.connect(self._on_auto_place_all)

    # ------------------------------------------------------------------
    # Public
    # ------------------------------------------------------------------

    # ------------------------------------------------------------------
    # Internal
    # ------------------------------------------------------------------

    def _rebuild(self) -> None:
        with preserve_tree_state(self._tree):
            self._rebuild_rows()
        self._update_selection_buttons()

    def _rebuild_rows(self) -> None:
        self._tree.setSortingEnabled(False)
        self._tree.clear()
        session = self._session
        if session is None:
            self._title.setText("Components")
            self._auto_all_btn.setEnabled(False)
            return

        placed_ids = set(session.layout.placements.keys())
        total = len(session.instances)
        placed = sum(1 for iid in session.instances if iid in placed_ids)
        unplaced_count = total - placed

        self._title.setText(f"Components  ({placed}/{total} placed)")
        self._auto_all_btn.setEnabled(unplaced_count > 0)

        filt = self._search.text().strip().lower()

        groups: dict[tuple[str, ...], QTreeWidgetItem] = {}
        mode = self._mode_combo.currentIndex()
        net_names: dict[uuid.UUID, list[tuple[str, str]]] = {}
        for net in sorted(session.schematic.nets.values(), key=lambda n: n.name):
            for component_id in {ref.component_id for ref in net.pins}:
                net_names.setdefault(component_id, []).append((str(net.id), net.name))

        for inst in sorted(session.instances.values(), key=lambda i: i.refdes):
            fp = inst.definition_ref
            if filt and not (
                filt in inst.refdes.lower()
                or filt in inst.value.lower()
                or filt in fp.lower()
            ):
                continue

            if mode == 0:
                self._tree.addTopLevelItem(self._make_instance_item(inst))
                continue
            if mode == 1:
                definition = session.components.get(fp)
                category = definition.component_class if definition is not None else ""
                label = f"{fp}  [{category}]" if category else fp
                parents = [self._group(groups, (fp,), label)]
            else:
                parents = []
                for net_id, name in net_names.get(inst.id, [("no-net", "(no net)")]):
                    net_item = self._group(groups, (net_id,), name)
                    parents.append(self._group(groups, (net_id, fp), fp, net_item))
            for parent in parents:
                parent.addChild(self._make_instance_item(inst))

        if mode == 1:
            for group in groups.values():
                group.setText(0, f"{group.text(0)}  ({group.childCount()})")
        self._tree.expandAll()
        self._tree.setSortingEnabled(True)

    def _group(
        self,
        groups: dict[tuple[str, ...], QTreeWidgetItem],
        key: tuple[str, ...],
        label: str,
        parent: QTreeWidgetItem | None = None,
    ) -> QTreeWidgetItem:
        if key not in groups:
            item = QTreeWidgetItem([label, "", "", ""])
            item.setFlags(item.flags() & ~Qt.ItemFlag.ItemIsSelectable)
            item.setData(0, Qt.ItemDataRole.UserRole, "group:" + "/".join(key))
            if parent is None:
                self._tree.addTopLevelItem(item)
            else:
                parent.addChild(item)
            groups[key] = item
        return groups[key]

    def _make_instance_item(self, inst: ComponentInstance) -> QTreeWidgetItem:
        assert self._session is not None
        placed = inst.id in self._session.layout.placements
        mark = _PLACED_MARK if placed else _UNPLACED_MARK
        color = _PLACED_COLOR if placed else _UNPLACED_COLOR
        item = QTreeWidgetItem([inst.refdes, mark, inst.value, inst.definition_ref])
        item.setTextAlignment(_COL_STATUS, Qt.AlignmentFlag.AlignCenter)
        for col in range(4):
            item.setForeground(col, QBrush(color))
        item.setData(_COL_REFDES, Qt.ItemDataRole.UserRole, str(inst.id))
        item.setData(_COL_STATUS, Qt.ItemDataRole.UserRole, placed)
        return item

    def _on_mode_changed(self) -> None:
        selected = {self._item_uuid(item) for item in self._tree.selectedItems()}
        current = self._tree.currentItem()
        current_id = self._item_uuid(current) if current is not None else None
        with QSignalBlocker(self._tree):
            self._rebuild()
            iterator = QTreeWidgetItemIterator(self._tree)
            restored: set[uuid.UUID] = set()
            while (item := iterator.value()) is not None:
                uid = self._item_uuid(item)
                if uid is not None and uid in selected and uid not in restored:
                    item.setSelected(True)
                    restored.add(uid)
                    if uid == current_id:
                        self._tree.setCurrentItem(
                            item, 0, QItemSelectionModel.SelectionFlag.NoUpdate
                        )
                iterator += 1
        self._update_selection_buttons()

    def _on_filter(self) -> None:
        self._rebuild()

    def _on_selection_changed(self) -> None:
        if self._syncing:
            return
        self._update_selection_buttons()
        items = self._tree.selectedItems()
        if not items:
            return

        # Keep the clicked occurrence as the active board highlight.
        current = self._tree.currentItem()
        active = current if current is not None and current.isSelected() else items[0]
        comp_id = self._item_uuid(active)
        if comp_id is not None:
            self._syncing = True
            try:
                self.instance_selected.emit(comp_id)
            finally:
                self._syncing = False

    def _update_selection_buttons(self) -> None:
        ids = self._selected_unplaced_ids()
        self._place_btn.setEnabled(len(ids) == 1)
        self._auto_selected_btn.setEnabled(bool(ids))

    def _selected_unplaced_ids(self) -> list[uuid.UUID]:
        ids: list[uuid.UUID] = []
        for item in self._tree.selectedItems():
            uid = self._item_uuid(item)
            if (
                uid is not None
                and not item.data(_COL_STATUS, Qt.ItemDataRole.UserRole)
                and uid not in ids
            ):
                ids.append(uid)
        return ids

    def _on_double_click(self, item: QTreeWidgetItem, _column: int) -> None:
        is_placed: bool = item.data(_COL_STATUS, Qt.ItemDataRole.UserRole) or False
        if is_placed:
            return
        comp_id = self._item_uuid(item)
        if comp_id is not None:
            self.place_requested.emit(comp_id)

    def _on_place_btn(self) -> None:
        ids = self._selected_unplaced_ids()
        if len(ids) == 1:
            self.place_requested.emit(ids[0])

    def _on_auto_place_selected(self) -> None:
        ids = self._selected_unplaced_ids()
        if ids:
            self.auto_place_selected_requested.emit(ids)

    def _on_auto_place_all(self) -> None:
        if self._session is None:
            return
        placed_ids = set(self._session.layout.placements.keys())
        ids = [
            inst.id
            for inst in self._session.instances.values()
            if inst.id not in placed_ids
        ]
        if ids:
            self.auto_place_all_requested.emit(ids)

    @staticmethod
    def _item_uuid(item: QTreeWidgetItem) -> uuid.UUID | None:
        raw = item.data(_COL_REFDES, Qt.ItemDataRole.UserRole)
        if isinstance(raw, str):
            try:
                return uuid.UUID(raw)
            except ValueError:
                pass
        return None
