"""Fenêtre transparente, déplaçable, avec les réglages de couleur."""

from __future__ import annotations

import fcntl
import os
import signal
import sys
from pathlib import Path

from linux_widget.bootstrap import ensure_cairo_bridge

ensure_cairo_bridge()

import cairo
import gi

gi.require_version("Gdk", "3.0")
gi.require_version("Gtk", "3.0")
from gi.repository import Gdk, GLib, Gtk

from linux_widget.config import (
    PRESETS,
    config_dir,
    load_config,
    normalize_color,
    save_config,
)
from linux_widget.draw import WINDOW_H, WINDOW_W, Theme, geometry, hex_to_rgb, render
from linux_widget.monitor import Sampler, fmt_bytes, list_disks

_ICON = Path(__file__).resolve().parent / "icons" / "linux-widget.png"

_CSS = b"""
#linux-widget,
#linux-widget drawingarea,
#canvas {
    background: none;
    background-color: rgba(0, 0, 0, 0);
    box-shadow: none;
    border: none;
}
"""


def _luminance(color: str) -> float:
    red, green, blue = hex_to_rgb(color)
    return 0.2126 * red + 0.7152 * green + 0.0722 * blue


class WidgetWindow(Gtk.Window):
    def __init__(self) -> None:
        super().__init__(type=Gtk.WindowType.TOPLEVEL)
        self.set_title("Widgets système")
        self.set_name("linux-widget")
        self.set_decorated(False)
        self.set_resizable(False)
        self.set_app_paintable(True)
        self.set_accept_focus(False)
        self.set_focus_on_map(False)

        self.cfg = load_config()
        self.sampler = Sampler()
        self.snap = self.sampler.peek(self.cfg.disk)
        self.hover: str | None = None
        self._sync = False
        self._placing = False
        self._last_error: str | None = None
        self.settings: SettingsWindow | None = None

        self.area = Gtk.DrawingArea()
        self.area.set_name("canvas")
        self.area.set_app_paintable(True)
        self.area.set_size_request(WINDOW_W, WINDOW_H)
        self.area.set_can_focus(False)
        mask = (
            Gdk.EventMask.BUTTON_PRESS_MASK
            | Gdk.EventMask.BUTTON_RELEASE_MASK
            | Gdk.EventMask.BUTTON1_MOTION_MASK
            | Gdk.EventMask.POINTER_MOTION_MASK
            | Gdk.EventMask.LEAVE_NOTIFY_MASK
        )
        self.area.add_events(mask)
        self.area.connect("draw", self._on_draw)
        self.area.connect("button-press-event", self._on_press)
        self.area.connect("button-release-event", self._on_release)
        self.area.connect("motion-notify-event", self._on_motion)
        self.area.connect("leave-notify-event", self._on_leave)
        self.add(self.area)

        self.connect("realize", self._on_realize)
        self.connect("screen-changed", self._on_screen)
        self.connect("configure-event", self._on_configure)
        self.connect("delete-event", self._on_delete)
        self.connect("destroy", lambda *_args: Gtk.main_quit())
        self._on_screen()
        self._build_menu()
        GLib.timeout_add(1000, self._tick)

    def _on_screen(self, *_args) -> None:
        screen = self.get_screen()
        visual = screen.get_rgba_visual()
        if visual is not None and screen.is_composited():
            self.set_visual(visual)

    def _on_realize(self, *_args) -> None:
        self.set_keep_above(self.cfg.always_on_top)
        self.stick()
        self._place()
        self._set_cursor("grab")

    def _on_draw(self, _widget, cr: cairo.Context) -> bool:
        cr.save()
        cr.set_operator(cairo.OPERATOR_SOURCE)
        cr.set_source_rgba(0, 0, 0, 0)
        cr.paint()
        cr.restore()
        width = self.area.get_allocated_width()
        height = self.area.get_allocated_height()
        theme = Theme(hex_to_rgb(self.cfg.color), self.cfg.transparency)
        render(cr, width, height, self.snap, theme, self.hover)
        return False

    def _tick(self) -> bool:
        try:
            self.snap = self.sampler.sample(self.cfg.disk)
        except Exception as exc:
            message = str(exc)
            if message != self._last_error:
                self._last_error = message
                sys.stderr.write(f"lecture capteurs: {message}\n")
        else:
            self._last_error = None
        self.area.queue_draw()
        return True

    def _geo(self):
        width = self.area.get_allocated_width()
        height = self.area.get_allocated_height()
        if width < 10 or height < 10:
            width, height = WINDOW_W, WINDOW_H
        return geometry(width, height)

    def _hit(self, x: float, y: float) -> str | None:
        geo = self._geo()
        if geo.close.contains(x, y):
            return "close"
        if geo.settings.contains(x, y):
            return "settings"
        return None

    def _on_press(self, _widget, event) -> bool:
        if event.button == 3:
            self.menu.popup_at_event(event)
            return True
        if event.button != 1:
            return False
        target = self._hit(event.x, event.y)
        if target == "settings":
            self.open_settings()
            return True
        if target == "close":
            self.destroy()
            return True
        # Le gestionnaire de fenêtres déplace la plaque. Ça reste fiable
        # sous XWayland, y compris pour une fenêtre sans décoration.
        self.begin_move_drag(
            int(event.button),
            int(event.x_root),
            int(event.y_root),
            event.time,
        )
        return True

    def _on_release(self, _widget, event) -> bool:
        if event.button == 1:
            self._remember_position()
            self._set_cursor("pointer" if self._hit(event.x, event.y) else "grab")
        return True

    def _on_motion(self, _widget, event) -> bool:
        target = self._hit(event.x, event.y)
        if target != self.hover:
            self.hover = target
            self.area.queue_draw()
            self._set_cursor("pointer" if target else "grab")
        return True

    def _on_leave(self, *_args) -> bool:
        if self.hover is not None:
            self.hover = None
            self.area.queue_draw()
        self._set_cursor("grab")
        return False

    def _set_cursor(self, name: str) -> None:
        gdk_window = self.area.get_window()
        if gdk_window is None:
            return
        cursor = Gdk.Cursor.new_from_name(self.get_display(), name)
        if cursor is None:
            cursor = Gdk.Cursor.new_from_name(self.get_display(), "default")
        gdk_window.set_cursor(cursor)

    def _place(self) -> None:
        screen = self.get_screen()
        screen_w = screen.get_width()
        screen_h = screen.get_height()
        if self.cfg.x is None or self.cfg.y is None:
            display = Gdk.Display.get_default()
            monitor = display.get_primary_monitor() or display.get_monitor(0)
            bounds = monitor.get_geometry()
            x = bounds.x + bounds.width - WINDOW_W - 28
            y = bounds.y + 36
        else:
            x = self.cfg.x
            y = self.cfg.y
        x = max(-WINDOW_W + 120, min(int(x), screen_w - 120))
        y = max(0, min(int(y), max(0, screen_h - 80)))
        self._placing = True
        self.move(int(x), int(y))
        self._placing = False

    def _on_configure(self, _widget, event) -> bool:
        if self._placing:
            return False
        if self.cfg.x == event.x and self.cfg.y == event.y:
            return False
        self.cfg.x = int(event.x)
        self.cfg.y = int(event.y)
        save_config(self.cfg)
        return False

    def _remember_position(self) -> None:
        x, y = self.get_position()
        self.cfg.x = int(x)
        self.cfg.y = int(y)
        save_config(self.cfg)

    def _on_delete(self, *_args) -> bool:
        self._remember_position()
        return False

    def _build_menu(self) -> None:
        self.menu = Gtk.Menu()
        settings_item = Gtk.MenuItem(label="Réglages")
        settings_item.connect("activate", lambda *_args: self.open_settings())
        self.item_top = Gtk.CheckMenuItem(label="Toujours au-dessus")
        self._sync = True
        self.item_top.set_active(self.cfg.always_on_top)
        self._sync = False
        self.item_top.connect("toggled", self._on_menu_top)
        quit_item = Gtk.MenuItem(label="Quitter")
        quit_item.connect("activate", lambda *_args: self.destroy())
        for item in (settings_item, self.item_top, quit_item):
            self.menu.append(item)
        self.menu.show_all()
        self.menu.connect("show", lambda *_args: self._sync_menu())

    def _on_menu_top(self, item) -> None:
        if self._sync:
            return
        self.set_always_on_top(item.get_active())

    def _sync_menu(self) -> None:
        self._sync = True
        self.item_top.set_active(self.cfg.always_on_top)
        self._sync = False

    def open_settings(self) -> None:
        if self.settings is not None:
            self.settings.present()
            return
        self.settings = SettingsWindow(self)
        self.settings.connect("destroy", self._on_settings_gone)
        self.settings.show_all()

    def _on_settings_gone(self, *_args) -> None:
        self.settings = None

    def set_color(self, value: str) -> None:
        color = normalize_color(value)
        if color == self.cfg.color:
            if self.settings is not None:
                self.settings.sync_color()
            return
        self.cfg.color = color
        save_config(self.cfg)
        self.area.queue_draw()
        if self.settings is not None:
            self.settings.sync_color()

    def set_transparency(self, value: float) -> None:
        value = min(0.75, max(0.08, float(value)))
        if abs(value - self.cfg.transparency) < 0.004:
            return
        self.cfg.transparency = value
        save_config(self.cfg)
        self.area.queue_draw()

    def set_disk(self, mount: str) -> None:
        if not mount or mount == self.cfg.disk:
            return
        self.cfg.disk = mount
        save_config(self.cfg)
        try:
            self.snap = self.sampler.peek(mount)
        except Exception as exc:
            sys.stderr.write(f"lecture disque: {exc}\n")
        self.area.queue_draw()

    def set_always_on_top(self, enabled: bool) -> None:
        enabled = bool(enabled)
        self.cfg.always_on_top = enabled
        if self.get_realized():
            self.set_keep_above(enabled)
        save_config(self.cfg)
        self._sync_menu()
        if self.settings is not None:
            self.settings.sync_top()


