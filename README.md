<p align="center">
  <img src="linux_widget/icons/linux-widget.png" alt="Linux Widget logo" width="128">
</p>

<h1 align="center">Linux Widget</h1>

<p align="center">
  Desktop widgets for Linux: CPU, memory, storage, network, and binary rain, each in its own window.
</p>

Widgets stay on the desktop, borderless, underneath other windows. Closing the settings window does not remove them. On your next session login, they come back automatically.

## Preview

![Transparent widgets on the desktop](assets/widgets-transparent.png)

*All widgets with 100% background transparency: only text, icons, and graphs remain visible.*

![Transparency comparison: 0%, 50%, and 100%](assets/transparency-comparison.png)

*Background transparency comparison (0%, 50%, and 100%) with different accent colors.*

## Widgets

| Widget | What it displays |
| --- | --- |
| **CPU** | Overall load, ring gauge, per-core bars, core count, and frequency |
| **Memory** | Usage percentage and used vs. total RAM |
| **Storage** | Usage of the disk selected in settings |
| **Network** | Download and upload speeds, with a live history graph |
| **Binary** | Resizable animated `0` and `1` rain |

## Usage

- **Drag** a widget to move it. Its position is saved automatically.
- **Hover** over a widget to reveal the settings and hide buttons.
- **Right-click**: Settings, Hide this widget, Remove all widgets.
- **Re-launching** the app while widgets are already running opens the settings window.

In the settings window, you can:

- show or hide each widget;
- pick an accent color (cyan, mint, amber, purple, pink, blue) or a custom color;
- adjust background transparency (at 100%, the background disappears while text, icons, and graphs remain opaque);
- choose which disk is displayed by the Storage widget.

## Installation

Dependencies on Debian, Ubuntu, and derivatives:

```bash
sudo apt install python3 python3-gi python3-gi-cairo gir1.2-gtk-3.0 python3-psutil
```

Then, from this repository:

```bash
./run.sh
```

`python3-psutil` can alternatively be installed with:

```bash
pip install -r requirements.txt
```

If `python3-gi-cairo` is missing, the app attempts to fetch the Cairo bridge automatically. If that fails, install the package above.

The first launch creates an autostart entry at `~/.config/autostart/linux-widget.desktop`.

## Running

```bash
./run.sh
```

The script places the widgets on the desktop and exits; they keep running in a separate process. Logs are written to `~/.config/linux-widget/widget.log`.

On GNOME Wayland, transparency uses XWayland by default. To force the native Wayland backend instead:

```bash
LINUX_WIDGET_BACKEND=wayland ./run.sh
```

If no widgets are enabled, logging in will not reopen anything. Run `./run.sh` again to open the settings and re-enable them.

## Configuration

Settings are stored in `~/.config/linux-widget/config.json`: accent color, transparency, selected disk, visibility, and position of each widget.

## Requirements

- Linux with a GTK 3 graphical session (GNOME and other GTK 3 desktop environments)
- Python 3
- PyGObject, GTK 3, Cairo, psutil
