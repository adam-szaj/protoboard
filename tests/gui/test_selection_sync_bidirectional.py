# SPDX-License-Identifier: MIT
"""Bidirectional selection sync — board ↔ side panels through the session hub.

The session is the single hub: panels subscribe to ``selection_changed``
themselves (board → panel) and ask the board to select via
``request_select_*`` → ``selection_requested`` (panel → board).  MainWindow no
longer fans selection out to panels nor relays panel clicks to the board.

These build a real ``MainWindow`` so every panel is constructed and self-wired,
then drive the session signals/methods directly (pytest-qt does not pump the
event loop between calls, but the slots run synchronously when invoked).
"""

from __future__ import annotations

import uuid
from pathlib import Path

import pytest
from PySide6.QtCore import Qt

from protoboard.controller.app_settings import AppSettings
from protoboard.domain.board.board import Board
from protoboard.domain.board.boxes import BoardGrid, PadAtom, SizePolicy
from protoboard.domain.board.pads import PadLayers
from protoboard.domain.components.definition import (
    ComponentDefinition,
    MetaPin,
    PackageOption,
)
from protoboard.domain.components.instance import ComponentInstance
from protoboard.domain.components.package import PackageFamily, PackageVariant
from protoboard.domain.components.package.loader import build_package
from protoboard.domain.layout.placement import ComponentPlacement
from protoboard.domain.schematic.net import Net, PinRef
from protoboard.geometry import Point
from protoboard.gui import keybindings as KB
from protoboard.gui.main_window import MainWindow
from protoboard.gui.session import EditorSession
from protoboard.gui.tools.gui_tools import SelectTool
from protoboard.services.library.loader import load_library

_LIBRARY_DIR = Path(__file__).parent.parent / "fixtures" / "library"


@pytest.fixture(autouse=True)
def _isolate_keybindings_file(tmp_path, monkeypatch):
    monkeypatch.setattr(KB, "_KEYBINDINGS_PATH", tmp_path / "keybindings.yaml")


def _make_perfboard(rows: int = 10, cols: int = 10) -> Board:
    grid = BoardGrid(
        width_policy=SizePolicy.HUG,
        height_policy=SizePolicy.HUG,
        cell=PadAtom(
            width_policy=SizePolicy.HUG,
            height_policy=SizePolicy.HUG,
            layers=PadLayers(top=True, bottom=True, plated_through=True),
        ),
        rows=rows,
        cols=cols,
        row_gap=0.0,
        col_gap=0.0,
    )
    return Board(root=grid)


@pytest.fixture()
def main_window(qtbot) -> MainWindow:
    library = load_library([_LIBRARY_DIR])
    session = EditorSession(board=_make_perfboard(), library=library)
    mw = MainWindow(session, AppSettings())
    qtbot.addWidget(mw)
    return mw


def _place(mw: MainWindow, x: float, y: float, refdes: str = "U1") -> ComponentInstance:
    """Add a 1-pin component directly (no PlaceTool drag loop)."""
    sess = mw._session
    if "D1" not in sess.components:
        package = build_package(
            {
                "shape": "prism",
                "dims": {"lx": 2.0, "ly": 2.0},
                "arrangement": "axial",
                "mount": "through_hole",
                "bend": 0,
                "leads": {
                    "direction": [[0, 0, -1]],
                    "body_offset": {"unit": 2.5, "value": []},
                    "board_offset": "default",
                },
            },
            "D1-package",
        )
        sess.package_families["D1-package"] = PackageFamily(
            family_id="D1-package",
            variants=(PackageVariant("std", "std", package),),
        )
        sess.components["D1"] = ComponentDefinition(
            name="D1",
            meta_pins=(MetaPin(("A",)),),
            package_options=(
                PackageOption(
                    name="D1",
                    ref="D1-package/std",
                    pin_map={1: (1,)},
                ),
            ),
        )
    inst = ComponentInstance.new(definition_ref="D1", refdes=refdes, value="")
    inst = inst.bind(sess.components["D1"], sess.package_families)
    sess.instances[inst.id] = inst
    sess.layout.placements[inst.id] = ComponentPlacement(
        component_id=inst.id,
        position=Point(x, y),
        rotation=0,
        side="top",
    )
    sess.invalidate_graph()
    mw._board_view.refresh()
    return inst


