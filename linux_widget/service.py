"""Le lanceur se termine tout de suite. Les widgets restent dans un autre processus."""

from __future__ import annotations

import fcntl
import os
import socket
import subprocess
import sys
import time
from pathlib import Path

from linux_widget.config import config_dir

_DESKTOP = "--desktop"


def project_root() -> Path:
    return Path(__file__).resolve().parent.parent


def lock_path() -> Path:
    return config_dir() / "app.lock"


def control_path() -> Path:
    return config_dir() / "control.sock"


def log_path() -> Path:
    return config_dir() / "widget.log"


def _alive(pid: int) -> bool:
    if pid <= 0:
        return False
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    return True


def holder_pid() -> int | None:
    """Pid du processus qui affiche les widgets, s'il tourne."""
    path = lock_path()
    if not path.exists():
        return None
    handle = path.open("r", encoding="utf-8")
    try:
        try:
            fcntl.flock(handle.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            raw = handle.read().strip()
        else:
            fcntl.flock(handle.fileno(), fcntl.LOCK_UN)
            return None
    finally:
        handle.close()
    try:
        pid = int(raw)
    except ValueError:
        return None
    if _alive(pid):
        return pid
    return None


def acquire_lock():
    """Verrou exclusif tenu pendant toute la vie des widgets."""
    path = lock_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    handle = path.open("a+", encoding="utf-8")
    try:
        fcntl.flock(handle.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError:
        handle.close()
        return None
    handle.seek(0)
    handle.truncate()
    handle.write(f"{os.getpid()}\n")
    handle.flush()
    return handle


def request_settings() -> bool:
    """Demande au processus déjà lancé d'ouvrir les réglages."""
    path = control_path()
    for _attempt in range(25):
        client = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        try:
            client.settimeout(0.3)
            client.connect(str(path))
            client.sendall(b"settings\n")
            return True
        except OSError:
            time.sleep(0.1)
        finally:
            client.close()
    return False


def install_autostart() -> None:
    """Au prochain login, les widgets reviennent tout seuls."""
    path = Path.home() / ".config" / "autostart" / "linux-widget.desktop"
    if path.exists():
        return
    path.parent.mkdir(parents=True, exist_ok=True)
    exe = project_root() / "run.sh"
    icon = project_root() / "linux_widget" / "icons" / "linux-widget.png"
    path.write_text(
        "\n".join(
            (
                "[Desktop Entry]",
                "Type=Application",
                "Version=1.0",
                "Name=Widgets système",
                "Comment=Garde les widgets sur le bureau",
                f"Exec={exe} --desktop",
                f"Icon={icon}",
                "Terminal=false",
                "NoDisplay=true",
                "X-GNOME-Autostart-enabled=true",
                "X-GNOME-Autostart-Delay=2",
                "",
            )
        ),
        encoding="utf-8",
    )


def should_run_here() -> bool:
    """False : ce processus doit se terminer, les widgets sont (ou vont être) ailleurs."""
    if os.environ.get("LINUX_WIDGET_DAEMON") == "1":
        return True

    if holder_pid() is not None:
        if _DESKTOP not in sys.argv and os.environ.get("LINUX_WIDGET_FOREGROUND") != "1":
            if not request_settings():
                sys.stderr.write("Les widgets sont déjà sur le bureau.\n")
        return False

    if os.environ.get("LINUX_WIDGET_FOREGROUND") == "1":
        return True

    return not _spawn_child()


def _spawn_child() -> bool:
    env = os.environ.copy()
    env["LINUX_WIDGET_DAEMON"] = "1"
    env["PYTHONUNBUFFERED"] = "1"
    root = str(project_root())
    env["PYTHONPATH"] = root + os.pathsep + env.get("PYTHONPATH", "")
    log_path().parent.mkdir(parents=True, exist_ok=True)
    log = log_path().open("a", encoding="utf-8")
    try:
        subprocess.Popen(
            [sys.executable, "-m", "linux_widget", *sys.argv[1:]],
            cwd=root,
            env=env,
            stdin=subprocess.DEVNULL,
            stdout=log,
            stderr=subprocess.STDOUT,
            start_new_session=True,
        )
    except OSError as exc:
        sys.stderr.write(f"démarrage des widgets impossible: {exc}\n")
        return False
    finally:
        log.close()
    return True
