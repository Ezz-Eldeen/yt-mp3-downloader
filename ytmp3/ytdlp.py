"""Shared yt-dlp settings."""

from __future__ import annotations

import os
import re


class _Silent:
    """Keeps yt-dlp off stdout, which the MCP server uses for its protocol."""

    def debug(self, message):
        pass

    info = warning = error = debug


def base_options() -> dict:
    options = {
        "quiet": True,
        "noprogress": True,
        "logger": _Silent(),
        "js_runtimes": {"deno": {}, "node": {}},
    }
    # For age-restricted videos or when YouTube asks to "confirm you're not a bot".
    if browser := os.environ.get("YTMP3_COOKIES_FROM_BROWSER"):
        options["cookiesfrombrowser"] = (browser,)
    return options


def error_text(error: Exception) -> str:
    """A yt-dlp error without colour codes and the "ERROR: [youtube] id:" prefix."""
    text = re.sub(r"\x1b\[[\d;]*m", "", str(error))
    text = re.sub(r"^ERROR:\s*(?:\[[^\]]+\]\s*(?:[\w@-]+:\s*)?)?", "", text)
    return text.splitlines()[0] if text else type(error).__name__
