"""Selection persistence in the net statistics panel."""

import uuid

from PySide6.QtCore import Qt

from protoboard.domain.schematic.net import Net
from protoboard.gui.panels.net_inspector_panel import NetInspectorPanel


def test_refresh_preserves_selected_net_and_current_row(qtbot, session):
    panel = NetInspectorPanel(None)
    qtbot.addWidget(panel)
    panel.show()
    nets = [Net(id=uuid.uuid4(), name=name, pins=set()) for name in ("A", "B")]
    session.schematic.nets.update({net.id: net for net in nets})
    panel.refresh(session)
    item = panel._find_item(str(nets[1].id))
    panel._tree.setCurrentItem(item)
    panel._find_item(str(nets[0].id)).setSelected(True)
    panel._tree.sortItems(0, Qt.SortOrder.DescendingOrder)
    panel.refresh(session)
    assert panel.selected_net_ids() == {net.id for net in nets}
    assert panel._tree.currentItem().data(0, Qt.ItemDataRole.UserRole) == str(
        nets[1].id
    )


def test_click_echo_preserves_multiple_selected_nets(qtbot, session):
    panel = NetInspectorPanel(None)
    qtbot.addWidget(panel)
    panel.show()
    nets = [Net(id=uuid.uuid4(), name=name, pins=set()) for name in ("A", "B")]
    session.schematic.nets.update({net.id: net for net in nets})
    panel.refresh(session)
    session.selection_requested.connect(session.selection_changed.emit)
    current = panel._find_item(str(nets[1].id))
    panel._tree.setCurrentItem(current)
    panel._find_item(str(nets[0].id)).setSelected(True)
    panel._on_item_clicked(current, 0)
    assert panel.selected_net_ids() == {net.id for net in nets}
    assert panel._tree.currentItem() is current
