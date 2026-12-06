"""Offline audio cue playback package."""

from importlib import import_module
from typing import Any

__all__ = ["AudioCuePlayer"]


def __getattr__(name: str) -> Any:
    if name == "AudioCuePlayer":
        value = getattr(import_module("app.audio.cue_player"), "AudioCuePlayer")
        globals()[name] = value
        return value
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
