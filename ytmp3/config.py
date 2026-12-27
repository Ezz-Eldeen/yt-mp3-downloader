"""The one setting there is: where music goes. Shared by the GUI, CLI and MCP server."""

from __future__ import annotations

import json
import os
from pathlib import Path

DEFAULT_MUSIC_DIR = Path.home() / "Music" / "yt-mp3"


def _config_file() -> Path:
    return Path(os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config") / "ytmp3" / "config.json"


def load_music_dir() -> Path:
    try:
        return Path(json.loads(_config_file().read_text(encoding="utf-8"))["music_dir"])
    except (OSError, ValueError, KeyError, TypeError):
        return DEFAULT_MUSIC_DIR


def save_music_dir(path: Path) -> None:
    file = _config_file()
    file.parent.mkdir(parents=True, exist_ok=True)
    file.write_text(json.dumps({"music_dir": str(path)}, indent=2), encoding="utf-8")