def _add_net_with_pin(
    mw: MainWindow, inst: ComponentInstance, name: str = "VCC"
) -> Net:
    sess = mw._session
    net = Net(id=uuid.uuid4(), name=name, pins=set())
    sess.schematic.nets[net.id] = net
    sess.schematic.add_pin_to_net(PinRef(component_id=inst.id, pin_number=1), net.id)
    sess.invalidate_graph()
    mw._refresh_nets_editor()
    return net


def _select_tool(mw: MainWindow) -> SelectTool:
    mw._tool_select()
    tool = mw._board_view.active_tool
    assert isinstance(tool, SelectTool)
    return tool


# ---------------------------------------------------------------------------
# board → panel  (session.notify_selection drives the panel subscriptions)
# ---------------------------------------------------------------------------


def test_component_selection_populates_component_panels(main_window) -> None:
    inst = _place(main_window, 2.5, 2.5)
    main_window._session.notify_selection(frozenset({inst.id}), frozenset(), None)

    assert main_window._props_panel._current_id == inst.id


def test_component_selection_lights_pin_rows(main_window, qtbot) -> None:
    """nets_editor subscribes to the session itself; a component broadcast on
    ``selection_changed`` selects its Component-Pin rows.

    Driven through a freestanding panel bound to the same session (so isVisible()
    can be made true headless — a panel nested in an unshown MainWindow never
    becomes visible).  This exercises the real subscription: refresh() connects
    selection_changed, and the emit lands in sync_selection.
    """
    from protoboard.gui.panels.nets_editor_panel import NetsEditorPanel

    inst = _place(main_window, 2.5, 2.5)
    panel = NetsEditorPanel()
    qtbot.addWidget(panel)
    panel.refresh(main_window._session)  # subscribes to selection_changed
    panel.show()
    qtbot.waitExposed(panel)

    main_window._session.notify_selection(frozenset({inst.id}), frozenset(), None)

    selected = panel._pin_tree.selectedItems()
    assert selected, "the component's pin row should be selected"
    raw = selected[0].data(0, Qt.ItemDataRole.UserRole)
    assert str(inst.id) in str(raw)


def test_net_selection_selects_inspector_row(main_window, qtbot) -> None:
    from protoboard.gui.panels.net_inspector_panel import NetInspectorPanel

    inst = _place(main_window, 2.5, 2.5)
    net = _add_net_with_pin(main_window, inst)
    inspector = NetInspectorPanel(main_window._board_view)
    qtbot.addWidget(inspector)
    inspector.refresh(main_window._session)  # subscribes to selection_changed
    inspector.show()
    qtbot.waitExposed(inspector)

    main_window._session.notify_selection(frozenset(), frozenset(), net.id)

    selected = inspector._tree.selectedItems()
    assert selected, "inspector should select the net's row (its cost column shown)"


# ---------------------------------------------------------------------------
# panel → board  (request_select_* → selection_requested → SelectTool)
# ---------------------------------------------------------------------------


def test_request_select_component_drives_board(main_window) -> None:
    inst = _place(main_window, 2.5, 2.5)
    tool = _select_tool(main_window)

    main_window._session.request_select_component(inst.id)

    assert tool._selected_by_kind("component") == {inst.id}


def test_request_select_net_selects_components_and_wires(main_window) -> None:
    inst = _place(main_window, 2.5, 2.5)
    net = _add_net_with_pin(main_window, inst)
    tool = _select_tool(main_window)

    main_window._session.request_select_net(net.id)

    # The net's pin belongs to inst, so the whole-net request selects inst.
    assert inst.id in tool._selected_by_kind("component")


def test_request_select_pin_focuses_component_and_net(main_window) -> None:
    inst = _place(main_window, 2.5, 2.5)
    _add_net_with_pin(main_window, inst)
    tool = _select_tool(main_window)

    main_window._session.request_select_pin(inst.id, 1)

    assert inst.id in tool._selected_by_kind("component")
    # The pin's net is lit as the selection's net context.
    assert tool._primary_net_id() is not None


