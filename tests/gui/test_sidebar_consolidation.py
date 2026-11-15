"""Public sidebar layout, configurable local net shortcuts and routing scope."""

import uuid

import pytest
from PySide6.QtCore import Qt
from PySide6.QtWidgets import QTabWidget

from protoboard.controller.app_settings import AppSettings
from protoboard.domain.schematic.net import Net
from protoboard.gui import keybindings as KB
from protoboard.gui.main_window import MainWindow


@pytest.fixture
def window(qtbot, session, monkeypatch, tmp_path):
    monkeypatch.setattr(KB, "_KEYBINDINGS_PATH", tmp_path / "keys.yaml")
    from protoboard import paths

    monkeypatch.setattr(paths, "KEYBINDINGS_V2_FILE", tmp_path / "keybindings_v2.yaml")
    monkeypatch.setattr(paths, "CONFIG_DIR", tmp_path)
    result = MainWindow(session, AppSettings())
    qtbot.addWidget(result)
    result.resize(1500, 1000)
    result.show()
    qtbot.waitExposed(result)
    return result


def _show_tab(window, panel):
    tabs = next(t for t in window.findChildren(QTabWidget) if t.indexOf(panel) >= 0)
    tabs.setCurrentWidget(panel)
    return tabs


def test_left_sidebar_has_four_consolidated_tabs(window):
    tabs = _show_tab(window, window._nets_editor_panel)
    assert [tabs.tabText(i) for i in range(tabs.count())] == [
        "Library",
        "Groups",
        "Nets",
        "Components",
    ]


def test_properties_and_drc_are_separate_tabs(window):
    tabs = _show_tab(window, window._props_panel)
    assert tabs.indexOf(window._drc_panel) >= 0
    assert tabs.tabText(tabs.indexOf(window._props_panel)) == "Properties"
    assert tabs.tabText(tabs.indexOf(window._drc_panel)) == "DRC"
    assert not window._props_panel.findChildren(type(window._drc_panel))


@pytest.mark.parametrize(
    "action_id,key,handler",
    [
        (KB.ACTION_NET_NEW, Qt.Key.Key_A, "_on_add_net"),
        (KB.ACTION_NET_RENAME, Qt.Key.Key_R, "_on_rename_net"),
        (KB.ACTION_NET_DELETE, Qt.Key.Key_D, "_on_delete_net"),
        (KB.ACTION_NET_SET_COLOR, Qt.Key.Key_C, "_on_set_color"),
    ],
)
def test_net_shortcuts_are_panel_local(
    window, qtbot, monkeypatch, action_id, key, handler
):
    panel = window._nets_editor_panel
    _show_tab(window, panel)
    calls = []
    monkeypatch.setattr(panel, handler, lambda: calls.append(action_id))
    panel._net_tree.setFocus()
    qtbot.keyClick(panel._net_tree, key, Qt.KeyboardModifier.AltModifier)
    assert calls == [action_id]
    window._board_view.setFocus()
    qtbot.keyClick(window._board_view, key, Qt.KeyboardModifier.AltModifier)
    assert calls == [action_id]


def test_net_shortcut_rebinding_is_live(window, qtbot, monkeypatch):
    panel = window._nets_editor_panel
    _show_tab(window, panel)
    calls = []
    monkeypatch.setattr(panel, "_on_add_net", lambda: calls.append("add"))
    panel.keymap.set_override("nets-panel.action.add_net", "Ctrl+Alt+N")
    window._apply_all_keybindings()
    panel._net_tree.setFocus()
    qtbot.keyClick(
        panel._net_tree,
        Qt.Key.Key_N,
        Qt.KeyboardModifier.ControlModifier | Qt.KeyboardModifier.AltModifier,
    )
    assert calls == ["add"]
    assert "Ctrl+Alt+N" in panel._btn_add_net.toolTip()


def test_visible_net_selection_controls_autoroute(window, monkeypatch):
    panel = window._nets_editor_panel
    _show_tab(window, panel)
    nets = [Net(id=uuid.uuid4(), name=name, pins=set()) for name in ("A", "B")]
    window._session.schematic.nets.update({n.id: n for n in nets})
    panel.refresh(window._session)
    panel._net_tree.setCurrentItem(panel._net_tree.topLevelItem(1))
    requests = []
    monkeypatch.setattr(
        window, "_autoroute_with_net_ids", lambda ids, **kwargs: requests.append(ids)
    )
    window._autoroute()
    assert requests == [{nets[1].id}]