class SettingsWindow(Gtk.Window):
    def __init__(self, app: WidgetWindow) -> None:
        super().__init__(title="Réglages")
        self.app = app
        self._sync = False
        self.set_transient_for(app)
        self.set_resizable(False)
        self.set_keep_above(True)
        self.set_position(Gtk.WindowPosition.CENTER_ON_PARENT)
        self.connect("key-press-event", self._on_key)

        self.css = Gtk.CssProvider()
        root = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=14)
        root.set_border_width(18)

        color_label = Gtk.Label(label="Couleur")
        color_label.set_halign(Gtk.Align.START)
        color_label.get_style_context().add_class("dim-label")
        root.pack_start(color_label, False, False, 0)

        flow = Gtk.FlowBox()
        flow.set_selection_mode(Gtk.SelectionMode.NONE)
        flow.set_max_children_per_line(3)
        flow.set_min_children_per_line(3)
        flow.set_homogeneous(True)
        flow.set_column_spacing(8)
        flow.set_row_spacing(8)
        flow.set_hexpand(True)
        self.swatches: list[Gtk.Button] = []
        for index, (name, color) in enumerate(PRESETS):
            button = Gtk.Button(label=name)
            button.set_name(f"swatch-{index}")
            button.set_relief(Gtk.ReliefStyle.NONE)
            button.set_size_request(128, 34)
            button.connect("clicked", self._on_preset, color)
            button.get_style_context().add_provider(
                self.css, Gtk.STYLE_PROVIDER_PRIORITY_USER
            )
            flow.add(button)
            self.swatches.append(button)
        root.pack_start(flow, False, False, 0)

        custom = Gtk.Box(spacing=12)
        custom_label = Gtk.Label(label="Couleur personnalisée")
        custom_label.set_halign(Gtk.Align.START)
        self.color_btn = Gtk.ColorButton()
        self.color_btn.set_title("Couleur des widgets")
        self.color_btn.set_use_alpha(False)
        self.color_btn.connect("color-set", self._on_custom_color)
        custom.pack_start(custom_label, False, False, 0)
        custom.pack_end(self.color_btn, False, False, 0)
        root.pack_start(custom, False, False, 0)

        transparency_label = Gtk.Label(label="Transparence du fond")
        transparency_label.set_halign(Gtk.Align.START)
        transparency_label.get_style_context().add_class("dim-label")
        root.pack_start(transparency_label, False, False, 0)

        scale_row = Gtk.Box(spacing=12)
        self.scale = Gtk.Scale.new_with_range(Gtk.Orientation.HORIZONTAL, 8, 75, 1)
        self.scale.set_hexpand(True)
        self.scale.set_draw_value(False)
        self.scale.set_value(round(app.cfg.transparency * 100))
        self.scale.connect("value-changed", self._on_transparency)
        self.percent_label = Gtk.Label(label=f"{int(round(app.cfg.transparency * 100))} %")
        self.percent_label.set_width_chars(5)
        self.percent_label.set_halign(Gtk.Align.END)
        scale_row.pack_start(self.scale, True, True, 0)
        scale_row.pack_start(self.percent_label, False, False, 0)
        root.pack_start(scale_row, False, False, 0)

        hint = Gtk.Label(
            label=(
                "Le texte et les graphiques restent opaques. "
                "Seul le fond de la plaque devient transparent."
            )
        )
        hint.set_line_wrap(True)
        hint.set_xalign(0)
        hint.set_max_width_chars(46)
        hint.get_style_context().add_class("dim-label")
        root.pack_start(hint, False, False, 0)

        disk_label = Gtk.Label(label="Disque affiché")
        disk_label.set_halign(Gtk.Align.START)
        disk_label.get_style_context().add_class("dim-label")
        root.pack_start(disk_label, False, False, 0)
        self.combo = Gtk.ComboBoxText()
        self.combo.set_hexpand(True)
        self.combo.connect("changed", self._on_disk)
        root.pack_start(self.combo, False, False, 0)

        top_row = Gtk.Box(spacing=12)
        self.switch = Gtk.Switch()
        self.switch.set_valign(Gtk.Align.CENTER)
        self.switch.set_active(app.cfg.always_on_top)
        self.switch.connect("notify::active", self._on_top)
        top_label = Gtk.Label(label="Toujours au-dessus des autres fenêtres")
        top_label.set_halign(Gtk.Align.START)
        top_row.pack_start(self.switch, False, False, 0)
        top_row.pack_start(top_label, False, False, 0)
        root.pack_start(top_row, False, False, 0)

        close = Gtk.Button(label="Fermer")
        close.set_halign(Gtk.Align.END)
        close.get_style_context().add_class("suggested-action")
        close.connect("clicked", lambda *_args: self.destroy())
        root.pack_start(close, False, False, 6)

        self.add(root)
        self._fill_disks()
        self.sync_color()

    def _on_key(self, _widget, event) -> bool:
        if event.keyval == Gdk.KEY_Escape:
            self.destroy()
            return True
        return False

    def _fill_disks(self) -> None:
        self._sync = True
        self.combo.remove_all()
        disks = list_disks()
        if not disks:
            self.combo.append("/", "/   ·   indisponible")
        for disk in disks:
            self.combo.append(disk.mount, f"{disk.mount}    ·    {fmt_bytes(disk.total)}")
        if not self.combo.set_active_id(self.app.cfg.disk):
            self.combo.set_active(0)
        self._sync = False
        active = self.combo.get_active_id()
        if active and active != self.app.cfg.disk:
            self.app.set_disk(active)

    def _apply_swatch_css(self) -> None:
        current = self.app.cfg.color.upper()
        chunks: list[str] = []
        for index, (_name, color) in enumerate(PRESETS):
            selected = color.upper() == current
            text = "#1B1E24" if _luminance(color) > 0.68 else "#FFFFFF"
            border = "#FFFFFF" if selected else "rgba(0,0,0,0.18)"
            chunks.append(
                f"""
                button#swatch-{index},
                button#swatch-{index}:hover,
                button#swatch-{index}:active {{
                    background-image: none;
                    background-color: {color};
                    color: {text};
                    border-radius: 16px;
                    border: 2px solid {border};
                    box-shadow: none;
                    text-shadow: none;
                    outline: none;
                    font-weight: 600;
                }}
                """
            )
        self.css.load_from_data("".join(chunks).encode())
        screen = Gdk.Screen.get_default()
        if hasattr(Gtk.StyleContext, "reset_widgets"):
            Gtk.StyleContext.reset_widgets(screen)

    def sync_color(self) -> None:
        self._sync = True
        self._apply_swatch_css()
        rgba = Gdk.RGBA()
        rgba.parse(self.app.cfg.color)
        self.color_btn.set_rgba(rgba)
        self._sync = False

    def sync_top(self) -> None:
        self._sync = True
        self.switch.set_active(self.app.cfg.always_on_top)
        self._sync = False

    def _on_preset(self, _button, color: str) -> None:
        self.app.set_color(color)

    def _on_custom_color(self, button) -> None:
        if self._sync:
            return
        rgba = button.get_rgba()
        color = "#{:02X}{:02X}{:02X}".format(
            round(rgba.red * 255),
            round(rgba.green * 255),
            round(rgba.blue * 255),
        )
        self.app.set_color(color)

    def _on_transparency(self, scale) -> None:
        value = int(round(scale.get_value()))
        self.percent_label.set_text(f"{value} %")
        self.app.set_transparency(value / 100)

    def _on_disk(self, combo) -> None:
        if self._sync:
            return
        mount = combo.get_active_id()
        if mount:
            self.app.set_disk(mount)

    def _on_top(self, switch, _param) -> None:
        if self._sync:
            return
        self.app.set_always_on_top(switch.get_active())


