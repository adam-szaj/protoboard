import uuid

import pytest
from PySide6.QtCore import Qt
from PySide6.QtWidgets import QApplication

from protoboard.gui.panels.properties_panel import PropertiesPanel


@pytest.mark.parametrize("field", ["_refdes_edit", "_rotation_combo", "_label_x_spin"])
@pytest.mark.parametrize("key", [Qt.Key.Key_Return, Qt.Key.Key_Enter])
def test_enter_applies_once(qtbot, field, key):
    panel = PropertiesPanel()
    qtbot.addWidget(panel)
    panel._current_id = uuid.uuid4()
    panel.show()
    panel.activateWindow()
    qtbot.waitExposed(panel)
    QApplication.processEvents()
    calls = []
    panel.component_changed.connect(lambda *args: calls.append(args))
    editor = getattr(panel, field)
    editor.setFocus()
    qtbot.keyClick(editor, key)
    assert len(calls) == 1


def test_tab_cycles_editors_skipping_readonly_and_geometry(qtbot):
    from types import SimpleNamespace

    from protoboard.domain.components.package.schema import FieldStatus

    panel = PropertiesPanel()
    qtbot.addWidget(panel)
    panel._add_param_row(
        SimpleNamespace(path="fixed", value=1, editable=False, status=FieldStatus.SET)
    )
    panel._add_param_row(
        SimpleNamespace(
            path="open", value=None, editable=True, status=FieldStatus.REQUIRED_EMPTY
        )
    )
    panel._params_grp.show()
    panel._geo_grp.show()
    panel.show()
    panel.activateWindow()
    qtbot.waitExposed(panel)
    QApplication.processEvents()
    fields = [
        panel._refdes_edit,
        panel._value_edit,
        panel._tolerance_edit,
        panel._rotation_combo,
        panel._label_x_spin,
        panel._label_y_spin,
        panel._style_color_edit,
        panel._style_radius_edit,
        panel._param_widgets["open"],
    ]
    fields[0].setFocus()
    for expected in fields[1:] + fields[:1]:
        qtbot.keyClick(QApplication.focusWidget(), Qt.Key.Key_Tab)
        focused = QApplication.focusWidget()
        assert focused is expected or expected.isAncestorOf(focused)
    qtbot.keyClick(QApplication.focusWidget(), Qt.Key.Key_Backtab)
    assert QApplication.focusWidget() is fields[-1]


def test_enter_commits_spinbox_text_and_overrides_window_shortcut(qtbot):
    from PySide6.QtGui import QKeySequence, QShortcut

    panel = PropertiesPanel()
    qtbot.addWidget(panel)
    panel._current_id = uuid.uuid4()
    panel.show()
    panel.activateWindow()
    qtbot.waitExposed(panel)
    QApplication.processEvents()
    calls, shortcuts = [], []
    panel.component_changed.connect(lambda *args: calls.append(args))
    shortcut = QShortcut(QKeySequence("Return"), panel)
    shortcut.activated.connect(lambda: shortcuts.append(True))
    spin = panel._label_x_spin
    spin.setKeyboardTracking(False)
    spin.setFocus()
    spin.lineEdit().selectAll()
    qtbot.keyClicks(spin.lineEdit(), "3.25")
    qtbot.keyClick(spin.lineEdit(), Qt.Key.Key_Return)
    assert len(calls) == 1
    assert calls[0][-2] == 3.25
    assert shortcuts == []


def test_enter_applies_from_dynamic_parameter(qtbot):
    from types import SimpleNamespace

    from protoboard.domain.components.package.schema import FieldStatus

    panel = PropertiesPanel()
    qtbot.addWidget(panel)
    panel._current_id = uuid.uuid4()
    panel._add_param_row(
        SimpleNamespace(
            path="open", value=None, editable=True, status=FieldStatus.REQUIRED_EMPTY
        )
    )
    panel._params_grp.show()
    panel.show()
    panel.activateWindow()
    qtbot.waitExposed(panel)
    QApplication.processEvents()
    panel._param_widgets["open"].setFocus()
    calls = []
    panel.component_changed.connect(lambda *args: calls.append(args))
    qtbot.keyClick(panel._param_widgets["open"], Qt.Key.Key_Return)
    assert len(calls) == 1


