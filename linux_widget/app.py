"""Widgets séparés sur le bureau. Fermer les réglages ne les enlève pas."""

from __future__ import annotations

import os
import signal
import socket
import sys
from pathlib import Path

from linux_widget.bootstrap import ensure_cairo_bridge

ensure_cairo_bridge()

import cairo
import gi

gi.require_version("Gdk", "3.0")
gi.require_version("Gtk", "3.0")
from gi.repository import Gdk, GLib, Gtk

from linux_widget.binary import BinaryRain
from linux_widget.config import (
    BINARY_MAX_SIZE,
    BINARY_MIN_SIZE,
    PRESETS,
    WIDGETS,
    WidgetConfig,
    clamp_binary_size,
    load_config,
    normalize_color,
    save_config,
)
from linux_widget.draw import Theme, hex_to_rgb, render_widget, window_size
from linux_widget.monitor import Sampler, fmt_bytes, list_disks
from linux_widget.service import acquire_lock, control_path, install_autostart, request_settings

_ICON = Path(__file__).resolve().parent / "icons" / "linux-widget.png"
_PROVIDER: Gtk.CssProvider | None = None

_CSS = b"""
window#linux-widget,
#linux-widget,
#linux-widget drawingarea,
#canvas {
    background: none;
    background-color: rgba(0, 0, 0, 0);
    background-image: none;
    box-shadow: none;
    border: none;
    border-width: 0;
    outline: none;
    outline-width: 0;
}
"""


def _luminance(color: str) -> float:
    red, green, blue = hex_to_rgb(color)
    return 0.2126 * red + 0.7152 * green + 0.0722 * blue


