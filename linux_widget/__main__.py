import os
import sys

# Sinon la classe de fenêtre devient « __main__.py ».
sys.argv[0] = "linux-widget"

# GNOME Wayland ignore souvent la transparence et « toujours au-dessus ».
# XWayland (DISPLAY) les gère. LINUX_WIDGET_BACKEND=wayland pour forcer l'autre.
if os.environ.get("LINUX_WIDGET_BACKEND"):
    os.environ["GDK_BACKEND"] = os.environ["LINUX_WIDGET_BACKEND"]
else:
    os.environ["GDK_BACKEND"] = "x11"

from linux_widget.service import should_run_here

if not should_run_here():
    raise SystemExit(0)

# Démarrage avec la session, et plus aucun widget activé : ne rien ouvrir.
if os.environ.get("LINUX_WIDGET_DAEMON") == "1" and "--desktop" in sys.argv:
    from linux_widget.config import WIDGETS, load_config

    _cfg = load_config()
    if not any(_cfg.widgets[kind].visible for kind, _label in WIDGETS):
        raise SystemExit(0)

from linux_widget.app import main

if __name__ == "__main__":
    raise SystemExit(main())
