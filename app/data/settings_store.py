"""Atomic JSON persistence for operator camera, sensor, and test preferences."""

from dataclasses import asdict
import json
from pathlib import Path
from typing import Any

from app.core.clinical_criteria import normalize_protocol_steps
from app.models.domain import UserSettings

_VALID_ROTATIONS = {0, 90, 180, 270}
_VALID_SENSOR_MODES = {"camera_pose", "camera_aruco"}
_VALID_LENS_PROFILES = {"auto", "webcam", "phone"}
_VALID_SENSITIVITIES = {"standard", "low_lift"}
_SETTINGS_VERSION = 2


def _coerce_settings(raw: Any) -> UserSettings:
    if not isinstance(raw, dict):
        return UserSettings()

    defaults = UserSettings()

    def _int(key: str, default: int, *, min_v: int, max_v: int) -> int:
        val = raw.get(key, default)
        if isinstance(val, bool):
            return default
        try:
            iv = int(val)
        except (TypeError, ValueError):
            return default
        return iv if min_v <= iv <= max_v else default

    cam_idx = _int("camera_index", defaults.camera_index, min_v=0, max_v=99)
    rot_raw = _int("rotation_deg", defaults.rotation_deg, min_v=0, max_v=270)
    rot_deg = rot_raw if rot_raw in _VALID_ROTATIONS else defaults.rotation_deg
    schema_version = _int("settings_version", 1, min_v=1, max_v=999)
    raw_target = raw.get("target_steps")
    if schema_version < _SETTINGS_VERSION and (
        raw_target is None
        or (not isinstance(raw_target, bool) and raw_target == 50)
    ):
        target_steps = defaults.target_steps
    else:
        target_steps = normalize_protocol_steps(
            _int("target_steps", defaults.target_steps, min_v=1, max_v=500)
        )

    def _choice(key: str, valid: set[str], default: str) -> str:
        val = raw.get(key, default)
        if not isinstance(val, str):
            return default
        cleaned = val.strip().lower()
        return cleaned if cleaned in valid else default

    return UserSettings(
        camera_index=cam_idx,
        rotation_deg=rot_deg,
        unmirror_input=bool(raw.get("unmirror_input", defaults.unmirror_input)),
        preview_mirror=bool(raw.get("preview_mirror", defaults.preview_mirror)),
        sensor_mode=_choice("sensor_mode", _VALID_SENSOR_MODES, defaults.sensor_mode),
        lens_profile=_choice("lens_profile", _VALID_LENS_PROFILES, defaults.lens_profile),
        auto_start_enabled=bool(raw.get("auto_start_enabled", defaults.auto_start_enabled)),
        target_steps=target_steps,
        muted=bool(raw.get("muted", defaults.muted)),
        step_sensitivity=_choice("step_sensitivity", _VALID_SENSITIVITIES, defaults.step_sensitivity),
    )


class SettingsStore:
    """Load and atomically persist ``UserSettings`` to a local JSON file."""

    def __init__(self, path: Path) -> None:
        self.path = Path(path)

    def load(self) -> UserSettings:
        """Load persisted settings, falling back cleanly to defaults if missing or corrupt."""
        if not self.path.exists() or not self.path.is_file():
            return UserSettings()
        try:
            data = json.loads(self.path.read_text(encoding="utf-8"))
        except Exception:
            return UserSettings()
        return _coerce_settings(data)

    def save(self, settings: UserSettings) -> None:
        """Atomically persist ``UserSettings`` to ``self.path``."""
        clean = _coerce_settings(
            {**asdict(settings), "settings_version": _SETTINGS_VERSION}
        )
        payload = asdict(clean)
        payload["settings_version"] = _SETTINGS_VERSION
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp_path = self.path.with_suffix(".json.tmp")
        tmp_path.write_text(
            json.dumps(payload, indent=2, sort_keys=True),
            encoding="utf-8",
        )
        tmp_path.replace(self.path)