def test_panel_maps_are_editable_in_same_preferences_system(window, qtbot):
    from protoboard.gui.dialogs.preferences_dialog import _ShortcutsPage

    page = _ShortcutsPage(
        window._keybindings,
        keymap=window._board_view.tools.base_keymap,
        keymap_panels=(window._nets_editor_panel.keymap, window._props_panel.keymap),
    )
    qtbot.addWidget(page)
    tabs = page.findChild(QTabWidget)
    labels = [tabs.tabText(i) for i in range(tabs.count())]
    assert "Nets Panel" in labels and "Properties Panel" in labels
    assert KB.ACTION_NET_NEW not in page._app_tab._seq_widgets
    apply_id = "properties-panel.action.apply"
    tab = next(tab for tab in page._km_tabs if apply_id in tab._edits)
    assert tab._edits[apply_id].isEnabled()
    tab._edits[apply_id].setText("Ctrl+Return")
    page.apply()
    window._apply_all_keybindings()
    assert window._props_panel.keymap.resolve(apply_id) == "Ctrl+Return"
    assert "Ctrl+Return" in window._props_panel._apply_btn.toolTip()


def test_panel_override_roundtrips_through_shared_tool_override_store(window):
    from protoboard.gui.keymap import KeyMap

    keymap = window._nets_editor_panel.keymap
    command_id = "nets-panel.action.add_net"
    keymap.set_override(command_id, "Ctrl+Alt+N")
    window._board_view.tools.base_keymap.save_overrides()
    restored = KeyMap()
    restored.load_overrides()
    assert restored.resolve(command_id) == "Ctrl+Alt+N"
    assert (
        keymap.overrides_store is window._board_view.tools.base_keymap.overrides_store
    )


def test_existing_legacy_net_shortcut_is_migrated(window):
    window._keybindings.set(KB.ACTION_NET_NEW, "Ctrl+Alt+N")
    window._configure_panel_keymaps()
    assert (
        window._nets_editor_panel.keymap.resolve("nets-panel.action.add_net")
        == "Ctrl+Alt+N"
    )
    assert window._actions[KB.ACTION_NET_NEW].shortcut().toString() == "Ctrl+Alt+N"


def test_focused_panel_context_does_not_deactivate_canvas_tool(
    window, qtbot, monkeypatch
):
    window._tool_route()
    tool = window._board_view.active_tool
    panel = window._nets_editor_panel
    _show_tab(window, panel)
    calls = []
    monkeypatch.setattr(panel, "_on_add_net", lambda: calls.append("add"))
    panel._net_tree.setFocus()
    qtbot.keyClick(panel._net_tree, Qt.Key.Key_A, Qt.KeyboardModifier.AltModifier)
    assert calls == ["add"]
    assert window._board_view.active_tool is tool
    window._board_view.setFocus()
    assert window._board_view.active_tool is tool


def test_panel_binding_alternatives_update_tooltip_and_dispatch(
    window, qtbot, monkeypatch
):
    panel = window._nets_editor_panel
    _show_tab(window, panel)
    calls = []
    monkeypatch.setattr(panel, "_on_add_net", lambda: calls.append("add"))
    panel.keymap.set_override("nets-panel.action.add_net", "Ctrl+J|Ctrl+K")
    window._apply_all_keybindings()
    assert "Ctrl+J" in panel._btn_add_net.toolTip()
    assert "Ctrl+K" in panel._btn_add_net.toolTip()
    panel._net_tree.setFocus()
    qtbot.keyClick(panel._net_tree, Qt.Key.Key_J, Qt.KeyboardModifier.ControlModifier)
    qtbot.keyClick(panel._net_tree, Qt.Key.Key_K, Qt.KeyboardModifier.ControlModifier)
    assert calls == ["add", "add"]


def test_properties_enter_applies_to_selected_component(window, qtbot):
    from protoboard.domain.components.instance import ComponentInstance
    from protoboard.domain.layout.placement import ComponentPlacement
    from protoboard.geometry import Point

    session = window._session
    instance = ComponentInstance.new("R", "R1", "1k").bind(
        session.components["R"], session.package_families
    )
    session.instances[instance.id] = instance
    session.layout.placements[instance.id] = ComponentPlacement(
        instance.id, Point(1.5, 1.5), 0, "top"
    )
    window._board_view.refresh()
    session.request_select_component(instance.id)
    panel = window._props_panel
    _show_tab(window, panel)
    panel._value_edit.setText("2k")
    panel._value_edit.setFocus()
    try:
        qtbot.keyClick(panel._value_edit, Qt.Key.Key_Return)
        assert session.instances[instance.id].value == "2k"
        assert panel._value_edit.hasFocus()
    finally:
        session.mark_clean()
