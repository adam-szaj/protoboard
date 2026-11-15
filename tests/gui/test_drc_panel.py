from PySide6.QtCore import Qt

from protoboard.controller.ports.drc import DRCIssue
from protoboard.gui.panels.drc_panel import DRCPanel


def test_click_toggle_row_identity_and_refresh(qtbot):
    panel = DRCPanel()
    qtbot.addWidget(panel)
    panel.show()
    issues = [DRCIssue("error", "SAME", "Same text", [], []) for _ in range(2)]
    chosen, focus = [], []
    panel.drc_issue_clicked.connect(chosen.append)
    panel.board_focus_requested.connect(lambda: focus.append(True))
    panel.update_issues(issues)
    for row in (0, 1, 1, 0):
        item = panel._drc_list.item(row)
        qtbot.mouseClick(
            panel._drc_list.viewport(),
            Qt.MouseButton.LeftButton,
            pos=panel._drc_list.visualItemRect(item).center(),
        )
    assert chosen == [issues[0], issues[1], None, issues[0]]
    assert len(focus) == 4
    panel.update_issues([])
    assert chosen[-1] is None
    assert panel._active_drc_row == -1
    assert len(focus) == 4
    item = panel._drc_list.item(0)
    qtbot.mouseClick(
        panel._drc_list.viewport(),
        Qt.MouseButton.LeftButton,
        pos=panel._drc_list.visualItemRect(item).center(),
    )
    assert len(focus) == 4


def test_clear_highlight_is_idempotent(qtbot):
    panel = DRCPanel()
    qtbot.addWidget(panel)
    chosen = []
    panel.drc_issue_clicked.connect(chosen.append)
    panel.clear_drc_highlight()
    assert chosen == []
    issue = DRCIssue("warning", "TEST", "Example", [], [])
    panel.update_issues([issue])
    panel._on_drc_item_clicked(panel._drc_list.item(0))
    panel.clear_drc_highlight()
    panel.clear_drc_highlight()
    assert chosen == [issue, None]
