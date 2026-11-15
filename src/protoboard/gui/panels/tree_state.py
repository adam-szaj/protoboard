# SPDX-License-Identifier: MIT
"""Preserve local tree navigation while its rows are rebuilt."""

from collections.abc import Callable, Iterator
from contextlib import contextmanager

from PySide6.QtCore import QItemSelectionModel, QSignalBlocker, Qt
from PySide6.QtWidgets import QTreeWidget, QTreeWidgetItem, QTreeWidgetItemIterator


def _rows(tree: QTreeWidget) -> Iterator[QTreeWidgetItem]:
    iterator = QTreeWidgetItemIterator(tree)
    while (item := iterator.value()) is not None:
        yield item
        iterator += 1


def _key(item: QTreeWidgetItem) -> tuple[str, ...]:
    parts = []
    row: QTreeWidgetItem | None = item
    while row is not None:
        parts.append(str(row.data(0, Qt.ItemDataRole.UserRole) or row.text(0)))
        row = row.parent()
    return tuple(reversed(parts))


@contextmanager
def preserve_tree_state(
    tree: QTreeWidget,
    key_for: Callable[[QTreeWidgetItem], tuple[str, ...]] = _key,
) -> Iterator[None]:
    """Restore surviving rows by identity without emitting user selection signals."""
    selected = {key_for(item) for item in tree.selectedItems()}
    current = tree.currentItem()
    current_key = key_for(current) if current is not None else None
    expanded = {key_for(item) for item in _rows(tree) if item.isExpanded()}
    previous = {key_for(item) for item in _rows(tree)}
    scroll = tree.verticalScrollBar().value()
    with QSignalBlocker(tree):
        yield
        for item in _rows(tree):
            key = key_for(item)
            if key in previous:
                item.setExpanded(key in expanded)
            if key == current_key:
                tree.setCurrentItem(item, 0, QItemSelectionModel.SelectionFlag.NoUpdate)
            item.setSelected(key in selected)
        tree.verticalScrollBar().setValue(scroll)
