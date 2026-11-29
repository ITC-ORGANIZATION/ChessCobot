"""Load ``config.yaml`` with safe defaults.

The rest of the AI process must never hardcode paths, camera indexes or ports.
Everything is read through :func:`load_config` so the same code runs on Windows
and Linux.

Usage::

    python config_loader.py            # prints the merged configuration
"""

from __future__ import annotations

import copy
import re
import sys
from pathlib import Path
from typing import Any, Dict

try:  # PyYAML is part of the deployment environment, keep the import friendly
    import yaml
except Exception:  # pragma: no cover - only hit on a broken install
    yaml = None


BASE_DIR = Path(__file__).resolve().parents[1]

DEFAULT_CONFIG: Dict[str, Any] = {
    "models": {
        "corners": {"path": "models/corners.pt", "confidence_threshold": 0.5},
        "pieces": {"path": "models/pieces.pt", "confidence_threshold": 0.5},
        "hand": {"path": "models/hand.pt", "confidence_threshold": 0.5},
    },
    "resources": {
        "board_images": "resources",
        "piece_images": "resources/pieces",
        "sample_data": "resources/ChessRender360/rgb",
    },
    "processing": {"output_size": [640, 640], "edge_threshold": 20},
    "camera": {
        "backend": "auto",
        "index_windows": 1,
        "index_linux": 0,
        "probe_max_index": 5,
        "open_timeout_ms": 10000,
        "read_timeout_ms": 1500,
        "probe_timeout_ms": 9000,
        "probe_total_timeout_ms": 30000,
        "native": {"width": 1920, "height": 1080},
        "ai": {"width": 640, "height": 480},
        "fps": 30,
        "fourcc": "MJPG",
        "stream_width": 1280,
        "rotate": 180,
    },
    "engine": {
        "path_windows": r"D:\Workspaces\chess - Copy\stockfish\stockfish-windows-x86-64-avx2.exe",
        "path_linux": "/usr/local/bin/stockfish",
        "think_ms": 2000,
    },
    "server": {"host": "0.0.0.0", "port": 8000},
    "recording": {
        "enabled": False,
        "output_dir": "data/recordings",
        "width": 1920,
        "height": 1080,
        "fps": 15,
        "codec": "mp4v",
        "dump_frames": False,
        "dump_interval": 1,
        "queue_size": 8,
    },
    "middleware": {"host": "127.0.0.1", "port": 8080},
    "calibration": {"timeout_s": 0},
    "game": {"confirm_timeout_s": 30},
    "vision": {
        "detect_interval_ms": 250,
        "calibration_interval_ms": 400,
        "idle_fps": 30,
        "motion_threshold": 2.0,
        "heartbeat_s": 2.0,
    },
    "debug": {"show_windows": False},
}


def _deep_merge(base: Dict[str, Any], override: Any) -> Dict[str, Any]:
    """Return a new dict where ``override`` wins, recursively for dicts."""

    out = copy.deepcopy(base)
    if not isinstance(override, dict):
        return out
    for key, value in override.items():
        if isinstance(value, dict) and isinstance(out.get(key), dict):
            out[key] = _deep_merge(out[key], value)
        else:
            out[key] = copy.deepcopy(value)
    return out


def load_config(path: str | Path | None = None) -> Dict[str, Any]:
    """Load YAML and merge it over :data:`DEFAULT_CONFIG`.

    A missing file is not fatal: the defaults describe a usable single-camera
    installation, which is exactly what the kiosk needs to boot.
    """

    cfg_path = Path(path) if path is not None else BASE_DIR / "config.yaml"
    if not cfg_path.is_absolute():
        cfg_path = BASE_DIR / cfg_path
    raw: Any = {}
    if cfg_path.exists() and yaml is not None:
        with cfg_path.open("r", encoding="utf-8") as fh:
            raw = yaml.safe_load(fh) or {}
    merged = _deep_merge(DEFAULT_CONFIG, raw)
    merged["_config_path"] = str(cfg_path)
    merged["_base_dir"] = str(BASE_DIR)
    return merged


def resolve_path(value: str | Path, cfg: Dict[str, Any] | None = None) -> Path:
    """Resolve a config path relative to ``ChessRobot/`` (or the given base)."""

    p = Path(value)
    if p.is_absolute():
        return p
    base = Path((cfg or {}).get("_base_dir", BASE_DIR))
    return base / p


def engine_path(cfg: Dict[str, Any]) -> str:
    """Return the Stockfish executable for the current operating system."""

    engine = cfg.get("engine", {})
    key = "path_windows" if sys.platform == "win32" else "path_linux"
    return str(engine.get(key) or engine.get("path_windows") or "stockfish")


def model_path(cfg: Dict[str, Any], name: str) -> Path:
    """Resolve a model path by key (``corners`` / ``pieces`` / ``hand``)."""

    node = cfg.get("models", {}).get(name, {})
    value = node.get("path") if isinstance(node, dict) else node
    if not value:
        value = DEFAULT_CONFIG["models"][name]["path"]
    return resolve_path(value, cfg)


def persist_camera_index(cfg: Dict[str, Any], index: int) -> bool:
    """Write the selected camera index back to ``config.yaml``.

    Only the one line ``index_windows: N`` / ``index_linux: N`` is replaced so
    comments and the rest of the file survive.  Returns ``True`` on success.
    """

    if not isinstance(index, int):
        return False
    raw_path = cfg.get("_config_path")
    if not raw_path:
        return False
    path = Path(raw_path)
    key = "index_windows" if sys.platform == "win32" else "index_linux"
    try:
        text = path.read_text(encoding="utf-8")
    except Exception:
        return False
    pattern = re.compile(rf"^(\s*{key}:\s*)\d+", re.MULTILINE)
    new_text, count = pattern.subn(rf"\g<1>{int(index)}", text, count=1)
    if count == 0:
        return False
    try:
        path.write_text(new_text, encoding="utf-8")
    except Exception as exc:
        print(f"[config] cannot persist camera index: {exc}")
        return False
    cam = cfg.setdefault("camera", {})
    cam[key] = int(index)
    return True


if __name__ == "__main__":  # pragma: no cover - manual smoke test
    import json

    print(json.dumps(load_config(), indent=2, ensure_ascii=False))
