"""Core camera capture, calibration, pose inference, precheck, session, and step counting utilities."""

from importlib import import_module
from typing import Any

_EXPORTS: dict[str, tuple[str, str]] = {
    "AutoStartTracker": ("app.core.auto_start", "AutoStartTracker"),
    "CalibrationEngine": ("app.core.calibration", "CalibrationEngine"),
    "CameraDevice": ("app.core.camera", "CameraDevice"),
    "CameraStream": ("app.core.camera", "CameraStream"),
    "FSTSessionEngine": ("app.core.session_engine", "FSTSessionEngine"),
    "OfflinePoseDetector": ("app.core.pose_detector", "OfflinePoseDetector"),
    "PreTestChecker": ("app.core.precheck", "PreTestChecker"),
    "StepCounter": ("app.core.step_counter", "StepCounter"),
    "classify_clinical_flag": ("app.core.clinical_criteria", "classify_clinical_flag"),
    "classify_displacement_flag": ("app.core.clinical_criteria", "classify_displacement_flag"),
    "classify_rotation_direction": ("app.core.session_engine", "classify_rotation_direction"),
    "compute_total_displacement_cm": ("app.core.clinical_criteria", "compute_total_displacement_cm"),
    "draw_pose_overlay": ("app.core.pose_overlay", "draw_pose_overlay"),
    "interpret_test_summary": ("app.core.clinical_criteria", "interpret_test_summary"),
    "list_cameras": ("app.core.camera", "list_cameras"),
    "normalize_protocol_steps": ("app.core.clinical_criteria", "normalize_protocol_steps"),
    "resolve_clinical_thresholds": ("app.core.clinical_criteria", "resolve_clinical_thresholds"),
    "transform_frame": ("app.core.camera", "transform_frame"),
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
