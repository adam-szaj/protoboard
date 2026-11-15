"""Consolidated net metrics and routing-cost details."""

import uuid

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QGroupBox

from protoboard.domain.schematic.net import Net
from protoboard.gui.panels.nets_editor_panel import NetsEditorPanel
from protoboard.gui.panels.performance_panel import PerformancePanel


def test_metrics_are_optional_and_numeric(qtbot, session):
    panel = NetsEditorPanel()
    qtbot.addWidget(panel)
    panel.show()
    for name in ("A", "B"):
        net = Net(id=uuid.uuid4(), name=name, pins=set())
        session.schematic.nets[net.id] = net
    panel.refresh(session)
    assert panel._net_tree.columnCount() == 9
    assert panel._net_tree.isColumnHidden(4)
    panel.set_metrics_visible(True)
    assert not panel._net_tree.isColumnHidden(4)
    assert panel._net_tree.isSortingEnabled()
    panel._net_tree.topLevelItem(0).setSelected(True)
    panel._net_tree.topLevelItem(1).setSelected(True)
    expected = set(session.schematic.nets)
    panel.net_selected.connect(
        lambda nid: session.selection_changed.emit(frozenset(), frozenset(), nid)
    )
    panel._on_net_item_clicked(panel._net_tree.topLevelItem(1), 0)
    assert panel.selected_net_ids() == expected
    panel.refresh(session)
    assert panel.selected_net_ids() == expected
    panel._net_tree.sortItems(1, Qt.SortOrder.AscendingOrder)


def test_cost_details_move_out_of_performance(qtbot, session):
    nets = NetsEditorPanel()
    perf = PerformancePanel(session)
    qtbot.addWidget(nets)
    qtbot.addWidget(perf)
    nets.refresh(session)
    assert nets.cost_details._session is session
    assert not any(g.title() == "Cost breakdown" for g in perf.findChildren(QGroupBox))
    details = nets.cost_details
    assert [
        details._scope_sel.text(),
        details._scope_net.text(),
        details._scope_all.text(),
    ] == ["Selection", "Net", "All"]
    details._scope_all.setChecked(True)
    assert details._wires_for_current_scope() == ([], "All wires")


def test_bound_actions_tooltips_and_autoroute_gate(qtbot, session):
    from PySide6.QtGui import QAction

    panel = NetsEditorPanel()
    qtbot.addWidget(panel)
    panel.show()
    panel.refresh(session)
    actions = {
        key: QAction(key, panel)
        for key in ("net_new", "net_rename", "net_delete", "net_set_color")
    }
    actions["net_new"].setToolTip("New net (Alt+A)")
    panel.bind_panel_actions(actions)
    assert panel._btn_add_net.toolTip() == "New net (Alt+A)"
    actions["net_new"].setToolTip("New net (Alt+N)")
    assert panel._btn_add_net.toolTip() == "New net (Alt+N)"
    panel._on_autoroute_active(True)
    assert not actions["net_new"].isEnabled()
    assert not actions["net_delete"].isEnabled()
    assert actions["net_rename"].isEnabled()
    assert actions["net_set_color"].isEnabled()
    panel._on_autoroute_active(False)
    assert actions["net_new"].isEnabled()


def test_cost_scope_and_numeric_metrics(qtbot, session, monkeypatch):
    from protoboard.domain.layout.wire import Wire
    from protoboard.geometry import Point

    panel = NetsEditorPanel()
    qtbot.addWidget(panel)
    panel.show()
    nets = [Net(id=uuid.uuid4(), name=name, pins=set()) for name in ("Long", "Short")]
    session.schematic.nets.update({net.id: net for net in nets})
    wires = [
        Wire(id=uuid.uuid4(), path=[Point(0.5, 0.5), Point(length + 0.5, 0.5)])
        for length in (10, 2)
    ]
    session.layout.wires.extend(wires)
    monkeypatch.setattr(
        session,
        "cached_wire_net_map",
        lambda: {wire.id: net.id for wire, net in zip(wires, nets)},
    )
    panel.refresh(session)
    panel.set_metrics_visible(True)
    panel._net_tree.sortItems(5, Qt.SortOrder.AscendingOrder)
    assert panel._net_tree.topLevelItem(0).text(0) == "Short"
    details = panel.cost_details
    details._on_selection_changed(frozenset(), frozenset({wires[0].id}), nets[0].id)
    assert details._wires_for_current_scope()[0] == [wires[0]]
    details._scope_net.setChecked(True)
    assert details._wires_for_current_scope() == ([wires[0]], "Net 'Long'")
    details._scope_all.setChecked(True)
    assert details._wires_for_current_scope()[0] == wires
    panel.show()
    panel._details_tabs.setCurrentWidget(details)
    details._refresh_cost()
    assert "2 wires" in details._cost_summary.text()
    assert details._cost_table.rowCount() > 0


def test_hidden_panel_defers_expensive_metrics_until_shown(qtbot, session, monkeypatch):
    import protoboard.gui.panels.nets_editor_panel as module

    panel = NetsEditorPanel()
    qtbot.addWidget(panel)
    calls = []
    monkeypatch.setattr(
        module, "net_metric_rows", lambda session: calls.append(1) or []
    )
    panel.refresh(session)
    panel.set_metrics_visible(True)
    assert calls == []
    panel.show()
    assert calls
    panel.hide()
    calls.clear()
    panel.refresh(session)
    assert calls == []
    panel.show()
    assert calls
