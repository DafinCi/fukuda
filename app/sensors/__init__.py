"""Modular orientation sensor abstractions and Phase 1 implementations."""

from importlib import import_module
from typing import Any

_EXPORTS: dict[str, tuple[str, str]] = {
    "ArucoOrientationProvider": ("app.sensors.aruco_provider", "ArucoOrientationProvider"),
    "OrientationProvider": ("app.sensors.base", "OrientationProvider"),
    "PoseOrientationProvider": ("app.sensors.pose_provider", "PoseOrientationProvider"),
    "SUPPORTED_LENS_PROFILES": ("app.sensors.base", "SUPPORTED_LENS_PROFILES"),
    "circular_mean_deg": ("app.sensors.base", "circular_mean_deg"),
    "estimate_focal_px": ("app.sensors.base", "estimate_focal_px"),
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
