# SPDX-License-Identifier: MIT
"""Per-kind prism renderers — the declared body looks, as registry entries.

These replace the old ``_KIND_SILHOUETTE`` table in ``prism_silhouette.py``:
each procedural package ``kind`` (see ``domain/components/package/kind.py``)
registers a renderer whose ``_silhouette`` returns the *declared* look, so a
``dip_switch`` draws a slider bank instead of a DIP notch. A kind with no
registered renderer falls back to the base
:class:`~protoboard.services.rendering.packages.prism.PrismRenderer` (the column
guess) — rendering never blocks on an unknown kind.
"""

from __future__ import annotations

from dataclasses import replace

from PySide6.QtGui import QTransform
from PySide6.QtWidgets import QGraphicsItem

from protoboard.domain.components.package.generators.dip import dip_body_dims_mm
from protoboard.domain.components.package.shapes import (
    Prism as _PkgPrism,
)
from protoboard.domain.components.package.shapes import (
    local_size_holes_or_none,
)
from protoboard.domain.components.value_text import body_print_text
from protoboard.geometry import Point, Size3D
from protoboard.services.rendering.packages.base import register_renderer
from protoboard.services.rendering.packages.body_label import make_body_label
from protoboard.services.rendering.packages.canvas import BodyCanvas
from protoboard.services.rendering.packages.prism import PrismRenderer
from protoboard.services.rendering.prism_silhouette import (
    PrismSilhouette,
    SilSilhouette,
    dip_silhouette,
)
from protoboard.services.rendering.text_contrast import best_ink


@register_renderer(kind=("dip_ic", "wdip_ic"))
class DipIcRenderer(PrismRenderer):
    """DIP IC (narrow / wide): the notched dual-row body with a pin-1 marker."""

    def _silhouette(self, pkg: _PkgPrism) -> PrismSilhouette | None:
        # Parameterized by the two pin columns; a degenerate layout (not two
        # columns) yields None → the plain bbox rectangle, same as before.
        return dip_silhouette(pkg)


@register_renderer(kind=("dip_ic_socket", "wdip_ic_socket"))
class DipSocketRenderer(DipIcRenderer):
    """A graphite notched socket carrying the original DIP IC."""

    def _draw_prism(
        self, pkg: _PkgPrism, positions: list[Point]
    ) -> list[QGraphicsItem] | None:
        items = super()._draw_prism(pkg, positions)
        if items is None:
            return None
        pins = pkg.pin_positions()
        rows = max(p.x for p in pins) - min(p.x for p in pins)
        width, length = dip_body_dims_mm(pkg.pin_count(), rows)
        chip = replace(pkg, size_mm=Size3D(length, width, 0.0), margin_mm=None)
        with self.paint_override(fill="#2b2b30"):
            chip_items = super()._draw_prism(chip, positions)
        for item in chip_items or []:
            item.setZValue(item.zValue() + BodyCanvas.Z_STEP)
            items.append(item)
        return items


@register_renderer(kind="dip_switch")
class DipSwitchRenderer(PrismRenderer):
    """Red flush housing with an individual slider for each pin pair."""

    def _silhouette(self, pkg: _PkgPrism) -> PrismSilhouette | None:
        return None

    def render_body(self, positions: list[Point]) -> list[QGraphicsItem]:
        items = super().render_body(positions)
        pkg = self._pkg
        canvas = self.body_canvas(positions)
        canvas.track(items)
        pins = pkg.pin_positions()
        count = len(pins) // 2
        for left, right in zip(pins[:count], reversed(pins[count:])):
            x, y = (left.x + right.x) / 2.0, (left.y + right.y) / 2.0
            canvas.addRect(
                (x - 0.65, y - 0.32),
                (x + 0.65, y + 0.32),
                fill="#702521",
                z=canvas.zAbove(),
            )
            canvas.addRect(
                (x - 0.5, y - 0.24),
                (x - 0.05, y + 0.24),
                fill="#eeeeea",
                z=canvas.zAbove(),
            )
        return [*items, *canvas.items]