def test_enter_in_open_combo_selects_without_applying(qtbot):
    panel = PropertiesPanel()
    qtbot.addWidget(panel)
    panel._current_id = uuid.uuid4()
    panel.show()
    panel.activateWindow()
    qtbot.waitExposed(panel)
    QApplication.processEvents()
    calls = []
    panel.component_changed.connect(lambda *args: calls.append(args))
    combo = panel._rotation_combo
    combo.setFocus()
    combo.showPopup()
    combo.view().setCurrentIndex(combo.model().index(2, 0))
    qtbot.keyClick(combo.view(), Qt.Key.Key_Return)
    assert combo.currentIndex() == 2
    assert calls == []
    QApplication.processEvents()
    qtbot.keyClick(combo, Qt.Key.Key_Return)
    assert len(calls) == 1


def test_tab_includes_visible_body_variant_and_skips_disabled_fields(qtbot):
    panel = PropertiesPanel()
    qtbot.addWidget(panel)
    panel._body_variant_combo.addItems(["Default", "Other"])
    panel._body_variant_combo.show()
    panel._style_color_edit.setEnabled(False)
    panel.show()
    panel.activateWindow()
    qtbot.waitExposed(panel)
    QApplication.processEvents()
    panel._label_y_spin.setFocus()
    qtbot.keyClick(panel._label_y_spin, Qt.Key.Key_Tab)
    assert panel._body_variant_combo.hasFocus()
    qtbot.keyClick(panel._body_variant_combo, Qt.Key.Key_Tab)
    assert panel._style_radius_edit.hasFocus()


def test_apply_uses_shared_panel_host_and_parent_keymap(qtbot):
    from protoboard.gui.keymap import KeyMap
    from protoboard.gui.panel_commands import PanelCommandHost

    panel = PropertiesPanel()
    qtbot.addWidget(panel)
    panel._current_id = uuid.uuid4()
    root = KeyMap()
    panel.set_parent_keymap(root)
    assert isinstance(panel._command_host, PanelCommandHost)
    assert panel.keymap.overrides_store is root.overrides_store
    assert panel.key_actions() == {"properties-panel.action.apply": "Return|Enter"}
    root.set_override("properties-panel.action.apply", "Ctrl+Return")
    panel.show()
    panel.activateWindow()
    qtbot.waitExposed(panel)
    QApplication.processEvents()
    calls = []
    panel.component_changed.connect(lambda *args: calls.append(args))
    panel._value_edit.setFocus()
    qtbot.keyClick(panel._value_edit, Qt.Key.Key_Return)
    qtbot.keyClick(panel._value_edit, Qt.Key.Key_Enter)
    assert calls == []
    qtbot.keyClick(
        panel._value_edit, Qt.Key.Key_Return, Qt.KeyboardModifier.ControlModifier
    )
    assert len(calls) == 1
    qtbot.keyClicks(panel._value_edit, "two words")
    assert panel._value_edit.text() == "two words"
    assert len(calls) == 1


def test_apply_default_survives_parent_map_and_live_override(qtbot):
    from protoboard.gui.keymap import KeyMap

    panel = PropertiesPanel()
    qtbot.addWidget(panel)
    panel._current_id = uuid.uuid4()
    panel.set_parent_keymap(KeyMap())
    panel.show()
    panel.activateWindow()
    qtbot.waitExposed(panel)
    QApplication.processEvents()
    panel._refdes_edit.setFocus()
    calls = []
    panel.component_changed.connect(lambda *args: calls.append(args))
    qtbot.keyClick(panel._refdes_edit, Qt.Key.Key_Return)
    assert len(calls) == 1
    panel.keymap.set_override("properties-panel.action.apply", "Ctrl+Return")
    qtbot.keyClick(panel._refdes_edit, Qt.Key.Key_Return)
    assert len(calls) == 1
    qtbot.keyClick(
        panel._refdes_edit, Qt.Key.Key_Return, Qt.KeyboardModifier.ControlModifier
    )
    assert len(calls) == 2


def test_apply_tooltip_tracks_live_rebinding(qtbot):
    from protoboard.gui.keymap import KeyMap

    panel = PropertiesPanel()
    qtbot.addWidget(panel)
    assert "Return / Enter" in panel._apply_btn.toolTip()
    parent = KeyMap()
    parent.set_override("properties-panel.action.apply", "Ctrl+Return")
    panel.set_parent_keymap(parent)
    assert "Ctrl+Return" in panel._apply_btn.toolTip()
    panel.keymap.set_override("properties-panel.action.apply", "")
    panel.refresh_shortcut_ui()
    assert panel._apply_btn.toolTip() == "Apply component changes"
