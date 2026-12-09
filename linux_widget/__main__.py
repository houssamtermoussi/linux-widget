import os

# GNOME Wayland ignore souvent la transparence et « toujours au-dessus ».
# XWayland (DISPLAY) les gère. LINUX_WIDGET_BACKEND=wayland pour forcer l'autre.
if os.environ.get("LINUX_WIDGET_BACKEND"):
    os.environ["GDK_BACKEND"] = os.environ["LINUX_WIDGET_BACKEND"]
else:
    os.environ["GDK_BACKEND"] = "x11"

from linux_widget.app import main

if __name__ == "__main__":
    raise SystemExit(main())
