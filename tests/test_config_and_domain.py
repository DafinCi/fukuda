from dataclasses import FrozenInstanceError
from pathlib import Path

import pytest

from app.config import load_config
from app.models.domain import (
    CLINICAL_DISCLAIMER_ID,
    CalibrationBaseline,
    Landmark2D,
    LiveMetrics,
    OrientationSample,
    Participant,
    PoseFrame,
    PrecheckStatus,
    TestSessionRecord,
    TestSummary,
    TimeseriesPoint,
)


def test_load_config_defaults_and_separated_data_dir(tmp_path: Path):
    cfg = load_config(base_dir=tmp_path)
    assert cfg.data_dir == tmp_path / "data"
    assert cfg.db_path == tmp_path / "data" / "fukuda.db"
    assert cfg.app_dir == tmp_path / "app"
    assert cfg.assets_dir == tmp_path / "app" / "assets"
    assert cfg.exports_dir == tmp_path / "data" / "exports"
    assert cfg.logs_dir == tmp_path / "data" / "logs"
    assert cfg.model_path == tmp_path / "app" / "assets" / "models" / "pose_landmarker_full.task"
    assert cfg.audio_dir == tmp_path / "app" / "assets" / "audio"
    assert cfg.target_steps == 100
    assert cfg.calibration_duration_s == 3.0
    assert cfg.yaw_neutral_deadzone_deg == 5.0
    assert cfg.yaw_clinical_threshold_deg == 30.0
    assert cfg.aruco_marker_size_m == 0.14
    assert cfg.enable_imu_ui is False
    assert cfg.auto_start_hold_s == 3.0
    assert cfg.auto_start_settle_s == 0.4
    assert cfg.auto_start_step_out_s == 1.0
    assert cfg.auto_start_stillness_ratio == 0.04


def test_ensure_data_dirs_creates_subdirectories(tmp_path: Path):
    cfg = load_config(base_dir=tmp_path)
    cfg.ensure_data_dirs()
    assert cfg.data_dir.is_dir()
    assert cfg.exports_dir.is_dir()
    assert cfg.logs_dir.is_dir()


def test_load_config_default_base_dir_points_to_repo_root():
    cfg = load_config()
    expected_root = Path(__file__).resolve().parent.parent
    assert cfg.base_dir == expected_root
    assert cfg.app_dir == expected_root / "app"


def test_domain_models_and_disclaimer():
    p = Participant(nim="220101", full_name="Budi", age=21, gender="L", height_cm=170.0)
    s = OrientationSample(
        timestamp_s=1.0,
        yaw_deg=-12.5,
        tilt_deg=2.0,
        confidence=0.9,
        source="camera_pose",
    )
    assert p.height_cm == 170.0
    assert p.created_at == ""
    assert p.updated_at == ""
    assert s.yaw_deg == -12.5
    assert "bukan diagnosis" in CLINICAL_DISCLAIMER_ID.lower()


def test_all_domain_dataclasses_are_frozen_and_constructible():
    lm = Landmark2D(x=0.5, y=0.4, z=-0.1, visibility=0.99)
    pose = PoseFrame(
        timestamp_s=0.1,
        landmarks={"nose": lm},
        frame_width=1280,
        frame_height=720,
    )
    precheck = PrecheckStatus(
        full_body_visible=True,
        centered=True,
        scale_ok=True,
        lighting_ok=True,
        aruco_visible=None,
        ready=True,
        messages=(),
    )
    baseline = CalibrationBaseline(
        participant_height_cm=170.0,
        height_px=500.0,
        torso_px=180.0,
        leg_length_px=250.0,
        thigh_length_px=130.0,
        cm_per_px=0.34,
        baseline_hip_center_x=0.5,
        baseline_yaw_deg=0.0,
        baseline_tilt_deg=0.0,
        sample_count=30,
    )
    live = LiveMetrics(
        state="RUNNING",
        step_count=10,
        target_steps=50,
        elapsed_s=6.5,
        calibration_remaining_s=0.0,
        yaw_deg=5.0,
        tilt_deg=1.0,
        sway_cm=2.5,
        rotation_direction="Kanan",
        fallback_active=False,
        quality_warnings=(),
    )
    point = TimeseriesPoint(t=1.0, yaw=2.5, tilt=0.5, sway_cm=1.2, steps=2)
    summary = TestSummary(
        sensor_mode="camera_pose",
        completion_status="completed",
        target_steps=50,
        step_count=50,
        duration_s=35.0,
        cadence_spm=85.7,
        final_yaw_deg=18.0,
        max_abs_yaw_deg=22.0,
        rotation_direction="Kanan",
        clinical_flag="normal",
        mean_tilt_deg=0.8,
        mean_abs_tilt_deg=1.1,
        max_abs_tilt_deg=2.4,
        sway_range_cm=4.0,
        sway_rms_cm=1.5,
        est_lateral_shift_cm=3.2,
        est_forward_shift_cm=10.5,
        quality_notes="",
        timeseries=(point,),
    )
    record = TestSessionRecord(
        id=1,
        participant_nim="220101",
        participant_name="Budi",
        participant_age=21,
        participant_gender="L",
        participant_height_cm=170.0,
        tested_at="2026-12-04T15:00:00",
        summary=summary,
        examiner_notes="Stabil",
    )

    assert pose.landmarks["nose"].visibility == 0.99
    assert precheck.ready is True
    assert baseline.sample_count == 30
    assert live.step_count == 10
    assert record.summary.timeseries[0].steps == 2

    with pytest.raises(FrozenInstanceError):
        point.yaw = 99.0  # type: ignore[misc]


