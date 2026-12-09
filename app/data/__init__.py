"""SQLite persistence and export helpers for the FST application."""

from importlib import import_module
from typing import Any

_EXPORTS: dict[str, tuple[str, str]] = {
    "Database": ("app.data.database", "Database"),
    "ParticipantRepository": ("app.data.database", "ParticipantRepository"),
    "SessionRepository": ("app.data.database", "SessionRepository"),
    "SettingsStore": ("app.data.settings_store", "SettingsStore"),
    "normalize_nim": ("app.data.database", "normalize_nim"),
    "export_sessions_csv": ("app.data.exporter", "export_sessions_csv"),
    "export_sessions_xlsx": ("app.data.exporter", "export_sessions_xlsx"),
    "sanitize_spreadsheet_cell": ("app.data.exporter", "sanitize_spreadsheet_cell"),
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