def _acquire_lock():
    directory = config_dir()
    directory.mkdir(parents=True, exist_ok=True)
    handle = (directory / "app.lock").open("w")
    try:
        fcntl.flock(handle.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError:
        handle.close()
        return None
    handle.write(str(os.getpid()))
    handle.flush()
    return handle


def _install_icon() -> None:
    if not _ICON.is_file():
        Gtk.Window.set_default_icon_name("utilities-system-monitor")
        return
    try:
        if not Gtk.Window.set_default_icon_from_file(str(_ICON)):
            Gtk.Window.set_default_icon_name("utilities-system-monitor")
    except Exception:
        Gtk.Window.set_default_icon_name("utilities-system-monitor")


def _install_css() -> None:
    provider = Gtk.CssProvider()
    provider.load_from_data(_CSS)
    Gtk.StyleContext.add_provider_for_screen(
        Gdk.Screen.get_default(),
        provider,
        Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION,
    )


def main() -> int:
    lock = _acquire_lock()
    if lock is None:
        sys.stderr.write("Widgets système est déjà lancé.\n")
        return 1

    GLib.set_prgname("linux-widget")
    _install_icon()
    _install_css()
    window = WidgetWindow()
    window._lock = lock  # type: ignore[attr-defined]

    def _quit(*_args) -> bool:
        window.destroy()
        return False

    GLib.unix_signal_add(GLib.PRIORITY_DEFAULT, signal.SIGINT, _quit)
    GLib.unix_signal_add(GLib.PRIORITY_DEFAULT, signal.SIGTERM, _quit)
    window.show_all()
    Gtk.main()
    return 0