def test_panel_instance_signal_drives_board(main_window) -> None:
    """The Components panel's ``instance_selected`` signal selects on the board
    (now relayed through the session hub, not a direct board_view call)."""
    inst = _place(main_window, 2.5, 2.5)
    tool = _select_tool(main_window)

    main_window._components_panel.instance_selected.emit(inst.id)

    assert tool._selected_by_kind("component") == {inst.id}


# ---------------------------------------------------------------------------
# Re-entrancy — one request must not spin selection_changed forever
# ---------------------------------------------------------------------------


def test_board_view_resubscribes_after_session_swap(main_window) -> None:
    """A panel→board request on the NEW session drives the board; the OLD
    session no longer does (board_view re-binds selection_requested in
    set_session).  Guards the "selection sync silently dies after open" trap."""
    library = load_library([_LIBRARY_DIR])
    old_session = main_window._session
    new_session = EditorSession(board=_make_perfboard(), library=library)
    # Swap the board_view onto the new session (what _open_project does).
    main_window._board_view.set_session(new_session)
    main_window._session = new_session
    inst = _place(main_window, 2.5, 2.5)
    tool = _select_tool(main_window)

    # The new session drives the board.
    new_session.request_select_component(inst.id)
    assert tool._selected_by_kind("component") == {inst.id}

    # The old session is detached — its request must not touch this board_view.
    tool.clear_selection()
    old_session.request_select_component(inst.id)
    assert tool._selected_by_kind("component") == set()


def test_request_does_not_loop(main_window) -> None:
    inst = _place(main_window, 2.5, 2.5)
    _select_tool(main_window)
    count = {"n": 0}
    main_window._session.selection_changed.connect(
        lambda *_: count.__setitem__("n", count["n"] + 1)
    )

    main_window._session.request_select_component(inst.id)

    # One request settles in a bounded number of broadcasts — the panels'
    # _syncing guards break the click → sync → click cycle.
    assert 1 <= count["n"] <= 3


def _place_two_net_resistor(window):
    session = window._session
    instance = ComponentInstance.new("R", "R_MULTI", "1k").bind(
        session.components["R"], session.package_families
    )
    session.instances[instance.id] = instance
    session.layout.placements[instance.id] = ComponentPlacement(
        instance.id, Point(3.5, 3.5), 0, "top"
    )
    nets = []
    for pin in (1, 2):
        net = Net(id=uuid.uuid4(), name=f"Net{pin}", pins={PinRef(instance.id, pin)})
        session.schematic.nets[net.id] = net
        nets.append(net)
    session.invalidate_graph()
    window._board_view.refresh()
    return instance, nets


@pytest.mark.parametrize("pin", [1, 2])
@pytest.mark.parametrize("request_kind", ["net", "pin"])
def test_requested_net_is_preserved_through_selection_echo(
    main_window, pin, request_kind
):
    instance, nets = _place_two_net_resistor(main_window)
    tool = _select_tool(main_window)
    session = main_window._session
    received = []
    session.selection_changed.connect(lambda comps, wires, net: received.append(net))
    expected = nets[pin - 1].id
    if request_kind == "net":
        session.request_select_net(expected)
    else:
        session.request_select_pin(instance.id, pin)
    assert received == [expected]
    assert tool._primary_net_id() == expected
    assert tool.context_net_id == expected
    assert session.highlight_stack.active().net_id == expected
    # A later repaint/selection notification must not infer another component net.
    tool.refresh_highlight()
    tool._notify_selection()
    assert received == [expected, expected]


def test_empty_net_selection_keeps_requested_net_context(main_window):
    net = Net(id=uuid.uuid4(), name="Empty", pins=set())
    main_window._session.schematic.nets[net.id] = net
    tool = _select_tool(main_window)
    received = []
    main_window._session.selection_changed.connect(
        lambda comps, wires, net: received.append(net)
    )
    main_window._session.request_select_net(net.id)
    assert received == [net.id]
    assert tool._primary_net_id() == net.id


def test_component_selection_does_not_choose_arbitrary_net(main_window):
    instance, nets = _place_two_net_resistor(main_window)
    tool = _select_tool(main_window)
    main_window._session.request_select_net(nets[1].id)
    tool.select_primary(instance.id)
    assert tool._primary_net_id() is None
    assert tool.context_net_id is None
    tool.clear_selection()
    assert tool._primary_net_id() is None


