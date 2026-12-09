#!/usr/bin/env bash
# Sous GNOME Wayland, une fenêtre sans bord, transparente et toujours
# au-dessus passe par XWayland. LINUX_WIDGET_BACKEND=wayland pour essayer l'autre.
cd "$(dirname "$(readlink -f "$0")")"
export GDK_BACKEND="${LINUX_WIDGET_BACKEND:-x11}"
exec python3 -m linux_widget "$@"