class DesktopWidget(Gtk.Window):
    """Une jauge sur le bureau : sans cadre, fond transparent, sous les autres fenêtres."""

    def __init__(self, host: Host, kind: str) -> None:
        super().__init__(type=Gtk.WindowType.TOPLEVEL)
        self.host = host
        self.kind = kind
        self._placing = False
        self._drag_origin: tuple[float, float] | None = None
        self._restore_tries = 0
        label = dict(WIDGETS)[kind]

        self.set_title(label)
        self.set_name("linux-widget")
        self.set_type_hint(Gdk.WindowTypeHint.NORMAL)
        self.set_decorated(False)
        self.set_deletable(False)
        self.set_resizable(False)
        self.set_app_paintable(True)
        self.set_border_width(0)
        self.set_accept_focus(False)
        self.set_focus_on_map(False)
        self.set_skip_taskbar_hint(True)
        self.set_skip_pager_hint(True)
        self.set_role("desktop-widget")
        self.set_position(Gtk.WindowPosition.NONE)

        width, height = self.host.widget_size(kind)
        self.set_default_size(width, height)
        self.set_size_request(width, height)

        self.area = Gtk.DrawingArea()
        self.area.set_name("canvas")
        self.area.set_app_paintable(True)
        self.area.set_size_request(width, height)
        self.area.set_can_focus(False)
        self.area.add_events(
            Gdk.EventMask.BUTTON_PRESS_MASK
            | Gdk.EventMask.BUTTON_RELEASE_MASK
            | Gdk.EventMask.BUTTON1_MOTION_MASK
        )
        self.area.connect("draw", self._on_draw)
        self.area.connect("button-press-event", self._on_press)
        self.area.connect("button-release-event", self._on_release)
        self.add(self.area)
        geometry = Gdk.Geometry()
        geometry.min_width = geometry.max_width = width
        geometry.min_height = geometry.max_height = height
        self.set_geometry_hints(
            self.area,
            geometry,
            Gdk.WindowHints.MIN_SIZE | Gdk.WindowHints.MAX_SIZE,
        )

        self.connect("realize", self._on_realize)
        self.connect("map-event", self._on_map)
        self.connect("show", lambda *_args: self.apply_hints())
        self.connect("screen-changed", self._on_screen)
        self.connect("configure-event", self._on_configure)
        self.connect("delete-event", self._on_delete)
        self._on_screen()
        self._build_menu()

    def _on_screen(self, *_args) -> None:
        screen = self.get_screen()
        visual = screen.get_rgba_visual()
        if visual is not None and screen.is_composited():
            self.set_visual(visual)

    def _on_realize(self, *_args) -> None:
        self._on_screen()
        self.apply_hints()
        self._place()
        self._set_cursor("grab")

    def apply_hints(self) -> None:
        self.set_decorated(False)
        self.set_skip_taskbar_hint(True)
        self.set_skip_pager_hint(True)
        # Toutes les vues, mais pas au-dessus : stick ne change pas l'empilement.
        self.stick()
        self.set_urgency_hint(False)
        self._clear_window_chrome()
        self.apply_layer()

    def apply_layer(self) -> bool:
        # Sous les fenêtres normales, posé sur le bureau. Jamais « toujours au-dessus ».
        self.set_keep_above(False)
        self.set_keep_below(True)
        return False

    def _clear_window_chrome(self) -> None:
        gdk_window = self.get_window()
        if gdk_window is not None and hasattr(gdk_window, "set_decorations"):
            gdk_window.set_decorations(0)

    def _on_draw(self, _widget, cr: cairo.Context) -> bool:
        cr.save()
        cr.set_operator(cairo.OPERATOR_SOURCE)
        cr.set_source_rgba(0, 0, 0, 0)
        cr.paint()
        cr.restore()
        width, height = self._size()
        theme = Theme(hex_to_rgb(self.host.cfg.color), self.host.cfg.transparency)
        render_widget(
            cr,
            self.kind,
            width,
            height,
            self.host.snap,
            theme,
            None,
            False,
            binary_rain=self.host.binary_rain,
        )
        return True

    def _size(self) -> tuple[int, int]:
        width = self.area.get_allocated_width()
        height = self.area.get_allocated_height()
        if width < 10 or height < 10:
            return self.host.widget_size(self.kind)
        return width, height

    def resize_to(self, width: int, height: int) -> None:
        self.set_size_request(width, height)
        self.area.set_size_request(width, height)
        geometry = Gdk.Geometry()
        geometry.min_width = geometry.max_width = width
        geometry.min_height = geometry.max_height = height
        self.set_geometry_hints(
            self.area,
            geometry,
            Gdk.WindowHints.MIN_SIZE | Gdk.WindowHints.MAX_SIZE,
        )
        self.resize(width, height)
        self.area.queue_draw()

    def _on_press(self, _widget, event) -> bool:
        if event.button == 3:
            self.menu.popup_at_pointer(event)
            return True
        if event.button != 1:
            return False
        self._drag_origin = (float(event.x_root), float(event.y_root))
        self.begin_move_drag(
            int(event.button),
            int(event.x_root),
            int(event.y_root),
            event.time,
        )
        return True

    def _on_release(self, _widget, event) -> bool:
        origin = self._drag_origin
        self._drag_origin = None
        if event.button == 1 and origin is not None:
            moved = abs(event.x_root - origin[0]) >= 4 or abs(event.y_root - origin[1]) >= 4
            if moved:
                x, y = self.get_position()
                self._restore_tries = 0
                self.host.note_position(self.kind, int(x), int(y))
            self._set_cursor("grab")
        self.apply_layer()
        GLib.idle_add(self.apply_layer)
        return True

    def _set_cursor(self, name: str) -> None:
        gdk_window = self.area.get_window()
        if gdk_window is None:
            return
        cursor = Gdk.Cursor.new_from_name(self.get_display(), name)
        if cursor is None:
            cursor = Gdk.Cursor.new_from_name(self.get_display(), "default")
        gdk_window.set_cursor(cursor)

    def _place(self) -> None:
        self.host.ensure_positions()
        self._move_to_saved()

    def _on_map(self, *_args) -> bool:
        self._move_to_saved()
        self.apply_hints()
        return False

    def _move_to_saved(self) -> bool:
        state: WidgetConfig = self.host.cfg.widgets[self.kind]
        x, y = self.host.clamp_position(self.kind, int(state.x or 0), int(state.y or 0))
        self._placing = True
        self.move(x, y)
        GLib.idle_add(self._after_move)
        return False

    def _after_move(self) -> bool:
        self._placing = False
        if self._drag_origin is not None:
            return False
        state = self.host.cfg.widgets[self.kind]
        if state.x is None or state.y is None:
            return False
        x, y = self.get_position()
        if abs(x - state.x) <= 2 and abs(y - state.y) <= 2:
            self._restore_tries = 0
            return False
        if self._restore_tries >= 8:
            return False
        self._restore_tries += 1
        GLib.timeout_add(40, self._move_to_saved)
        return False

    def _on_configure(self, _widget, event) -> bool:
        if self._placing:
            return False
        # Un déplacement vient du clic tenu. Le bureau, lui, ne doit pas
        # réécrire l'emplacement : on remet le widget où il était.
        if self._drag_origin is not None:
            self.host.note_position(self.kind, int(event.x), int(event.y))
            return False
        state = self.host.cfg.widgets[self.kind]
        if state.x is None or state.y is None:
            return False
        if abs(event.x - state.x) > 2 or abs(event.y - state.y) > 2:
            if self._restore_tries < 8:
                self._restore_tries += 1
                GLib.idle_add(self._move_to_saved)
        else:
            self._restore_tries = 0
        return False

    def _on_delete(self, *_args) -> bool:
        # Alt+F4 ou « Quitter » du dock ne retire pas le widget.
        return True

    def _build_menu(self) -> None:
        self.menu = Gtk.Menu()
        settings_item = Gtk.MenuItem(label="Réglages")
        settings_item.connect("activate", lambda *_args: self.host.open_settings())
        hide_item = Gtk.MenuItem(label="Masquer ce widget")
        hide_item.connect("activate", lambda *_args: self.host.set_widget_visible(self.kind, False))
        remove_item = Gtk.MenuItem(label="Retirer tous les widgets")
        remove_item.connect("activate", lambda *_args: self._confirm_remove_all())
        for item in (
            settings_item,
            hide_item,
            Gtk.SeparatorMenuItem(),
            remove_item,
        ):
            self.menu.append(item)
        self.menu.show_all()

    def _confirm_remove_all(self) -> None:
        dialog = Gtk.MessageDialog(
            transient_for=self,
            modal=True,
            message_type=Gtk.MessageType.QUESTION,
            buttons=Gtk.ButtonsType.NONE,
            text="Retirer tous les widgets du bureau ?",
        )
        dialog.format_secondary_text("Ils pourront être remis en ouvrant l'application.")
        dialog.add_button("Annuler", Gtk.ResponseType.CANCEL)
        remove = dialog.add_button("Retirer", Gtk.ResponseType.ACCEPT)
        if remove is not None:
            remove.get_style_context().add_class("destructive-action")
        dialog.set_keep_above(True)
        response = dialog.run()
        dialog.destroy()
        if response == Gtk.ResponseType.ACCEPT:
            self.host.remove_all()


