"""Réglages persistants dans ~/.config/linux-widget/config.json."""

from __future__ import annotations

import json
from dataclasses import dataclass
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


@dataclass
class Config:
    transparency: float = 0.32
    color: str = DEFAULT_COLOR
    always_on_top: bool = True
    disk: str = "/"
    x: int | None = None
    y: int | None = None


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

    if "transparency" in data:
        try:
            cfg.transparency = float(data["transparency"])
        except (TypeError, ValueError):
            pass
    cfg.transparency = min(0.75, max(0.08, cfg.transparency))

    if isinstance(data.get("color"), str):
        cfg.color = normalize_color(data["color"])
    if "always_on_top" in data:
        cfg.always_on_top = bool(data["always_on_top"])
    disk = data.get("disk")
    if isinstance(disk, str) and disk.startswith("/"):
        cfg.disk = disk
    for key in ("x", "y"):
        raw = data.get(key)
        if raw is None:
            continue
        try:
            setattr(cfg, key, int(raw))
        except (TypeError, ValueError):
            pass
    return cfg


def save_config(cfg: Config) -> None:
    path = config_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    payload = {
        "transparency": cfg.transparency,
        "color": cfg.color,
        "always_on_top": cfg.always_on_top,
        "disk": cfg.disk,
        "x": cfg.x,
        "y": cfg.y,
    }
    temporary = path.with_suffix(".tmp")
    temporary.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")
    temporary.replace(path)
