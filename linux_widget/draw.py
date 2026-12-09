"""Dessin de la plaque : trois jauges et le graphe réseau."""

from __future__ import annotations

import math
from dataclasses import dataclass

import cairo

from linux_widget.monitor import HISTORY, Snapshot, fmt_bytes, fmt_freq, fmt_percent, fmt_rate

WINDOW_W = 680
WINDOW_H = 512

FONT = "Lato"
TEXT = (0.96, 0.97, 0.99, 1.0)
MUTED = (0.74, 0.78, 0.86, 0.82)
UPLOAD = (0.98, 0.74, 0.38)

_HEADER = 58
_MARGIN = 16
_GAP = 12
_CARD_H = 176


@dataclass(frozen=True)
class Rect:
    x: float
    y: float
    w: float
    h: float

    def contains(self, px: float, py: float) -> bool:
        return self.x <= px <= self.x + self.w and self.y <= py <= self.y + self.h

    @property
    def right(self) -> float:
        return self.x + self.w

    @property
    def bottom(self) -> float:
        return self.y + self.h

    @property
    def cx(self) -> float:
        return self.x + self.w / 2

    @property
    def cy(self) -> float:
        return self.y + self.h / 2


@dataclass(frozen=True)
class Geometry:
    panel: Rect
    cards: tuple[Rect, Rect, Rect]
    net: Rect
    settings: Rect
    close: Rect


@dataclass(frozen=True)
class Theme:
    accent: tuple[float, float, float]
    transparency: float

    @property
    def alpha(self) -> float:
        return 1.0 - self.transparency


def hex_to_rgb(color: str) -> tuple[float, float, float]:
    text = color.lstrip("#")
    return tuple(int(text[index : index + 2], 16) / 255 for index in (0, 2, 4))  # type: ignore[return-value]


def geometry(width: float = WINDOW_W, height: float = WINDOW_H) -> Geometry:
    panel = Rect(16, 12, width - 32, height - 28)
    inner_x = panel.x + _MARGIN
    inner_w = panel.w - _MARGIN * 2
    cards_y = panel.y + _HEADER + 8
    card_w = (inner_w - 2 * _GAP) / 3
    cards = tuple(
        Rect(inner_x + index * (card_w + _GAP), cards_y, card_w, _CARD_H)
        for index in range(3)
    )
    net_y = cards_y + _CARD_H + _GAP
    net = Rect(inner_x, net_y, inner_w, panel.bottom - _MARGIN - net_y)
    button = 32
    by = panel.y + (_HEADER - button) / 2
    close = Rect(panel.right - _MARGIN - button, by, button, button)
    settings = Rect(close.x - 8 - button, by, button, button)
    return Geometry(panel, cards, net, settings, close)  # type: ignore[arg-type]


def render(
    cr: cairo.Context,
    width: float,
    height: float,
    snap: Snapshot | None,
    theme: Theme,
    hover: str | None,
) -> Geometry:
    geo = geometry(width, height)
    _shadow(cr, geo.panel, 26)
    _panel(cr, geo.panel, theme)
    _header(cr, geo, theme, hover)
    if snap is None:
        _text(cr, "Lecture des capteurs…", geo.panel.cx, geo.panel.cy, 14, MUTED, align="center")
        return geo
    _stat_card(
        cr,
        geo.cards[0],
        "Processeur",
        snap.cpu,
        _cpu_meta(snap),
        theme.accent,
        cores=snap.cores,
    )
    _stat_card(
        cr,
        geo.cards[1],
        "Mémoire",
        snap.mem_percent,
        f"{fmt_bytes(snap.mem_used)} / {fmt_bytes(snap.mem_total)}",
        theme.accent,
    )
    disk_extra = snap.disk_fstype if snap.disk_mount == "/" else snap.disk_mount
    disk_meta = f"{fmt_bytes(snap.disk_used)} / {fmt_bytes(snap.disk_total)}"
    if disk_extra:
        disk_meta += f"  ·  {disk_extra}"
    _stat_card(cr, geo.cards[2], "Stockage", snap.disk_percent, disk_meta, theme.accent)
    _network(cr, geo.net, snap, theme)
    return geo


def _cpu_meta(snap: Snapshot) -> str:
    if snap.logical == 1:
        label = "1 cœur"
    elif snap.physical and snap.physical != snap.logical:
        label = f"{snap.physical} cœurs · {snap.logical} threads"
    else:
        label = f"{snap.logical} cœurs"
    if snap.freq_mhz:
        label += f"  ·  {fmt_freq(snap.freq_mhz)}"
    return label