class Host:
    def __init__(self) -> None:
        self.cfg = load_config()
        self.sampler = Sampler()
        self.snap = self.sampler.peek(self.cfg.disk)
        self.binary_rain = BinaryRain()
        self.windows: dict[str, DesktopWidget] = {}
        self.settings: SettingsWindow | None = None
        self._save_id = 0
        self._binary_timer_id = 0
        self._srv: socket.socket | None = None
        self._last_error: str | None = None

    def widget_size(self, kind: str) -> tuple[int, int]:
        if kind == "binary":
            return window_size(kind, (self.cfg.binary_width, self.cfg.binary_height))
        return window_size(kind)

    def start(self) -> None:
        install_autostart()
        self.ensure_positions()
        self._listen()
        shown = False
        for kind, _label in WIDGETS:
            if self.cfg.widgets[kind].visible:
                self._show_widget(kind)
                shown = True
        if not shown:
            self.open_settings()
        self._sync_binary_timer()
        GLib.timeout_add(1000, self._tick)
        sys.stderr.write(f"widgets sur le bureau ({os.getpid()})\n")

    def _sync_binary_timer(self) -> None:
        should_run = self.cfg.widgets["binary"].visible
        if should_run and self._binary_timer_id == 0:
            self._binary_timer_id = GLib.timeout_add(70, self._binary_tick)
        elif not should_run and self._binary_timer_id != 0:
            GLib.source_remove(self._binary_timer_id)
            self._binary_timer_id = 0

    def _binary_tick(self) -> bool:
        window = self.windows.get("binary")
        if window is None or not window.get_visible():
            self._binary_timer_id = 0
            return False
        self.binary_rain.step()
        window.area.queue_draw()
        return True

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
        for window in self.windows.values():
            if window.get_visible():
                window.area.queue_draw()
        return True

    def _show_widget(self, kind: str) -> DesktopWidget:
        window = self.windows.get(kind)
        if window is None:
            window = DesktopWidget(self, kind)
            self.windows[kind] = window
        window.show_all()
        window.apply_hints()
        return window

    def set_widget_visible(self, kind: str, visible: bool) -> None:
        visible = bool(visible)
        state = self.cfg.widgets[kind]
        window = self.windows.get(kind)
        on_screen = window is not None and window.get_visible()
        if state.visible == visible and on_screen == visible:
            return
        state.visible = visible
        save_config(self.cfg)
        if visible:
            self._show_widget(kind)
        elif window is not None:
            window.hide()
        if kind == "binary":
            self._sync_binary_timer()
        if self.settings is not None:
            self.settings.sync_widgets()

    def ensure_positions(self) -> None:
        missing = [
            kind
            for kind, _label in WIDGETS
            if self.cfg.widgets[kind].x is None or self.cfg.widgets[kind].y is None
        ]
        if not missing:
            return
        layout = self._layout()
        for kind in missing:
            self.cfg.widgets[kind].x, self.cfg.widgets[kind].y = layout[kind]
        save_config(self.cfg)

    def _monitor_box(self) -> tuple[int, int, int, int]:
        display = Gdk.Display.get_default()
        if display is None or display.get_n_monitors() == 0:
            return 0, 0, 1280, 720
        chosen = None
        for index in range(display.get_n_monitors()):
            monitor = display.get_monitor(index)
            if monitor is not None and monitor.is_primary():
                chosen = monitor
                break
        if chosen is None:
            monitors = [display.get_monitor(index) for index in range(display.get_n_monitors())]
            monitors = [monitor for monitor in monitors if monitor is not None]
            chosen = min(monitors, key=lambda monitor: (monitor.get_geometry().x, monitor.get_geometry().y))
        box = chosen.get_geometry()
        return box.x, box.y, box.width, box.height

    def _monitor_at(self, x: int, y: int) -> tuple[int, int, int, int]:
        display = Gdk.Display.get_default()
        if display is None:
            return self._monitor_box()
        for index in range(display.get_n_monitors()):
            monitor = display.get_monitor(index)
            if monitor is None:
                continue
            box = monitor.get_geometry()
            if box.x <= x < box.x + box.width and box.y <= y < box.y + box.height:
                return box.x, box.y, box.width, box.height
        return self._monitor_box()

    def _layout(self) -> dict[str, tuple[int, int]]:
        """Deux colonnes, à l'endroit de l'ancien panneau s'il a déjà été placé."""
        sizes = {kind: self.widget_size(kind) for kind, _label in WIDGETS}
        if self.cfg.anchor_x is not None and self.cfg.anchor_y is not None:
            monitor_x, monitor_y, monitor_w, monitor_h = self._monitor_at(
                int(self.cfg.anchor_x) + 8,
                int(self.cfg.anchor_y) + 8,
            )
            start_x = max(monitor_x + 12, int(self.cfg.anchor_x))
            start_y = max(monitor_y, int(self.cfg.anchor_y))
        else:
            monitor_x, monitor_y, monitor_w, monitor_h = self._monitor_box()
            start_x = monitor_x + 16
            start_y = monitor_y + 56
        gap = 8
        left_w = max(sizes["cpu"][0], sizes["memory"][0], sizes["binary"][0])
        right_x = start_x + left_w + gap
        positions = {
            "cpu": (start_x, start_y),
            "memory": (start_x, start_y + sizes["cpu"][1] + gap),
            "binary": (start_x, start_y + sizes["cpu"][1] + gap + sizes["memory"][1] + gap),
            "disk": (right_x, start_y),
            "network": (right_x, start_y + sizes["disk"][1] + gap),
        }
        cluster_w = (right_x - start_x) + max(sizes["disk"][0], sizes["network"][0])
        cluster_h = max(
            sizes["cpu"][1] + gap + sizes["memory"][1] + gap + sizes["binary"][1],
            sizes["disk"][1] + gap + sizes["network"][1],
        )
        if start_x + cluster_w > monitor_x + monitor_w - 8:
            shift = start_x + cluster_w - (monitor_x + monitor_w - 8)
            positions = {kind: (x - shift, y) for kind, (x, y) in positions.items()}
        if start_y + cluster_h > monitor_y + monitor_h - 8:
            shift = start_y + cluster_h - (monitor_y + monitor_h - 8)
            positions = {kind: (x, max(monitor_y, y - shift)) for kind, (x, y) in positions.items()}
        return positions

    def clamp_position(self, kind: str, x: int, y: int) -> tuple[int, int]:
        screen = Gdk.Screen.get_default()
        if screen is None:
            return x, y
        widget_w, widget_h = self.widget_size(kind)
        x = max(-widget_w + 80, min(int(x), screen.get_width() - 80))
        y = max(0, min(int(y), max(0, screen.get_height() - 48)))
        return x, y

    def note_position(self, kind: str, x: int, y: int) -> None:
        state = self.cfg.widgets[kind]
        if state.x == x and state.y == y:
            return
        state.x = x
        state.y = y
        if self._save_id == 0:
            self._save_id = GLib.timeout_add(250, self._flush_config)

    def _flush_config(self) -> bool:
        self._save_id = 0
        save_config(self.cfg)
        return False

    def flush(self) -> None:
        if self._save_id:
            GLib.source_remove(self._save_id)
            self._save_id = 0
        save_config(self.cfg)

    def redraw(self) -> None:
        for window in self.windows.values():
            if window.get_visible():
                window.area.queue_draw()

    def open_settings(self) -> None:
        if self.settings is not None:
            self.settings.present()
            self.settings.set_keep_above(True)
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
        self.redraw()
        if self.settings is not None:
            self.settings.sync_color()

    def set_transparency(self, value: float) -> None:
        # 1.0 = fond entièrement transparent (alpha 0). Le contenu reste opaque.
        value = min(1.0, max(0.0, float(value)))
        if abs(value - self.cfg.transparency) < 0.004:
            return
        self.cfg.transparency = value
        save_config(self.cfg)
        self.redraw()

    def set_disk(self, mount: str) -> None:
        if not mount or mount == self.cfg.disk:
            return
        self.cfg.disk = mount
        save_config(self.cfg)
        try:
            self.snap = self.sampler.peek(mount)
        except Exception as exc:
            sys.stderr.write(f"lecture disque: {exc}\n")
        self.redraw()

    def set_binary_size(self, width: int, height: int) -> None:
        w, h = clamp_binary_size(width, height)
        if w == self.cfg.binary_width and h == self.cfg.binary_height:
            return
        self.cfg.binary_width = w
        self.cfg.binary_height = h
        save_config(self.cfg)
        window = self.windows.get("binary")
        if window is not None:
            win_w, win_h = self.widget_size("binary")
            window.resize_to(win_w, win_h)

    def remove_all(self) -> None:
        for kind, _label in WIDGETS:
            self.cfg.widgets[kind].visible = False
        self.flush()
        self.quit()

    def _listen(self) -> None:
        path = control_path()
        try:
            path.unlink()
        except OSError:
            pass
        srv = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        try:
            srv.bind(str(path))
        except OSError as exc:
            sys.stderr.write(f"réglages à distance indisponibles: {exc}\n")
            srv.close()
            return
        os.chmod(path, 0o600)
        srv.listen(2)
        srv.setblocking(False)
        self._srv = srv
        GLib.io_add_watch(srv.fileno(), GLib.IO_IN, self._on_connection)

    def _on_connection(self, _fd, _condition) -> bool:
        if self._srv is None:
            return False
        try:
            conn, _addr = self._srv.accept()
        except BlockingIOError:
            return True
        try:
            conn.settimeout(0.5)
            data = conn.recv(128)
        except OSError:
            data = b""
        finally:
            conn.close()
        if b"settings" in data:
            self.open_settings()
        return True

    def close_control(self) -> None:
        srv = self._srv
        self._srv = None
        if srv is not None:
            srv.close()
        try:
            control_path().unlink()
        except OSError:
            pass

    def quit(self) -> None:
        if self._binary_timer_id:
            GLib.source_remove(self._binary_timer_id)
            self._binary_timer_id = 0
        self.flush()
        self.close_control()
        Gtk.main_quit()