@pytest.mark.parametrize("panel_name", ["nets"])
@pytest.mark.parametrize("net_index", [0, 1])
def test_real_net_row_click_and_delayed_refresh_keep_same_row(
    main_window, qtbot, panel_name, net_index
):
    from PySide6.QtWidgets import QTabWidget

    _, nets = _place_two_net_resistor(main_window)
    main_window._refresh_panels()
    panel = main_window._nets_editor_panel
    for tabs in main_window.findChildren(QTabWidget):
        if tabs.indexOf(panel) >= 0:
            tabs.setCurrentWidget(panel)
    main_window.resize(1400, 1000)
    main_window.show()
    qtbot.waitExposed(main_window)
    tree = panel._net_tree if panel_name == "nets" else panel._tree
    expected = str(nets[net_index].id)
    item = next(
        tree.topLevelItem(i)
        for i in range(tree.topLevelItemCount())
        if tree.topLevelItem(i).data(0, Qt.ItemDataRole.UserRole) == expected
    )
    tree.scrollToItem(item)
    qtbot.mouseClick(
        tree.viewport(),
        Qt.MouseButton.LeftButton,
        pos=tree.visualItemRect(item).center(),
    )
    assert tree.currentItem().data(0, Qt.ItemDataRole.UserRole) == expected
    assert [row.data(0, Qt.ItemDataRole.UserRole) for row in tree.selectedItems()] == [
        expected
    ]
    main_window._panels_timer.arm()
    qtbot.waitUntil(lambda: not main_window._panels_timer.is_active(), timeout=2000)
    assert tree.currentItem().data(0, Qt.ItemDataRole.UserRole) == expected
    assert [row.data(0, Qt.ItemDataRole.UserRole) for row in tree.selectedItems()] == [
        expected
    ]


@pytest.mark.parametrize("panel_attr", ["_components_panel"])
def test_component_panel_requests_follow_replaced_session(main_window, panel_attr):
    old_session = main_window._session
    new_session = EditorSession(board=_make_perfboard(), library=old_session.library)
    main_window._board_view.set_session(new_session)
    main_window._session = new_session
    instance = _place(main_window, 2.5, 2.5)
    tool = _select_tool(main_window)
    old_requests = []
    old_session.selection_requested.connect(lambda *args: old_requests.append(args))
    getattr(main_window, panel_attr).instance_selected.emit(instance.id)
    assert tool.selected_component_ids == {instance.id}
    assert old_requests == []


@pytest.mark.parametrize(
    "panel_attr",
    [
        "_components_panel",
        "_nets_editor_panel",
        "_props_panel",
    ],
)
def test_old_session_cannot_resynchronize_panel(main_window, monkeypatch, panel_attr):
    old_session = main_window._session
    new_session = EditorSession(board=_make_perfboard(), library=old_session.library)
    panel = getattr(main_window, panel_attr)
    received = []
    if panel_attr == "_props_panel":
        panel.set_session(new_session)
        monkeypatch.setattr(panel, "clear_component", lambda: received.append("clear"))
    else:
        panel.refresh(new_session)
        monkeypatch.setattr(
            panel, "sync_selection", lambda *args: received.append(args)
        )
    old_session.notify_selection(frozenset(), frozenset(), None)
    assert received == []
    new_session.notify_selection(frozenset(), frozenset(), None)
    assert len(received) == 1


