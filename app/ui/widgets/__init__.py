"""Reusable PySide6 visualization widgets."""

from importlib import import_module
from typing import Any

_EXPORTS: dict[str, tuple[str, str]] = {
    "FukudaFloorMapWidget": ("app.ui.widgets.result_tabs", "FukudaFloorMapWidget"),
    "MetricsChart": ("app.ui.widgets.metrics_chart", "MetricsChart"),
    "ResultVisualizationTabs": ("app.ui.widgets.result_tabs", "ResultVisualizationTabs"),
    "VideoCanvas": ("app.ui.widgets.video_canvas", "VideoCanvas"),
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
