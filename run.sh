#!/usr/bin/env bash
# Pose les widgets sur le bureau puis se termine. Ils restent affichés.
# Sous GNOME Wayland, la transparence passe par XWayland.
# LINUX_WIDGET_BACKEND=wayland pour essayer l'autre.
cd "$(dirname "$(readlink -f "$0")")"
export GDK_BACKEND="${LINUX_WIDGET_BACKEND:-x11}"
exec python3 -m linux_widget "$@"