def _shadow(cr: cairo.Context, rect: Rect, radius: float) -> None:
    cr.save()
    for spread in range(1, 12):
        alpha = 0.035 * (1 - spread / 12)
        grown = Rect(
            rect.x - spread * 0.45,
            rect.y - spread * 0.15 + 5,
            rect.w + spread * 0.9,
            rect.h + spread * 0.7,
        )
        _rounded(cr, grown, radius + spread * 0.4)
        cr.set_source_rgba(0, 0, 0, alpha)
        cr.fill()
    cr.restore()


def _panel(cr: cairo.Context, rect: Rect, theme: Theme) -> None:
    tint = 0.11
    base = (0.055, 0.062, 0.085)
    rgb = tuple(channel * (1 - tint) + accent * tint for channel, accent in zip(base, theme.accent))
    _rounded(cr, rect, 26)
    cr.set_source_rgba(*rgb, theme.alpha)
    cr.fill()

    cr.save()
    _rounded(cr, rect, 26)
    cr.clip()
    sheen = cairo.LinearGradient(rect.x, rect.y, rect.x, rect.y + 110)
    sheen.add_color_stop_rgba(0, 1, 1, 1, 0.07)
    sheen.add_color_stop_rgba(1, 1, 1, 1, 0)
    cr.set_source(sheen)
    cr.paint()
    cr.restore()

    _rounded(cr, rect, 26)
    cr.set_source_rgba(1, 1, 1, 0.14)
    cr.set_line_width(1)
    cr.stroke()


def _header(cr: cairo.Context, geo: Geometry, theme: Theme, hover: str | None) -> None:
    cy = geo.panel.y + _HEADER / 2
    dot_x = geo.panel.x + 26
    cr.arc(dot_x, cy, 5, 0, math.tau)
    cr.set_source_rgba(*theme.accent, 1)
    cr.fill()

    _height = _font_height(cr, 17, bold=True)
    _text(cr, "Système", dot_x + 14, cy - _height / 2, 17, TEXT, bold=True)

    _button(cr, geo.settings, "settings", hover == "settings")
    _button(cr, geo.close, "close", hover == "close")


def _button(cr: cairo.Context, rect: Rect, kind: str, hot: bool) -> None:
    if hot:
        cr.arc(rect.cx, rect.cy, 15, 0, math.tau)
        if kind == "close":
            cr.set_source_rgba(1, 0.38, 0.42, 0.28)
        else:
            cr.set_source_rgba(1, 1, 1, 0.10)
        cr.fill()
    color = (1, 0.82, 0.84, 1) if hot and kind == "close" else (0.90, 0.92, 0.96, 0.88)
    if kind == "close":
        _icon_x(cr, rect.cx, rect.cy, color)
    else:
        _icon_sliders(cr, rect.cx, rect.cy, color)


def _icon_x(cr: cairo.Context, cx: float, cy: float, color: tuple[float, float, float, float]) -> None:
    cr.save()
    cr.set_line_width(1.7)
    cr.set_line_cap(cairo.LINE_CAP_ROUND)
    cr.set_source_rgba(*color)
    arm = 5
    cr.move_to(cx - arm, cy - arm)
    cr.line_to(cx + arm, cy + arm)
    cr.move_to(cx + arm, cy - arm)
    cr.line_to(cx - arm, cy + arm)
    cr.stroke()
    cr.restore()


def _icon_sliders(cr: cairo.Context, cx: float, cy: float, color: tuple[float, float, float, float]) -> None:
    cr.save()
    cr.set_line_width(1.6)
    cr.set_line_cap(cairo.LINE_CAP_ROUND)
    cr.set_source_rgba(*color)
    for index, knob in enumerate((4.0, -3.0, 1.0)):
        y = cy + (index - 1) * 5
        cr.move_to(cx - 6.5, y)
        cr.line_to(cx + 6.5, y)
        cr.stroke()
        cr.arc(cx + knob, y, 2.0, 0, math.tau)
        cr.fill()
    cr.restore()


