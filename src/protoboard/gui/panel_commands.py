# SPDX-License-Identifier: MIT
"""Layered symbolic command dispatch for the focused sidebar panel."""

from __future__ import annotations

from collections.abc import Callable, Mapping

from PySide6.QtCore import QEvent, QObject
from PySide6.QtGui import QKeyEvent
from PySide6.QtWidgets import QApplication, QWidget

from protoboard.gui.keymap import AbstractKeyMap, KeyMap


class PanelCommandHost(QObject):
    """Claim panel keys before window shortcuts and dispatch each command once.

    The optional ``enabled(action_id)`` gates claims and execution. ``accepts_event``
    may observe popup gestures before dispatch is blocked by modal/popup state.
    Only commands declared by this panel are dispatched; parent maps supply
    shared overrides and inherited defaults, never canvas command handlers.
    """

    def __init__(
        self,
        panel: QWidget,
        key_actions: Mapping[str, str | None],
        command_table: Mapping[str, Callable[[], object]],
        parent_keymap: AbstractKeyMap | None = None,
        enabled: Callable[[str], bool] | None = None,
        accepts_event: Callable[[QKeyEvent], bool] | None = None,
    ) -> None:
        super().__init__(panel)
        self._panel = panel
        self._key_actions = dict(key_actions)
        self._commands = dict(command_table)
        self._enabled = enabled
        self.accepts_event = accepts_event
        self.set_parent_keymap(parent_keymap)
        app = QApplication.instance()
        if app is not None:
            app.installEventFilter(self)

    def set_parent_keymap(self, parent: AbstractKeyMap | None) -> None:
        """Rebuild this panel's layer, sharing the supplied live override store."""
        self.keymap = KeyMap.layer_over(parent if parent is not None else KeyMap())
        self.keymap.register_tool_actions(self._key_actions)

    def eventFilter(self, watched: QObject, event: QEvent) -> bool:
        if (
            event.type() not in (QEvent.Type.ShortcutOverride, QEvent.Type.KeyPress)
            or not isinstance(event, QKeyEvent)
            or not isinstance(watched, QWidget)
            or (watched is not self._panel and not self._panel.isAncestorOf(watched))
        ):
            return super().eventFilter(watched, event)
        # Let a panel remember a combo popup's Return even though the popup
        # prevents command dispatch. Its propagated Return must not apply edits.
        if self.accepts_event is not None and not self.accepts_event(event):
            return False
        if (
            watched.window() is not self._panel.window()
            or QApplication.activeModalWidget() is not None
            or QApplication.activePopupWidget() is not None
            or not self._panel.isVisible()
        ):
            return False
        for action_id in self.keymap.lookup(event.key(), event.modifiers()):
            command = self._commands.get(action_id)
            if (
                action_id in self._key_actions
                and command is not None
                and (self._enabled is None or self._enabled(action_id))
            ):
                event.accept()
                if event.type() == QEvent.Type.KeyPress and not event.isAutoRepeat():
                    command()
                return True
        return super().eventFilter(watched, event)
