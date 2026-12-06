"""PySide6 clinical user interface package for Fukuda Stepping Test."""

from importlib import import_module
from typing import Any

__all__ = ["MainWindow"]


def __getattr__(name: str) -> Any:
    if name == "MainWindow":
        value = getattr(import_module("app.ui.main_window"), "MainWindow")
        globals()[name] = value
        return value
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
