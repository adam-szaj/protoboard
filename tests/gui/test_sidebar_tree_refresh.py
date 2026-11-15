"""Regression coverage for sidebar tree refresh and selection echoes."""

import uuid

import pytest
from PySide6.QtCore import Qt
from pytestqt.qtbot import QtBot

from protoboard.domain.components.instance import ComponentInstance
from protoboard.domain.layout.group import ComponentGroup
from protoboard.domain.schematic.net import Net, PinRef
from protoboard.gui.panels.components_panel import ComponentsPanel
from protoboard.gui.panels.groups_panel import GroupsPanel
from protoboard.gui.panels.netlist_panel import NetlistPanel
from protoboard.gui.session import EditorSession


@pytest.mark.parametrize("panel_type", [ComponentsPanel, NetlistPanel])
def test_component_refresh_preserves_current_selection(qtbot, session, panel_type):
    inst = ComponentInstance(
        id=uuid.uuid4(), definition_ref="R", refdes="R1", value="10k"
    )
    session.instances[inst.id] = inst
    panel = panel_type()
    qtbot.addWidget(panel)
    panel.refresh(session)
    item = panel._find_item(str(inst.id))
    panel._tree.setCurrentItem(item)
    emitted = []
    panel.instance_selected.connect(emitted.append)

    panel.refresh(session)

    assert panel._tree.currentItem() is not None
    assert panel._tree.currentItem().data(0, Qt.ItemDataRole.UserRole) == str(inst.id)
    assert len(panel._tree.selectedItems()) == 1
    assert not emitted
    if panel_type is ComponentsPanel:
        assert panel._place_btn.isEnabled()
        assert panel._auto_selected_btn.isEnabled()


def test_components_refresh_preserves_sort(qtbot: QtBot, session: EditorSession):
    panel = ComponentsPanel()
    qtbot.addWidget(panel)
    panel.refresh(session)
    panel._tree.sortByColumn(2, Qt.SortOrder.DescendingOrder)
    panel.refresh(session)
    assert panel._tree.sortColumn() == 2
    assert panel._tree.header().sortIndicatorOrder() == Qt.SortOrder.DescendingOrder


def test_groups_refresh_preserves_selected_group(qtbot, session):
    gid = uuid.uuid4()
    session.layout.groups[gid] = ComponentGroup(id=gid, name="Amplifier")
    panel = GroupsPanel()
    qtbot.addWidget(panel)
    panel.refresh(session)
    panel._tree.setCurrentItem(panel._tree.topLevelItem(0))
    panel.refresh(session)
    assert panel._selected_group_id() == gid
    assert panel._tree.currentItem().text(0) == "Amplifier"


def test_netlist_echo_keeps_clicked_occurrence(qtbot, session):
    inst = ComponentInstance(
        id=uuid.uuid4(), definition_ref="R", refdes="R1", value="10k"
    )
    session.instances[inst.id] = inst
    for pin, name in enumerate(("A", "B"), start=1):
        net = Net(id=uuid.uuid4(), name=name, pins={PinRef(inst.id, pin)})
        session.schematic.nets[net.id] = net
    panel = NetlistPanel()
    qtbot.addWidget(panel)
    panel._mode_combo.setCurrentIndex(1)
    panel.refresh(session)
    panel.show()
    clicked = panel._tree.topLevelItem(1).child(0).child(0)
    panel._tree.setCurrentItem(clicked)
    panel.instance_selected.connect(
        lambda cid: session.notify_selection(frozenset({cid}), frozenset(), None)
    )

    panel._on_item_clicked(clicked, 0)

    assert panel._tree.selectedItems() == [clicked]
    assert panel._tree.currentItem() is clicked


def test_components_echo_preserves_multiple_selected_rows(qtbot, session):
    panel = ComponentsPanel()
    qtbot.addWidget(panel)
    for refdes in ("R1", "R2"):
        inst = ComponentInstance(
            id=uuid.uuid4(), definition_ref="R", refdes=refdes, value="10k"
        )
        session.instances[inst.id] = inst
    panel.refresh(session)
    panel.show()
    panel._tree.topLevelItem(0).setSelected(True)
    panel.instance_selected.connect(
        lambda cid: session.notify_selection(frozenset({cid}), frozenset(), None)
    )
    panel._tree.topLevelItem(1).setSelected(True)
    assert len(panel._tree.selectedItems()) == 2
    panel.refresh(session)
    assert len(panel._tree.selectedItems()) == 2


def test_netlist_refresh_keeps_collapsed_branch_and_duplicate_occurrence(
    qtbot, session
):
    inst = ComponentInstance(
        id=uuid.uuid4(), definition_ref="R", refdes="R1", value="10k"
    )
    session.instances[inst.id] = inst
    for pin, name in enumerate(("A", "B"), start=1):
        net = Net(id=uuid.uuid4(), name=name, pins={PinRef(inst.id, pin)})
        session.schematic.nets[net.id] = net
    panel = NetlistPanel()
    qtbot.addWidget(panel)
    panel._mode_combo.setCurrentIndex(1)
    panel.refresh(session)
    panel._tree.topLevelItem(0).setExpanded(False)
    clicked = panel._tree.topLevelItem(1).child(0).child(0)
    panel._tree.setCurrentItem(clicked)
    panel.refresh(session)
    assert not panel._tree.topLevelItem(0).isExpanded()
    assert panel._tree.currentItem().parent().parent().text(0) == "B"
    assert panel._tree.selectedItems() == [panel._tree.currentItem()]


@pytest.mark.parametrize("refresh", ["library", "filter"])
def test_library_preserves_surviving_selected_component(qtbot, session, refresh):
    from PySide6.QtWidgets import QTreeWidgetItemIterator

    from protoboard.gui.panels.library_panel import LibraryPanel

    panel = LibraryPanel(session.library)
    qtbot.addWidget(panel)
    iterator = QTreeWidgetItemIterator(panel._tree)
    while (item := iterator.value()) is not None:
        if item.data(0, Qt.ItemDataRole.UserRole) == "R":
            panel._tree.setCurrentItem(item)
            break
        iterator += 1
    else:
        pytest.fail("Missing resistor definition")
    if refresh == "library":
        panel.set_library(session.library)
    else:
        panel._search.setText("R")
    assert panel._tree.currentItem() is not None
    assert panel._tree.currentItem().data(0, Qt.ItemDataRole.UserRole) == "R"
    assert panel._tree.selectedItems() == [panel._tree.currentItem()]