def test_precheck_status_aruco_diagnostic_fields_default_to_none():
    st_default = PrecheckStatus(
        full_body_visible=True,
        centered=True,
        scale_ok=True,
        lighting_ok=True,
        aruco_visible=False,
        ready=False,
        messages=("msg",),
    )
    assert st_default.aruco_issue is None
    assert st_default.aruco_detected_id is None

    st_diag = PrecheckStatus(
        full_body_visible=True,
        centered=True,
        scale_ok=True,
        lighting_ok=True,
        aruco_visible=False,
        ready=False,
        messages=("msg",),
        aruco_issue="wrong_id",
        aruco_detected_id=5,
    )
    assert st_diag.aruco_issue == "wrong_id"
    assert st_diag.aruco_detected_id == 5


def test_new_config_defaults_user_settings_and_focal_estimation():
    from app.models.domain import UserSettings
    from app.sensors.base import (
        SUPPORTED_LENS_PROFILES,
        circular_mean_deg,
        estimate_focal_px,
    )

    cfg = load_config()
    assert cfg.start_countdown_duration_s == 6.0
    assert cfg.lens_profile == "auto"
    assert cfg.step_sensitivity == "standard"

    us = UserSettings()
    assert us.camera_index == 0
    assert us.rotation_deg == 0
    assert us.unmirror_input is False
    assert us.preview_mirror is False
    assert us.sensor_mode == "camera_pose"
    assert us.lens_profile == "auto"
    assert us.auto_start_enabled is False
    assert us.target_steps == 100
    assert us.muted is False
    assert us.step_sensitivity == "standard"
    with pytest.raises(FrozenInstanceError):
        us.muted = True  # type: ignore[misc]

    assert SUPPORTED_LENS_PROFILES == ("auto", "webcam", "phone")
    assert estimate_focal_px(1280, 720, "auto") == pytest.approx(
        estimate_focal_px(1280, 720, "webcam")
    )
    assert estimate_focal_px(720, 1280, "auto") == pytest.approx(
        estimate_focal_px(720, 1280, "phone")
    )
    assert estimate_focal_px(1280, 720, "webcam") > estimate_focal_px(1280, 720, "phone")
    with pytest.raises(ValueError):
        estimate_focal_px(1280, 720, "fisheye")

    assert abs(abs(circular_mean_deg([179.0, -179.0])) - 180.0) < 0.5
    assert circular_mean_deg([]) == 0.0


def test_settings_store_persistence_clamping_corrupt_fallback_and_angle_formatter(tmp_path: Path):
    from app.data.settings_store import SettingsStore
    from app.models.domain import UserSettings
    from app.ui.styles import format_clinical_angle_deg

    settings_path = tmp_path / "data" / "settings.json"
    store = SettingsStore(settings_path)

    # Missing file -> defaults
    assert store.load() == UserSettings()

    # Round-trip save & load (locked to standard 50/100 medical protocols)
    custom = UserSettings(
        camera_index=1,
        rotation_deg=90,
        unmirror_input=True,
        preview_mirror=True,
        sensor_mode="camera_aruco",
        lens_profile="phone",
        auto_start_enabled=True,
        target_steps=100,
        muted=True,
        step_sensitivity="low_lift",
    )
    store.save(custom)
    assert store.load() == custom

    # Legacy v1 settings.json (no settings_version, target_steps: 50) migrates 1x to 100
    settings_path.write_text(
        '{"camera_index": 1, "sensor_mode": "camera_aruco", "target_steps": 50}',
        encoding="utf-8",
    )
    migrated = store.load()
    assert migrated.target_steps == 100
    assert migrated.camera_index == 1
    assert migrated.sensor_mode == "camera_aruco"

    # Explicit save of 50 steps writes settings_version >= 2 and is preserved on reload
    store.save(UserSettings(target_steps=50))
    assert store.load().target_steps == 50

    # Legacy non-standard step counts normalize to nearest standard protocol (50 or 100)
    store.save(UserSettings(target_steps=30))
    assert store.load().target_steps == 50
    store.save(UserSettings(target_steps=120))
    assert store.load().target_steps == 100

    # Corrupt JSON -> defaults cleanly without raising
    settings_path.write_text("{corrupt json", encoding="utf-8")
    assert store.load() == UserSettings()

    # Out-of-range / invalid values -> sanitized to safe defaults
    settings_path.write_text(
        '{"settings_version": 2, "camera_index": -3, "rotation_deg": 45, "target_steps": -5, '
        '"sensor_mode": "bad", "lens_profile": "wide", "step_sensitivity": "fast"}',
        encoding="utf-8",
    )
    sanitized = store.load()
    assert sanitized.camera_index == 0
    assert sanitized.rotation_deg == 0
    assert sanitized.target_steps == 100
    assert sanitized.sensor_mode == "camera_pose"
    assert sanitized.lens_profile == "auto"
    assert sanitized.step_sensitivity == "standard"

    # Boundary-safe clinical angle formatter
    assert format_clinical_angle_deg(29.96) == "+29.96°"
    assert format_clinical_angle_deg(-29.96) == "-29.96°"
    assert format_clinical_angle_deg(-4.96) == "-4.96°"
    assert format_clinical_angle_deg(4.95) == "+4.95°"
    assert format_clinical_angle_deg(4.996) == "+4.99°"
    assert format_clinical_angle_deg(-29.996) == "-29.99°"
    assert format_clinical_angle_deg(30.0) == "+30.0°"
    assert format_clinical_angle_deg(-12.34) == "-12.3°"
    assert format_clinical_angle_deg(-0.0) == "+0.0°"