@register_renderer(kind="sil")
class SilHeaderRenderer(PrismRenderer):
    """SIL header: the rounded housing hugging the single pin row."""

    def _silhouette(self, pkg: _PkgPrism) -> PrismSilhouette | None:
        return SilSilhouette()


@register_renderer(package_name="prism_smd")
class SmdChipRenderer(PrismRenderer):
    """SMD chip family: the base chip outline plus metallised terminal caps.

    The base :class:`PrismRenderer` draws every two-pin prism as the flat chip
    rectangle; this subclass — registered for the ``prism_smd`` generic that
    every catalogue chip family extends — overlays the real part's visible
    detail: the light metallised terminal band at each end of the body.
    """

    #: Metallised band length as a fraction of the body length (a real 0805's
    #: terminals are ~0.4 mm of a 2.0 mm body per end).
    CAP_FRAC = 0.2
    #: Light metallic band colour (high contrast on the dark chip body).
    CAP_COLOR = "#c8ccd2"

    def render_body(self, positions: list[Point]) -> list[QGraphicsItem]:
        items = super().render_body(positions)
        pkg = self._pkg
        if not isinstance(pkg, _PkgPrism) or pkg.pin_count() != 2 or len(positions) < 2:
            return items
        p1, p2 = positions[0], positions[1]
        if (p2 - p1).norm() < 1e-9:
            return items

        s = local_size_holes_or_none(pkg)
        if s is None:
            return items  # no dims to size the caps — keep the base drawing
        body_len, body_w = s.lx, s.ly
        cap = body_len * self.CAP_FRAC
        canvas = self.axis_canvas(positions[:2], p1, p2)
        canvas.track(items)
        canvas.setFillColor(self.CAP_COLOR)
        cap_z = canvas.zAbove()
        canvas.addRect(
            (-body_len / 2.0, -body_w / 2.0),
            (-body_len / 2.0 + cap, body_w / 2.0),
            z=cap_z,
        )
        canvas.addRect(
            (body_len / 2.0 - cap, -body_w / 2.0),
            (body_len / 2.0, body_w / 2.0),
            z=cap_z,
        )
        items.extend(canvas.items)

        items.extend(self._code_label(p1, p2, body_len, body_w, cap))
        return items

    def _maybe_value_label(self, positions: list[Point]) -> list[QGraphicsItem]:
        return []  # the between-caps _code_label handles this body

    def _code_label(
        self,
        p1: Point,
        p2: Point,
        body_len: float,
        body_w: float,
        cap: float,
    ) -> list[QGraphicsItem]:
        """The printed value code, scaled into the body between the caps."""
        if self._instance is None:
            return []
        text = body_print_text(self._component_class, self._instance.value)
        if text is None:
            return []
        axis = QTransform()
        axis.translate((p1.x + p2.x) / 2.0, (p1.y + p2.y) / 2.0)
        axis.rotate((p2 - p1).angle_deg())
        # The chip code label stays a single body-band item (no faded copy
        # over the modifiers): take only the full-alpha copy from the pair.
        return make_body_label(
            text,
            best_ink(self.paint.fill),
            axis,
            Point(0.0, 0.0),
            0.0,
            avail_len=body_len * 0.9 - 2.0 * cap,
            avail_w=body_w * 0.75,
            max_height=None,
            alpha=self.paint.alpha,
            z=self.paint.z + 2 * BodyCanvas.Z_STEP,
        )[:1]


@register_renderer(kind=("pin_header", "jst"))
class PlainBodyRenderer(PrismRenderer):
    """Kinds whose declared look is a plain rectangle — no notch, no housing.

    ``pin_header`` / ``jst`` connectors carry their look in the per-kind fill colour.
    """

    def _silhouette(self, pkg: _PkgPrism) -> PrismSilhouette | None:
        return None
