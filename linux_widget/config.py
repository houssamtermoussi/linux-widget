"""Réglages persistants dans ~/.config/linux-widget/config.json."""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path

DEFAULT_COLOR = "#3EE0E8"

PRESETS: tuple[tuple[str, str], ...] = (
    ("Cyan", "#3EE0E8"),
    ("Menthe", "#3DDC97"),
    ("Ambre", "#FFB020"),
    ("Violet", "#A78BFA"),
    ("Rose", "#FB7185"),
    ("Bleu", "#60A5FA"),
)

# Chaque entrée est un widget indépendant sur le bureau.
WIDGETS: tuple[tuple[str, str], ...] = (
    ("cpu", "Processeur"),
    ("memory", "Mémoire"),
    ("disk", "Stockage"),
    ("network", "Réseau"),
    ("binary", "Binaire"),
)

BINARY_DEFAULT_SIZE: tuple[int, int] = (304, 180)
BINARY_MIN_SIZE: tuple[int, int] = (140, 100)
BINARY_MAX_SIZE: tuple[int, int] = (1200, 900)


def clamp_binary_size(width: int, height: int) -> tuple[int, int]:
    w = min(BINARY_MAX_SIZE[0], max(BINARY_MIN_SIZE[0], int(width)))
    h = min(BINARY_MAX_SIZE[1], max(BINARY_MIN_SIZE[1], int(height)))
    return w, h


@dataclass
class WidgetConfig:
    visible: bool = True
    x: int | None = None
    y: int | None = None


def _default_widgets() -> dict[str, WidgetConfig]:
    return {kind: WidgetConfig() for kind, _label in WIDGETS}


@dataclass
class Config:
    # 1.0 = fond du widget entièrement transparent (alpha 0).
    # Le texte, les icônes et les graphiques ne passent pas par cette valeur.
    transparency: float = 1.0
    color: str = DEFAULT_COLOR
    # Les fenêtres ne restent plus au-dessus des autres. Le champ reste pour
    # les anciens fichiers, mais il est toujours enregistré à False.
    always_on_top: bool = False
    disk: str = "/"
    binary_width: int = BINARY_DEFAULT_SIZE[0]
    binary_height: int = BINARY_DEFAULT_SIZE[1]
    widgets: dict[str, WidgetConfig] = field(default_factory=_default_widgets)
    # Ancien panneau unique : sert seulement à poser la colonne au même endroit.
    anchor_x: int | None = None
    anchor_y: int | None = None


def config_dir() -> Path:
    return Path.home() / ".config" / "linux-widget"


def config_path() -> Path:
    return config_dir() / "config.json"


def normalize_color(value: str) -> str:
    text = value.strip()
    if len(text) == 4 and text.startswith("#"):
        text = "#" + "".join(ch * 2 for ch in text[1:])
    if len(text) == 7 and text.startswith("#") and all(
        ch in "0123456789abcdefABCDEF" for ch in text[1:]
    ):
        return text.upper()
    return DEFAULT_COLOR


def _load_widgets(data: dict) -> dict[str, WidgetConfig]:
    widgets = _default_widgets()
    raw = data.get("widgets")
    if not isinstance(raw, dict):
        return widgets
    for kind, _label in WIDGETS:
        item = raw.get(kind)
        if not isinstance(item, dict):
            continue
        if "visible" in item:
            widgets[kind].visible = bool(item["visible"])
        for key in ("x", "y"):
            value = item.get(key)
            if value is None:
                continue
            try:
                setattr(widgets[kind], key, int(value))
            except (TypeError, ValueError):
                pass
    return widgets


def load_config() -> Config:
    cfg = Config()
    path = config_path()
    if not path.exists():
        return cfg
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError, UnicodeError):
        return cfg
    if not isinstance(data, dict):
        return cfg

    # Anciens fichiers : transparence bornée à 8–75 %, donc un voile restait.
    # Sans le drapeau, le fond repart à 100 % transparent (alpha 0).
    if data.get("transparent_background") is True and "transparency" in data:
        try:
            cfg.transparency = float(data["transparency"])
        except (TypeError, ValueError):
            pass
    cfg.transparency = min(1.0, max(0.0, cfg.transparency))
    cfg.always_on_top = False

    if isinstance(data.get("color"), str):
        cfg.color = normalize_color(data["color"])
    disk = data.get("disk")
    if isinstance(disk, str) and disk.startswith("/"):
        cfg.disk = disk
    bw = data.get("binary_width")
    bh = data.get("binary_height")
    if bw is not None or bh is not None:
        try:
            cfg.binary_width, cfg.binary_height = clamp_binary_size(
                cfg.binary_width if bw is None else int(bw),
                cfg.binary_height if bh is None else int(bh),
            )
        except (TypeError, ValueError):
            pass
    cfg.widgets = _load_widgets(data)
    for key, attr in (("x", "anchor_x"), ("y", "anchor_y")):
        raw = data.get(key)
        if raw is None:
            continue
        try:
            setattr(cfg, attr, int(raw))
        except (TypeError, ValueError):
            pass
    return cfg


def save_config(cfg: Config) -> None:
    path = config_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    cfg.always_on_top = False
    payload = {
        "transparency": cfg.transparency,
        "transparent_background": True,
        "color": cfg.color,
        "always_on_top": cfg.always_on_top,
        "disk": cfg.disk,
        "binary_width": cfg.binary_width,
        "binary_height": cfg.binary_height,
        "widgets": {
            kind: {
                "visible": cfg.widgets[kind].visible,
                "x": cfg.widgets[kind].x,
                "y": cfg.widgets[kind].y,
            }
            for kind, _label in WIDGETS
        },
    }
    temporary = path.with_suffix(".tmp")
    temporary.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")
    temporary.replace(path)