def test_wire_click_selection_after_opening_another_project(
    main_window, qtbot, tmp_path, monkeypatch
):
    from PySide6.QtCore import SIGNAL, QPointF

    import protoboard.services.persistence.project_yaml as project_yaml
    from protoboard.domain.layout.layout import Layout
    from protoboard.domain.layout.wire import Wire
    from protoboard.domain.schematic.schematic import Schematic
    from protoboard.services.persistence.project_yaml import save_project

    monkeypatch.setattr(
        project_yaml, "_library_for_migration", project_yaml._library_for_migration
    )
    monkeypatch.setattr(EditorSession, "start_recording", lambda self: None)
    monkeypatch.setattr(
        "protoboard.gui.main_window.recent_projects.add", lambda path: None
    )
    monkeypatch.setattr(main_window, "_check_unsaved_changes", lambda *args: True)
    main_window.resize(1400, 950)
    main_window.show()
    qtbot.waitExposed(main_window)
    for project_index in range(2):
        path = tmp_path / f"project-{project_index}"
        layout = Layout()
        wire = Wire(
            id=uuid.uuid4(),
            path=[Point(x + 0.5, 4.5) for x in range(9)],
            insulated=True,
            side="top",
        )
        layout.ensure_wire_knots(wire)
        layout.add_wire(wire)
        save_project(path, _make_perfboard(), layout, Schematic(nets={}))
        previous = main_window._session
        watched = tmp_path / f"old-{project_index}.net"
        watched.write_text("old netlist")
        main_window._watch_net_file(watched)
        main_window._open_recent_path(path)
        assert main_window._watched_net_path is None
        assert main_window._kicad_watcher.files() == []
        main_window._on_kicad_net_changed(str(watched))
        signal_names = {
            "layout_changed",
            "drc_changed",
            "dirty_changed",
            "selection_changed",
            "selection_requested",
            "highlight_mode_changed",
            "routing_net_changed",
            "autoroute_active_changed",
            "active_tool_changed",
        }
        for index in range(previous.metaObject().methodCount()):
            method = previous.metaObject().method(index)
            if bytes(method.name()).decode() in signal_names:
                signature = bytes(method.methodSignature()).decode()
                assert previous.receivers(SIGNAL(signature)) == 0, signature
        assert previous.gui_highlight_stack.receivers(SIGNAL("changed()")) == 0
        label = main_window._hl_mode_widget._btn.text()
        previous.highlight_mode_changed.emit("stale")
        previous.autoroute_active_changed.emit(True)
        assert main_window._hl_mode_widget._btn.text() == label
        assert main_window._actions[KB.ACTION_DELETE].isEnabled()
        qtbot.wait(50)
        view = main_window._board_view
        tool = view.active_tool
        assert tool._hit_tester()._hit_wire(4.5, 4.5) == wire.id
        position = view.mapFromScene(QPointF(4.5, 4.5))
        qtbot.mouseMove(view.viewport(), position)
        qtbot.mouseClick(view.viewport(), Qt.MouseButton.LeftButton, pos=position)
        assert tool._selected_by_kind("wire") == {wire.id}
        assert wire.id in view.highlight._wire_select_overlays
        main_window._session.mark_clean()


def test_autoroute_from_closed_project_cannot_modify_new_session(
    main_window, qtbot, tmp_path, monkeypatch
):
    from PySide6.QtCore import QThread, Signal

    import protoboard.gui.workers.autoroute_worker as worker_module
    import protoboard.services.persistence.project_yaml as project_yaml
    from protoboard.domain.layout.layout import Layout
    from protoboard.domain.schematic.schematic import Schematic

    class Worker(QThread):
        finished = Signal(object)
        error = Signal(str)
        progress = Signal(int, str, int)
        optimize_progress = Signal(int, int)
        simplify_progress = Signal(int, int, int)

        def __init__(self, **kwargs):
            super().__init__()
            self.cancelled = False

        def start(self):
            pass

        def cancel(self):
            self.cancelled = True

    monkeypatch.setattr(worker_module, "AutorouteWorker", Worker)
    monkeypatch.setattr(
        project_yaml, "_library_for_migration", project_yaml._library_for_migration
    )
    monkeypatch.setattr(EditorSession, "start_recording", lambda self: None)
    monkeypatch.setattr(
        "protoboard.gui.main_window.recent_projects.add", lambda path: None
    )
    monkeypatch.setattr(main_window, "_check_unsaved_changes", lambda *args: True)
    applied = []
    monkeypatch.setattr(main_window, "_on_autoroute_done", applied.append)
    previous = main_window._session
    main_window._autoroute_with_net_ids(None, dialog_mode="skip")
    worker = main_window._autoroute_worker
    assert previous.autoroute_active
    path = tmp_path / "replacement"
    project_yaml.save_project(path, _make_perfboard(), Layout(), Schematic(nets={}))
    main_window._open_recent_path(path)
    assert worker.cancelled
    current = main_window._session
    current.set_autoroute_active(True)
    worker.finished.emit(object())
    assert applied == []
    assert not previous.autoroute_active
    assert current.autoroute_active
    current.set_autoroute_active(False)
