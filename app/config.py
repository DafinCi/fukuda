"""Application path resolution and clinical configuration."""

from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True)
class AppConfig:
    """Immutable application paths and clinical test thresholds."""

    base_dir: Path
    app_dir: Path
    data_dir: Path
    assets_dir: Path
    db_path: Path
    exports_dir: Path
    logs_dir: Path
    model_path: Path
    audio_dir: Path
    target_steps: int = 100
    calibration_duration_s: float = 3.0
    yaw_neutral_deadzone_deg: float = 5.0
    yaw_clinical_threshold_deg: float = 30.0
    aruco_marker_size_m: float = 0.14
    enable_imu_ui: bool = False
    auto_start_hold_s: float = 3.0
    auto_start_settle_s: float = 0.4
    auto_start_step_out_s: float = 1.0
    auto_start_stillness_ratio: float = 0.04
    start_countdown_duration_s: float = 6.0
    lens_profile: str = "auto"
    step_sensitivity: str = "standard"

    def ensure_data_dirs(self) -> None:
        """Create writable runtime directories for SQLite, exports, and logs."""
        for directory in (self.data_dir, self.exports_dir, self.logs_dir):
            directory.mkdir(parents=True, exist_ok=True)


def load_config(base_dir: Path | None = None) -> AppConfig:
    """Resolve application and data paths relative to ``base_dir`` (or repo root)."""
    resolved_base = (
        base_dir if base_dir is not None else Path(__file__).resolve().parent.parent
    ).resolve()
    app_dir = resolved_base / "app"
    data_dir = resolved_base / "data"
    assets_dir = app_dir / "assets"

    return AppConfig(
        base_dir=resolved_base,
        app_dir=app_dir,
        data_dir=data_dir,
        assets_dir=assets_dir,
        db_path=data_dir / "fukuda.db",
        exports_dir=data_dir / "exports",
        logs_dir=data_dir / "logs",
        model_path=assets_dir / "models" / "pose_landmarker_full.task",
        audio_dir=assets_dir / "audio",
    )


def ensure_data_dirs(config: AppConfig | None = None) -> AppConfig:
    """Ensure runtime data directories exist and return the active configuration."""
    cfg = config if config is not None else load_config()
    cfg.ensure_data_dirs()
    return cfg