def _stat_card(
    cr: cairo.Context,
    rect: Rect,
    title: str,
    percent: float,
    meta: str,
    accent: tuple[float, float, float],
    cores: list[float] | None = None,
) -> None:
    _card(cr, rect)
    pad = 14
    _text(
        cr,
        title.upper(),
        rect.x + pad,
        rect.y + 12,
        11,
        MUTED,
        bold=True,
        spacing=0.8,
        max_w=rect.w - pad * 2,
    )

    radius = 28
    cx = rect.x + pad + radius
    cy = rect.y + 72
    _ring(cr, cx, cy, radius, 6.5, max(0.0, min(100.0, percent)) / 100, accent)

    height = _font_height(cr, 28, bold=True)
    percent_x = cx + radius + 12
    _text(
        cr,
        fmt_percent(percent),
        percent_x,
        cy - height / 2,
        28,
        TEXT,
        bold=True,
        max_w=rect.right - pad - percent_x,
    )

    bar_h = 18 if cores else 10
    bar = Rect(rect.x + pad, rect.bottom - 14 - bar_h, rect.w - pad * 2, bar_h)
    meta_size = 12
    meta_h = _font_height(cr, meta_size)
    _text(
        cr,
        meta,
        rect.x + pad,
        bar.y - 8 - meta_h,
        meta_size,
        MUTED,
        max_w=rect.w - pad * 2,
    )
    if cores:
        _cores(cr, bar, cores, accent)
    else:
        _meter(cr, bar, max(0.0, min(100.0, percent)) / 100, accent)


def _card(cr: cairo.Context, rect: Rect) -> None:
    _rounded(cr, rect, 18)
    cr.set_source_rgba(1, 1, 1, 0.045)
    cr.fill()
    _rounded(cr, rect, 18)
    cr.set_source_rgba(1, 1, 1, 0.06)
    cr.set_line_width(1)
    cr.stroke()


def _network(cr: cairo.Context, rect: Rect, snap: Snapshot, theme: Theme) -> None:
    _card(cr, rect)
    pad = 16
    _text(
        cr,
        "RÉSEAU",
        rect.x + pad,
        rect.y + 14,
        11,
        MUTED,
        bold=True,
        spacing=0.8,
    )
    iface = snap.iface or "toutes les interfaces"
    _text(
        cr,
        iface,
        rect.right - pad,
        rect.y + 14,
        12,
        MUTED,
        align="right",
        max_w=rect.w * 0.45,
    )

    down = fmt_rate(snap.rx_bps)
    up = fmt_rate(snap.tx_bps)
    y = rect.y + 40
    _chevron(cr, rect.x + pad + 4, y + 8, 1, (*theme.accent, 1))
    width, _height = _text(cr, down, rect.x + pad + 16, y, 15, (*theme.accent, 1), bold=True)
    _text(cr, "réception", rect.x + pad + 16 + width + 8, y + 2, 12, MUTED)

    upload_x = rect.x + rect.w * 0.52
    _chevron(cr, upload_x + 4, y + 8, -1, (*UPLOAD, 1))
    width, _height = _text(cr, up, upload_x + 16, y, 15, (*UPLOAD, 1), bold=True)
    _text(cr, "émission", upload_x + 16 + width + 8, y + 2, 12, MUTED)

    graph = Rect(rect.x + pad, rect.y + 72, rect.w - pad * 2, rect.h - 88)
    _graph(cr, graph, snap.rx_hist, snap.tx_hist, theme.accent)


def _graph(
    cr: cairo.Context,
    rect: Rect,
    rx: list[float],
    tx: list[float],
    accent: tuple[float, float, float],
) -> None:
    if rect.h < 8 or rect.w < 8:
        return
    _rounded(cr, rect, 14)
    cr.set_source_rgba(0, 0, 0, 0.28)
    cr.fill()

    data_max = max([0.0, *rx, *tx])
    peak = max(data_max * 1.25, 1.0)

    cr.save()
    _rounded(cr, rect, 14)
    cr.clip()
    cr.set_line_width(1)
    cr.set_source_rgba(1, 1, 1, 0.06)
    for frac in (0.25, 0.5, 0.75):
        y = rect.y + rect.h * (1 - frac)
        cr.move_to(rect.x, y)
        cr.line_to(rect.right, y)
        cr.stroke()

    plot = Rect(rect.x + 8, rect.y + 18, rect.w - 16, rect.h - 28)
    _series(cr, plot, rx, accent, peak, fill=True)
    _series(cr, plot, tx, UPLOAD, peak, fill=False)
    cr.restore()

    if data_max >= 1:
        _text(cr, fmt_rate(peak), rect.x + 10, rect.y + 6, 10, (1, 1, 1, 0.45))


