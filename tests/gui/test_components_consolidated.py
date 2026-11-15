"""Consolidated component browsing and placement regression tests."""

import uuid

import pytest
from PySide6.QtCore import Qt
from PySide6.QtWidgets import QTreeWidgetItemIterator

from protoboard.domain.components.instance import ComponentInstance
from protoboard.domain.schematic.net import Net, PinRef
from protoboard.gui.panels.components_panel import ComponentsPanel


@pytest.fixture
def browser(qtbot, session):
    instances = [
        ComponentInstance(
            id=uuid.uuid4(), definition_ref=definition, refdes=refdes, value=value
        )
        for definition, refdes, value in (
            ("R", "R1", "10k"),
            ("R", "R2", "22k"),
            ("C", "C1", "1u"),
        )
    ]
    session.instances.update((inst.id, inst) for inst in instances)
    for name, pins in (
        ("A", {PinRef(instances[0].id, 1), PinRef(instances[0].id, 2)}),
        ("B", {PinRef(instances[0].id, 3), PinRef(instances[1].id, 1)}),
    ):
        net = Net(id=uuid.uuid4(), name=name, pins=pins)
        session.schematic.nets[net.id] = net
    panel = ComponentsPanel()
    qtbot.addWidget(panel)
    panel.refresh(session)
    panel.show()
    return panel, session, instances


def leaves(panel):
    result = []
    iterator = QTreeWidgetItemIterator(panel._tree)
    while (item := iterator.value()) is not None:
        if panel._item_uuid(item) is not None:
            result.append(item)
        iterator += 1
    return result


@pytest.mark.parametrize("mode,count", [(0, 3), (1, 3), (2, 4)])
def test_grouping_and_filtering(browser, mode, count):
    panel, _, _ = browser
    panel._mode_combo.setCurrentIndex(mode)
    assert len(leaves(panel)) == count
    panel._search.setText("22k")
    assert [item.text(0) for item in leaves(panel)] == ["R2"]
    if mode:
        assert all(
            panel._tree.topLevelItem(i).childCount()
            for i in range(panel._tree.topLevelItemCount())
        )


def test_net_groups_include_unassigned_and_deduplicate_pins(browser):
    panel, _, _ = browser
    panel._mode_combo.setCurrentIndex(2)
    assert [panel._tree.topLevelItem(i).text(0) for i in range(3)] == [
        "(no net)",
        "A",
        "B",
    ]
    assert sorted(item.text(0) for item in leaves(panel)) == ["C1", "R1", "R1", "R2"]


def test_net_occurrence_refresh_and_echo_are_stable(browser):
    panel, session, instances = browser
    panel._mode_combo.setCurrentIndex(2)
    clicked = next(
        item
        for item in leaves(panel)
        if item.text(0) == "R1" and item.parent().parent().text(0) == "B"
    )
    panel.instance_selected.connect(
        lambda cid: session.notify_selection(frozenset({cid}), frozenset(), None)
    )
    panel._tree.setCurrentItem(clicked)
    panel._tree.topLevelItem(1).setExpanded(False)
    panel.refresh(session)
    assert panel._tree.currentItem().parent().parent().text(0) == "B"
    assert panel._item_uuid(panel._tree.currentItem()) == instances[0].id
    assert not panel._tree.topLevelItem(1).isExpanded()
    assert panel._place_btn.isEnabled()


def test_switch_grouping_preserves_multiple_selected_components(browser):
    panel, _, instances = browser
    for inst in instances[:2]:
        panel._find_item(str(inst.id)).setSelected(True)
    panel._mode_combo.setCurrentIndex(1)
    assert {panel._item_uuid(item) for item in panel._tree.selectedItems()} == {
        inst.id for inst in instances[:2]
    }
    panel.refresh(panel._session)
    assert len(panel._tree.selectedItems()) == 2


def test_duplicate_occurrences_place_only_once(browser):
    panel, _, instances = browser
    panel._mode_combo.setCurrentIndex(2)
    selected = [item for item in leaves(panel) if item.text(0) == "R1"]
    for item in selected:
        item.setSelected(True)
    emitted = []
    panel.auto_place_selected_requested.connect(emitted.append)
    panel._on_auto_place_selected()
    assert emitted == [[instances[0].id]]
    assert panel._place_btn.isEnabled()
    manual = []
    panel.place_requested.connect(manual.append)
    panel._on_place_btn()
    assert manual == [instances[0].id]


def test_group_rows_cannot_request_placement(browser):
    panel, _, _ = browser
    panel._mode_combo.setCurrentIndex(1)
    group = panel._tree.topLevelItem(0)
    assert not group.flags() & Qt.ItemFlag.ItemIsSelectable
    emitted = []
    panel.place_requested.connect(emitted.append)
    panel._on_double_click(group, 0)
    assert not emitted


@pytest.mark.parametrize(
    "query,expected", [("r1", ["R1", "R1"]), ("1U", ["C1"]), ("C", ["C1"])]
)
def test_net_mode_filters_refdes_value_and_definition(browser, query, expected):
    panel, _, _ = browser
    panel._mode_combo.setCurrentIndex(2)
    panel._search.setText(query)
    assert sorted(item.text(0) for item in leaves(panel)) == expected
    panel._search.clear()
    assert len(leaves(panel)) == 4


def test_net_changes_refresh_groups_and_keep_surviving_selection(browser):
    panel, session, instances = browser
    panel._mode_combo.setCurrentIndex(2)
    selected = next(
        item
        for item in leaves(panel)
        if item.text(0) == "R1" and item.parent().parent().text(0) == "B"
    )
    panel._tree.setCurrentItem(selected)
    net = next(net for net in session.schematic.nets.values() if net.name == "B")
    net.name = "Renamed"
    net.pins.add(PinRef(instances[2].id, 1))
    panel.refresh(session)
    assert panel._tree.currentItem().parent().parent().text(0) == "Renamed"
    assert panel._tree.selectedItems() == [panel._tree.currentItem()]
    assert all(
        item.text(0) != "(no net)"
        for item in [
            panel._tree.topLevelItem(i) for i in range(panel._tree.topLevelItemCount())
        ]
    )
    assert {panel._item_uuid(item) for item in leaves(panel)} == {
        inst.id for inst in instances
    }
