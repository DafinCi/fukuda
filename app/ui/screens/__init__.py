"""Five clinical workflow screens for the Fukuda Stepping Test desktop app."""

from importlib import import_module
from typing import Any

_EXPORTS: dict[str, tuple[str, str]] = {
    "HistoryScreen": ("app.ui.screens.history_screen", "HistoryScreen"),
    "ParticipantScreen": ("app.ui.screens.participant_screen", "ParticipantScreen"),
    "PrepScreen": ("app.ui.screens.prep_screen", "PrepScreen"),
    "ReviewScreen": ("app.ui.screens.review_screen", "ReviewScreen"),
    "TestScreen": ("app.ui.screens.test_screen", "TestScreen"),
}

__all__ = list(_EXPORTS)


def __getattr__(name: str) -> Any:
    target = _EXPORTS.get(name)
    if target is None:
        raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
    module_name, attr_name = target
    value = getattr(import_module(module_name), attr_name)
    globals()[name] = value
    return value