def _series(
    cr: cairo.Context,
    plot: Rect,
    values: list[float],
    rgb: tuple[float, float, float],
    peak: float,
    fill: bool,
) -> None:
    if not values or plot.w <= 0 or plot.h <= 0:
        return
    capacity = max(HISTORY, 2)
    start = capacity - len(values)
    points: list[tuple[float, float]] = []
    for index, value in enumerate(values):
        slot = start + index
        px = plot.x + (slot / (capacity - 1)) * plot.w
        py = plot.y + plot.h - (max(0.0, value) / peak) * plot.h
        points.append((px, py))

    cr.save()
    cr.set_line_width(2)
    cr.set_line_cap(cairo.LINE_CAP_ROUND)
    cr.set_line_join(cairo.LINE_JOIN_ROUND)
    if len(points) == 1:
        if values[0] >= 1:
            cr.arc(points[0][0], points[0][1], 2.4, 0, math.tau)
            cr.set_source_rgba(*rgb, 1)
            cr.fill()
        cr.restore()
        return

    if fill:
        cr.move_to(points[0][0], plot.bottom)
        for px, py in points:
            cr.line_to(px, py)
        cr.line_to(points[-1][0], plot.bottom)
        cr.close_path()
        gradient = cairo.LinearGradient(0, plot.y, 0, plot.bottom)
        gradient.add_color_stop_rgba(0, *rgb, 0.30)
        gradient.add_color_stop_rgba(1, *rgb, 0.02)
        cr.set_source(gradient)
        cr.fill()

    cr.move_to(*points[0])
    for point in points[1:]:
        cr.line_to(*point)
    cr.set_source_rgba(*rgb, 1)
    cr.stroke()
    cr.arc(points[-1][0], points[-1][1], 2.5, 0, math.tau)
    cr.fill()
    cr.restore()


def _ring(
    cr: cairo.Context,
    cx: float,
    cy: float,
    radius: float,
    thickness: float,
    frac: float,
    rgb: tuple[float, float, float],
) -> None:
    frac = max(0.0, min(1.0, frac))
    start = math.radians(135)
    sweep = math.radians(270)
    cr.save()
    cr.set_line_cap(cairo.LINE_CAP_ROUND)
    cr.set_line_width(thickness)
    cr.new_sub_path()
    cr.arc(cx, cy, radius, start, start + sweep)
    cr.set_source_rgba(1, 1, 1, 0.10)
    cr.stroke()
    if frac > 0:
        end = start + max(sweep * frac, 0.02)
        cr.set_line_width(thickness + 5)
        cr.new_sub_path()
        cr.arc(cx, cy, radius, start, end)
        cr.set_source_rgba(*rgb, 0.16)
        cr.stroke()
        cr.set_line_width(thickness)
        cr.new_sub_path()
        cr.arc(cx, cy, radius, start, end)
        cr.set_source_rgba(*rgb, 1)
        cr.stroke()
    cr.restore()


def _meter(cr: cairo.Context, rect: Rect, frac: float, rgb: tuple[float, float, float]) -> None:
    frac = max(0.0, min(1.0, frac))
    radius = rect.h / 2
    _rounded(cr, rect, radius)
    cr.set_source_rgba(1, 1, 1, 0.10)
    cr.fill()
    if frac <= 0:
        return
    cr.save()
    _rounded(cr, rect, radius)
    cr.clip()
    cr.rectangle(rect.x, rect.y, max(rect.h, rect.w * frac), rect.h)
    cr.set_source_rgba(*rgb, 0.95)
    cr.fill()
    cr.restore()


def _cores(cr: cairo.Context, rect: Rect, cores: list[float], rgb: tuple[float, float, float]) -> None:
    count = len(cores)
    if count == 0:
        return
    if count > 24:
        average = sum(cores) / count
        _meter(cr, rect, average / 100, rgb)
        return
    gap = 3 if count <= 16 else 2
    width = (rect.w - gap * (count - 1)) / count
    for index, value in enumerate(cores):
        bar = Rect(rect.x + index * (width + gap), rect.y, width, rect.h)
        frac = max(0.0, min(1.0, value / 100))
        radius = min(3.0, bar.w / 2)
        _rounded(cr, bar, radius)
        cr.set_source_rgba(1, 1, 1, 0.10)
        cr.fill()
        if frac <= 0:
            continue
        cr.save()
        _rounded(cr, bar, radius)
        cr.clip()
        filled = bar.h * frac
        cr.rectangle(bar.x, bar.bottom - filled, bar.w, filled)
        cr.set_source_rgba(*rgb, 0.95)
        cr.fill()
        cr.restore()


