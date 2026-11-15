"""Focused panel commands use the same layered maps as board tools."""

from PySide6.QtCore import QEvent, Qt
from PySide6.QtGui import QAction, QKeyEvent
from PySide6.QtWidgets import QDialog, QLineEdit, QVBoxLayout, QWidget

from protoboard.gui.keymap import KeyMap
from protoboard.gui.panel_commands import PanelCommandHost

ACTION = "test-panel.action.run"


def test_layered_dispatch_precedence_live_override_and_scope(qtbot):
    window = QWidget()
    qtbot.addWidget(window)
    layout = QVBoxLayout(window)
    panel = QWidget()
    layout.addWidget(panel)
    child_layout = QVBoxLayout(panel)
    edit = QLineEdit()
    child_layout.addWidget(edit)
    outside = QLineEdit()
    layout.addWidget(outside)
    calls = []
    base = KeyMap()
    host = PanelCommandHost(
        panel, {ACTION: "Alt+R"}, {ACTION: lambda: calls.append("panel")}, base
    )
    competing = QAction(window)
    competing.setShortcut("Alt+R")
    competing.triggered.connect(lambda: calls.append("window"))
    window.addAction(competing)
    window.show()
    window.activateWindow()
    edit.setFocus()
    qtbot.keyClick(edit, Qt.Key.Key_R, Qt.KeyboardModifier.AltModifier)
    assert calls == ["panel"]
    base.set_override(ACTION, "Ctrl+J|Ctrl+K")
    assert host.keymap.overrides_store is base.overrides_store
    qtbot.keyClick(edit, Qt.Key.Key_J, Qt.KeyboardModifier.ControlModifier)
    qtbot.keyClick(edit, Qt.Key.Key_K, Qt.KeyboardModifier.ControlModifier)
    assert calls == ["panel"] * 3
    outside.setFocus()
    qtbot.keyClick(outside, Qt.Key.Key_J, Qt.KeyboardModifier.ControlModifier)
    assert len(calls) == 3
    replacement = KeyMap()
    replacement.set_override(ACTION, "Ctrl+L")
    host.set_parent_keymap(replacement)
    assert host.keymap.resolve(ACTION) == "Ctrl+L"
    edit.setFocus()
    qtbot.keyClick(edit, Qt.Key.Key_L, Qt.KeyboardModifier.ControlModifier)
    assert len(calls) == 4


def test_disabled_repeat_gate_and_modal_observation(qtbot):
    panel = QWidget()
    qtbot.addWidget(panel)
    layout = QVBoxLayout(panel)
    edit = QLineEdit()
    layout.addWidget(edit)
    calls = []
    enabled = False
    observed = []
    host = PanelCommandHost(
        panel,
        {ACTION: "Return"},
        {ACTION: lambda: calls.append(1)},
        enabled=lambda action: enabled,
        accepts_event=lambda event: observed.append(event.type()) or True,
    )
    panel.show()
    edit.setFocus()
    qtbot.keyClick(edit, Qt.Key.Key_Return)
    assert calls == []
    enabled = True
    repeat = QKeyEvent(
        QEvent.Type.KeyPress,
        Qt.Key.Key_Return,
        Qt.KeyboardModifier.NoModifier,
        "",
        True,
    )
    host.eventFilter(edit, repeat)
    assert calls == []
    dialog = QDialog(panel)
    qtbot.addWidget(dialog)
    dialog.setModal(True)
    dialog.show()
    observed.clear()
    event = QKeyEvent(
        QEvent.Type.ShortcutOverride, Qt.Key.Key_Return, Qt.KeyboardModifier.NoModifier
    )
    assert not host.eventFilter(edit, event)
    assert observed == [QEvent.Type.ShortcutOverride]
    assert calls == []
    dialog.hide()
    observed.clear()
    host.accepts_event = lambda event: False
    qtbot.keyClick(edit, Qt.Key.Key_Return)
    assert calls == []


def test_nets_dispatch_uses_namespaced_map_not_action_shortcut(qtbot, monkeypatch):
    from protoboard.gui.panels.nets_editor_panel import NetsEditorPanel

    panel = NetsEditorPanel()
    qtbot.addWidget(panel)
    root = KeyMap()
    panel.set_parent_keymap(root)
    actions = {
        name: QAction(name, panel)
        for name in ("net_new", "net_rename", "net_delete", "net_set_color")
    }
    actions["net_new"].setShortcut("Alt+Z")
    panel.bind_panel_actions(actions)
    calls = []
    monkeypatch.setattr(panel, "_on_add_net", lambda: calls.append("add"))
    panel.show()
    panel.activateWindow()
    panel._net_tree.setFocus()
    qtbot.keyClick(panel._net_tree, Qt.Key.Key_Z, Qt.KeyboardModifier.AltModifier)
    assert calls == []
    qtbot.keyClick(panel._net_tree, Qt.Key.Key_A, Qt.KeyboardModifier.AltModifier)
    assert calls == ["add"]
    root.set_override("nets-panel.action.add_net", "Ctrl+N")
    qtbot.keyClick(panel._net_tree, Qt.Key.Key_N, Qt.KeyboardModifier.ControlModifier)
    assert calls == ["add", "add"]
    panel._on_autoroute_active(True)
    qtbot.keyClick(panel._net_tree, Qt.Key.Key_N, Qt.KeyboardModifier.ControlModifier)
    assert calls == ["add", "add"]
