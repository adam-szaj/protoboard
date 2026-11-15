# SPDX-License-Identifier: MIT
"""Delay joint reduction until a complete compound mutation has finished."""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager
from contextvars import ContextVar
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from protoboard.domain.board.board import Board
    from protoboard.domain.layout.layout import Layout
    from protoboard.domain.layout.wire import Wire
    from protoboard.domain.layout.wire_utils import CollapseRecord

_pending: ContextVar[list[tuple[list[Wire], Layout, Board]] | None] = ContextVar(
    "pending_joint_reductions", default=None
)


def defer_joint_reduction(removed: list[Wire], layout: Layout, board: Board) -> bool:
    pending = _pending.get()
    if pending is None:
        return False
    pending.append((removed, layout, board))
    return True


@contextmanager
def joint_reduction_batch() -> Iterator[list[tuple[Layout, CollapseRecord]]]:
    """Nested macros share a queue; only the outer successful macro reduces."""
    records: list[tuple[Layout, CollapseRecord]] = []
    if _pending.get() is not None:
        yield records
        return
    pending: list[tuple[list[Wire], Layout, Board]] = []
    token = _pending.set(pending)
    try:
        yield records
    finally:
        _pending.reset(token)
    # Reached only on success. Failed macros already restored their children.
    from protoboard.domain.layout.wire_utils import (
        collapse_removed_wire_joints,
        restore_collapse,
    )

    try:
        for removed, layout, board in pending:
            records.extend(
                (layout, record)
                for record in collapse_removed_wire_joints(
                    removed, layout=layout, board=board
                )
            )
    except Exception:
        for layout, record in reversed(records):
            restore_collapse(layout, record)
        records.clear()
        raise
