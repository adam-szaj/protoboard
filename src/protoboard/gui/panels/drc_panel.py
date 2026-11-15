# SPDX-License-Identifier: MIT
"""DRC issue list and transient issue inspection."""

from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QColor
from PySide6.QtWidgets import QListWidget, QListWidgetItem, QVBoxLayout, QWidget

from protoboard.controller.ports.drc import DRCIssue
from protoboard.instrumentation.debug_trace import traced

_SEVERITY_COLORS = {
    "error": QColor("#CC2222"),
    "warning": QColor("#CC8800"),
    "info": QColor("#2255AA"),
}


class DRCPanel(QWidget):
    """List DRC issues and request board inspection on user clicks."""

    drc_issue_clicked = Signal(object)
    board_focus_requested = Signal()

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(4, 4, 4, 4)
        self._drc_list = QListWidget()
        self._drc_list.setToolTip(
            "Click an issue to highlight the affected nets / wires / "
            "components and centre the view on the problem.  Click again "
            "to clear the highlight."
        )
        self._drc_list.itemClicked.connect(self._on_drc_item_clicked)
        # Tracks which issue (by row index) is currently "active" so a
        # second click on the same row toggles the highlight off.
        self._active_drc_row: int = -1
        layout.addWidget(self._drc_list)

    @traced()
    def update_issues(self, issues: list[DRCIssue]) -> None:
        # Refreshing the list invalidates any previously selected row;
        # tell the listener to clear its highlight so we don't leave a
        # stale entry on the HighlightStack.
        self.clear_drc_highlight()
        self._drc_list.clear()
        if not issues:
            item = QListWidgetItem("✓ No issues")
            item.setForeground(QColor("#228822"))
            self._drc_list.addItem(item)
            return
        for issue in issues:
            item = QListWidgetItem(f"[{issue.code}] {issue.message}")
            item.setForeground(_SEVERITY_COLORS.get(issue.severity, QColor()))
            # Stash the issue on the item so click handlers can recover
            # affected_nets / affected_wires / affected_components without
            # re-indexing.
            item.setData(Qt.ItemDataRole.UserRole, issue)
            self._drc_list.addItem(item)

    def clear_drc_highlight(self) -> None:
        """End DRC inspection and make the same row selectable again."""
        if self._active_drc_row < 0:
            return
        self._active_drc_row = -1
        self._drc_list.clearSelection()
        self.drc_issue_clicked.emit(None)

    @traced()
    def _on_drc_item_clicked(self, item: QListWidgetItem) -> None:
        """Toggle highlight for the clicked DRC issue.

        First click on a row → emit ``drc_issue_clicked(issue)``; second
        click on the same row → emit ``drc_issue_clicked(None)`` (the
        listener treats None as "clear my transient highlight").
        """
        issue = item.data(Qt.ItemDataRole.UserRole)
        if not isinstance(issue, DRCIssue):
            return  # the "✓ No issues" sentinel item
        clicked_row = self._drc_list.row(item)
        if clicked_row == self._active_drc_row:
            self.clear_drc_highlight()
        else:
            self._active_drc_row = clicked_row
            self.drc_issue_clicked.emit(issue)
        self.board_focus_requested.emit()