def _chevron(
    cr: cairo.Context,
    cx: float,
    cy: float,
    direction: int,
    color: tuple[float, float, float, float],
) -> None:
    cr.save()
    cr.translate(cx, cy)
    cr.set_line_width(1.7)
    cr.set_line_cap(cairo.LINE_CAP_ROUND)
    cr.set_line_join(cairo.LINE_JOIN_ROUND)
    cr.set_source_rgba(*color)
    if direction > 0:
        cr.move_to(-4.5, -3)
        cr.line_to(0, 3)
        cr.line_to(4.5, -3)
    else:
        cr.move_to(-4.5, 3)
        cr.line_to(0, -3)
        cr.line_to(4.5, 3)
    cr.stroke()
    cr.restore()


def _rounded(cr: cairo.Context, rect: Rect, radius: float) -> None:
    radius = max(0.0, min(radius, rect.w / 2, rect.h / 2))
    if radius <= 0:
        cr.rectangle(rect.x, rect.y, rect.w, rect.h)
        return
    cr.new_sub_path()
    cr.arc(rect.right - radius, rect.y + radius, radius, -math.pi / 2, 0)
    cr.arc(rect.right - radius, rect.bottom - radius, radius, 0, math.pi / 2)
    cr.arc(rect.x + radius, rect.bottom - radius, radius, math.pi / 2, math.pi)
    cr.arc(rect.x + radius, rect.y + radius, radius, math.pi, 3 * math.pi / 2)
    cr.close_path()


def _set_font(cr: cairo.Context, size: float, bold: bool) -> None:
    options = cairo.FontOptions()
    options.set_antialias(cairo.ANTIALIAS_GRAY)
    options.set_hint_style(cairo.HINT_STYLE_SLIGHT)
    cr.set_font_options(options)
    weight = cairo.FONT_WEIGHT_BOLD if bold else cairo.FONT_WEIGHT_NORMAL
    cr.select_font_face(FONT, cairo.FONT_SLANT_NORMAL, weight)
    cr.set_font_size(size)


def _font_height(cr: cairo.Context, size: float, bold: bool = False) -> float:
    cr.save()
    _set_font(cr, size, bold)
    _ascent, _descent, height, _max_x, _max_y = cr.font_extents()
    cr.restore()
    return height


def _text(
    cr: cairo.Context,
    text: str,
    x: float,
    y: float,
    size: float,
    color: tuple[float, float, float, float],
    bold: bool = False,
    align: str = "left",
    max_w: float | None = None,
    spacing: float = 0,
) -> tuple[float, float]:
    """Draw text. ``y`` is the top of the em box. Returns advance width and em height."""
    cr.save()
    _set_font(cr, size, bold)
    shown = text if max_w is None else _ellipsize(cr, text, max_w, spacing)
    width = _advance(cr, shown, spacing)
    ascent, _descent, height, _max_x, _max_y = cr.font_extents()
    if align == "right":
        x -= width
    elif align == "center":
        x -= width / 2
    cr.set_source_rgba(*color)
    _paint_text(cr, shown, x, y + ascent, spacing)
    cr.restore()
    return width, height


def _advance(cr: cairo.Context, text: str, spacing: float) -> float:
    if not text:
        return 0.0
    if spacing <= 0:
        return cr.text_extents(text).x_advance
    total = spacing * (len(text) - 1)
    for char in text:
        total += cr.text_extents(char).x_advance
    return total


def _ellipsize(cr: cairo.Context, text: str, max_w: float, spacing: float) -> str:
    if _advance(cr, text, spacing) <= max_w:
        return text
    ellipsis = "…"
    if _advance(cr, ellipsis, spacing) > max_w:
        return ""
    best = ellipsis
    low = 0
    high = len(text)
    while low <= high:
        mid = (low + high) // 2
        candidate = text[:mid].rstrip() + ellipsis
        if _advance(cr, candidate, spacing) <= max_w:
            best = candidate
            low = mid + 1
        else:
            high = mid - 1
    return best


def _paint_text(cr: cairo.Context, text: str, x: float, baseline: float, spacing: float) -> None:
    if spacing <= 0:
        cr.move_to(x, baseline)
        cr.show_text(text)
        return
    cursor = x
    for char in text:
        cr.move_to(cursor, baseline)
        cr.show_text(char)
        cursor += cr.text_extents(char).x_advance + spacing