class SettingsWindow(Gtk.Window):
    def __init__(self, host: Host) -> None:
        super().__init__(title="Réglages")
        self.host = host
        self._sync = False
        self.set_resizable(False)
        self.set_keep_above(True)
        self.set_position(Gtk.WindowPosition.CENTER)
        self.connect("key-press-event", self._on_key)
        self.connect("delete-event", lambda *_args: False)

        self.css = Gtk.CssProvider()
        root = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=14)
        root.set_border_width(18)

        desk = Gtk.Label(label="Sur le bureau")
        desk.set_halign(Gtk.Align.START)
        desk.get_style_context().add_class("dim-label")
        root.pack_start(desk, False, False, 0)

        self.widget_switches: dict[str, Gtk.Switch] = {}
        for kind, label in WIDGETS:
            row = Gtk.Box(spacing=12)
            switch = Gtk.Switch()
            switch.set_valign(Gtk.Align.CENTER)
            switch.set_active(host.cfg.widgets[kind].visible)
            switch.connect("notify::active", self._on_widget, kind)
            name = Gtk.Label(label=label)
            name.set_halign(Gtk.Align.START)
            row.pack_start(switch, False, False, 0)
            row.pack_start(name, False, False, 0)
            root.pack_start(row, False, False, 0)
            self.widget_switches[kind] = switch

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
        for index, (name, color) in enumerate(PRESETS):
            button = Gtk.Button(label=name)
            button.set_name(f"swatch-{index}")
            button.set_relief(Gtk.ReliefStyle.NONE)
            button.set_size_request(128, 34)
            button.connect("clicked", self._on_preset, color)
            button.get_style_context().add_provider(self.css, Gtk.STYLE_PROVIDER_PRIORITY_USER)
            flow.add(button)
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
        self.scale = Gtk.Scale.new_with_range(Gtk.Orientation.HORIZONTAL, 0, 100, 1)
        self.scale.set_hexpand(True)
        self.scale.set_draw_value(False)
        self.scale.set_value(round(host.cfg.transparency * 100))
        self.scale.connect("value-changed", self._on_transparency)
        self.percent_label = Gtk.Label(label=f"{int(round(host.cfg.transparency * 100))} %")
        self.percent_label.set_width_chars(5)
        self.percent_label.set_halign(Gtk.Align.END)
        scale_row.pack_start(self.scale, True, True, 0)
        scale_row.pack_start(self.percent_label, False, False, 0)
        root.pack_start(scale_row, False, False, 0)

        hint = Gtk.Label(
            label=(
                "Fermer cette fenêtre laisse les widgets sur le bureau. "
                "Le texte, les icônes et les graphiques restent opaques. "
                "100 % rend le fond entièrement transparent."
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

        binary_label = Gtk.Label(label="Taille du widget Binaire (px)")
        binary_label.set_halign(Gtk.Align.START)
        binary_label.get_style_context().add_class("dim-label")
        root.pack_start(binary_label, False, False, 0)

        size_row = Gtk.Box(spacing=12)
        w_label = Gtk.Label(label="Largeur")
        self.binary_w_spin = Gtk.SpinButton.new_with_range(
            BINARY_MIN_SIZE[0], BINARY_MAX_SIZE[0], 10
        )
        self.binary_w_spin.set_value(host.cfg.binary_width)
        self.binary_w_spin.connect("value-changed", self._on_binary_size)

        h_label = Gtk.Label(label="Hauteur")
        self.binary_h_spin = Gtk.SpinButton.new_with_range(
            BINARY_MIN_SIZE[1], BINARY_MAX_SIZE[1], 10
        )
        self.binary_h_spin.set_value(host.cfg.binary_height)
        self.binary_h_spin.connect("value-changed", self._on_binary_size)

        size_row.pack_start(w_label, False, False, 0)
        size_row.pack_start(self.binary_w_spin, True, True, 0)
        size_row.pack_start(h_label, False, False, 0)
        size_row.pack_start(self.binary_h_spin, True, True, 0)
        root.pack_start(size_row, False, False, 0)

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
        if not self.combo.set_active_id(self.host.cfg.disk):
            self.combo.set_active(0)
        self._sync = False
        active = self.combo.get_active_id()
        if active and active != self.host.cfg.disk:
            self.host.set_disk(active)

    def _apply_swatch_css(self) -> None:
        current = self.host.cfg.color.upper()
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
        rgba.parse(self.host.cfg.color)
        self.color_btn.set_rgba(rgba)
        self._sync = False

    def sync_widgets(self) -> None:
        self._sync = True
        for kind, switch in self.widget_switches.items():
            switch.set_active(self.host.cfg.widgets[kind].visible)
        self._sync = False

    def _on_widget(self, switch, _param, kind: str) -> None:
        if self._sync:
            return
        self.host.set_widget_visible(kind, switch.get_active())

    def _on_preset(self, _button, color: str) -> None:
        self.host.set_color(color)

    def _on_custom_color(self, button) -> None:
        if self._sync:
            return
        rgba = button.get_rgba()
        color = "#{:02X}{:02X}{:02X}".format(
            round(rgba.red * 255),
            round(rgba.green * 255),
            round(rgba.blue * 255),
        )
        self.host.set_color(color)

    def _on_transparency(self, scale) -> None:
        value = int(round(scale.get_value()))
        self.percent_label.set_text(f"{value} %")
        self.host.set_transparency(value / 100)

    def _on_disk(self, combo) -> None:
        if self._sync:
            return
        mount = combo.get_active_id()
        if mount:
            self.host.set_disk(mount)

    def _on_binary_size(self, _spin) -> None:
        if self._sync:
            return
        self.host.set_binary_size(
            self.binary_w_spin.get_value_as_int(),
            self.binary_h_spin.get_value_as_int(),
        )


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
    global _PROVIDER
    _PROVIDER = Gtk.CssProvider()
    _PROVIDER.load_from_data(_CSS)
    Gtk.StyleContext.add_provider_for_screen(
        Gdk.Screen.get_default(),
        _PROVIDER,
        Gtk.STYLE_PROVIDER_PRIORITY_USER,
    )


def main() -> int:
    lock = acquire_lock()
    if lock is None:
        if "--desktop" not in sys.argv:
            request_settings()
        return 0

    GLib.set_prgname("linux-widget")
    _install_icon()
    _install_css()
    host = Host()
    host._lock = lock  # type: ignore[attr-defined]

    def _quit(*_args) -> bool:
        host.quit()
        return False

    GLib.unix_signal_add(GLib.PRIORITY_DEFAULT, signal.SIGINT, _quit)
    GLib.unix_signal_add(GLib.PRIORITY_DEFAULT, signal.SIGTERM, _quit)
    host.start()
    try:
        Gtk.main()
    finally:
        host.close_control()
    return 0
