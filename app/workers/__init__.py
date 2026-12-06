"""Background worker threads for real-time camera and CV processing."""

from importlib import import_module
from typing import Any

__all__ = ["VisionWorker"]


def __getattr__(name: str) -> Any:
    if name == "VisionWorker":
        value = getattr(import_module("app.workers.vision_worker"), "VisionWorker")
        globals()[name] = value
        return value
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
