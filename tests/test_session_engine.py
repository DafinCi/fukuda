"""Tests for FST session state machine, clinical classification, and metrics aggregation."""

import math

import pytest

from app.config import load_config
from app.core.session_engine import (
    FSTSessionEngine,
    classify_clinical_flag,
    classify_rotation_direction,
)
from app.models.domain import Landmark2D, OrientationSample, PoseFrame


def _pose(
    t: float,
    left_lift: float = 0.0,
    right_lift: float = 0.0,
    hip_x: float = 0.5,
    scale: float = 1.0,
    ankle_vis: float = 0.95,
    torso_scale: float | None = None,
) -> PoseFrame:
    t_scale = scale if torso_scale is None else torso_scale
    shoulder_y = 0.15 + 0.12 * scale
    hip_y = shoulder_y + 0.23 * t_scale
    knee_y = hip_y + 0.18 * scale
    ankle_y = hip_y + 0.35 * scale
    lm = {
        "nose": Landmark2D(hip_x, 0.15, 0.0, 0.95),
        "left_ear": Landmark2D(hip_x + 0.03, 0.15, 0.0, 0.95),
        "right_ear": Landmark2D(hip_x - 0.03, 0.15, 0.0, 0.95),
        "left_shoulder": Landmark2D(hip_x + 0.08, shoulder_y, 0.0, 0.95),
        "right_shoulder": Landmark2D(hip_x - 0.08, shoulder_y, 0.0, 0.95),
        "left_hip": Landmark2D(hip_x + 0.06, hip_y, 0.0, 0.95),
        "right_hip": Landmark2D(hip_x - 0.06, hip_y, 0.0, 0.95),
        "left_knee": Landmark2D(hip_x + 0.06, knee_y - left_lift * 0.8, 0.0, 0.95),
        "right_knee": Landmark2D(hip_x - 0.06, knee_y - right_lift * 0.8, 0.0, 0.95),
        "left_ankle": Landmark2D(hip_x + 0.06, ankle_y - left_lift, 0.0, ankle_vis),
        "right_ankle": Landmark2D(hip_x - 0.06, ankle_y - right_lift, 0.0, ankle_vis),
    }
    return PoseFrame(timestamp_s=t, landmarks=lm, frame_width=640, frame_height=480)


def _calibrate(engine: FSTSessionEngine, start_t: float = 0.0) -> float:
    engine.start_calibration(start_t)
    t = start_t
    for i in range(32):
        t = start_t + i * 0.1
        _, event = engine.process_frame(
            _pose(t),
            OrientationSample(t, 0.0, 0.0, 0.95, "camera_pose"),
            t,
        )
        if event == "calibration_done":
            return t
    raise AssertionError("Calibration did not finish within expected window")


def test_clinical_and_direction_boundary_contracts():
    assert classify_rotation_direction(-4.9) == "Netral"
    assert classify_rotation_direction(4.9) == "Netral"
    assert classify_rotation_direction(0.0) == "Netral"
    assert classify_rotation_direction(-5.0) == "Kiri"
    assert classify_rotation_direction(5.0) == "Kanan"
    assert classify_rotation_direction(float("nan")) == "Netral"

    assert classify_clinical_flag(29.9, step_count=50, target_steps=50) == "Normal"
    assert classify_clinical_flag(-29.9, step_count=50, target_steps=50) == "Normal"
    assert (
        classify_clinical_flag(-30.0, step_count=50, target_steps=50)
        == "Deviasi Signifikan"
    )
    assert (
        classify_clinical_flag(30.0, step_count=50, target_steps=50)
        == "Deviasi Signifikan"
    )
    assert classify_clinical_flag(5.0, step_count=32, target_steps=50) == "Tidak Lengkap"
    assert classify_clinical_flag(0.0, step_count=0, target_steps=50) == "Tidak Lengkap"

    with pytest.raises(ValueError):
        classify_rotation_direction(10.0, neutral_deadzone_deg=-1.0)
    with pytest.raises(ValueError):
        classify_clinical_flag(10.0, 50, 50, threshold_deg=0.0)


def test_engine_locks_snapshot_at_target_steps_and_ignores_post_completion_movement():
    cfg = load_config()
    engine = FSTSessionEngine(cfg)
    assert engine.state == "IDLE"
    assert engine.get_summary() is None
    assert engine.get_calibration_baseline() is None

    engine.begin_precheck(
        participant_height_cm=170.0, sensor_mode="camera_pose", target_steps=4
    )
    assert engine.state == "PRECHECK"

    t = _calibrate(engine, 0.0) + 0.1
    assert engine.state == "RUNNING"
    assert engine.get_calibration_baseline() is not None

    events = []
    for i in range(4):
        is_left = i % 2 == 0
        for lift in (0.0, 0.08, 0.0):
            _, ev = engine.process_frame(
                _pose(
                    t,
                    left_lift=lift if is_left else 0.0,
                    right_lift=0.0 if is_left else lift,
                    hip_x=0.5 + 0.01 * i,
                ),
                OrientationSample(
                    t,
                    yaw_deg=9.0 * (i + 1),
                    tilt_deg=-2.0 if is_left else 4.0,
                    confidence=0.95,
                    source="camera_pose",
                ),
                t,
            )
            if ev:
                events.append(ev)
            t += 0.15

    assert "completed" in events
    assert "halfway" not in events  # target_steps < 10 must not emit halfway
    assert engine.state == "REVIEW"

    locked = engine.get_summary()
    assert locked is not None
    assert locked.completion_status == "completed"
    assert locked.step_count == 4
    assert locked.final_yaw_deg == pytest.approx(36.0)
    assert locked.rotation_direction == "Kanan"
    assert locked.clinical_flag == "Deviasi Signifikan"
    assert locked.mean_abs_tilt_deg > abs(locked.mean_tilt_deg)

    # Movement after step 4 MUST NOT alter locked snapshot
    live_after, ev_after = engine.process_frame(
        _pose(t + 1.0, left_lift=0.1, hip_x=0.75),
        OrientationSample(
            t + 1.0, yaw_deg=120.0, tilt_deg=25.0, confidence=0.9, source="camera_pose"
        ),
        t + 1.0,
    )
    assert ev_after is None
    assert live_after.state == "REVIEW"
    assert live_after.step_count == 4
    assert engine.get_summary() == locked
    # Calling stop_manual after completion returns locked completed snapshot
    assert engine.stop_manual(t + 2.0) == locked


def test_manual_stop_with_zero_steps_and_zero_duration_is_safe():
    engine = FSTSessionEngine(load_config())
    engine.begin_precheck(
        participant_height_cm=170.0, sensor_mode="camera_pose", target_steps=50
    )
    engine.start_calibration(0.0)
    for i in range(32):
        t = i * 0.1
        engine.process_frame(
            _pose(t), OrientationSample(t, 0.0, 0.0, 0.9, "camera_pose"), t
        )
    summary = engine.stop_manual(now_s=3.1)
    assert engine.state == "REVIEW"
    assert summary.completion_status == "manual_stop"
    assert summary.clinical_flag == "Tidak Lengkap"
    assert summary.step_count == 0
    assert summary.cadence_spm == 0.0
    assert summary.sway_rms_cm == 0.0

    # Immediate stop right at calibration completion (duration_s == 0.0, empty samples)
    engine2 = FSTSessionEngine(load_config())
    engine2.begin_precheck(
        participant_height_cm=170.0, sensor_mode="camera_pose", target_steps=50
    )
    done_t = _calibrate(engine2, 0.0)
    zero_dur_summary = engine2.stop_manual(now_s=done_t)
    assert zero_dur_summary.completion_status == "manual_stop"
    assert zero_dur_summary.clinical_flag == "Tidak Lengkap"
    assert zero_dur_summary.duration_s == 0.0
    assert zero_dur_summary.cadence_spm == 0.0
    assert zero_dur_summary.sway_rms_cm == 0.0
    assert zero_dur_summary.sway_range_cm == 0.0
    assert zero_dur_summary.mean_tilt_deg == 0.0
    assert zero_dur_summary.mean_abs_tilt_deg == 0.0
    assert zero_dur_summary.max_abs_tilt_deg == 0.0
    assert zero_dur_summary.final_yaw_deg == 0.0
    assert zero_dur_summary.max_abs_yaw_deg == 0.0

    # Negative duration due to clock skew must clamp cleanly to 0.0 without ZeroDivisionError
    engine3 = FSTSessionEngine(load_config())
    engine3.begin_precheck(
        participant_height_cm=170.0, sensor_mode="camera_pose", target_steps=50
    )
    done_t3 = _calibrate(engine3, 10.0)
    skewed_summary = engine3.stop_manual(now_s=done_t3 - 0.5)
    assert skewed_summary.duration_s == 0.0
    assert skewed_summary.cadence_spm == 0.0
    assert skewed_summary.sway_rms_cm == 0.0
    assert skewed_summary.clinical_flag == "Tidak Lengkap"


def test_calibration_failure_reverts_to_precheck_and_allows_retry():
    engine = FSTSessionEngine(load_config())
    engine.begin_precheck(participant_height_cm=165.0, sensor_mode="camera_pose")
    engine.start_calibration(0.0)
    assert engine.state == "CALIBRATING"

    # Only 2 valid frames before 3.0s window expires -> calibration_failed
    events = []
    for i in range(32):
        t = i * 0.1
        pose = _pose(t) if i < 2 else None
        live, ev = engine.process_frame(pose, None, t)
        if ev:
            events.append(ev)
        if engine.state == "CALIBRATING":
            assert live.calibration_remaining_s >= 0.0

    assert events == ["calibration_failed"]
    assert engine.state == "PRECHECK"
    assert engine.get_calibration_baseline() is None

    # Retry succeeds
    _calibrate(engine, 10.0)
    assert engine.state == "RUNNING"
    assert engine.get_calibration_baseline() is not None


def test_halfway_cue_emitted_once_and_timeseries_downsampled_at_5hz():
    engine = FSTSessionEngine(load_config())
    engine.begin_precheck(
        participant_height_cm=170.0, sensor_mode="camera_pose", target_steps=10
    )
    t = _calibrate(engine, 0.0) + 0.05

    events = []
    # High-rate frames (20 Hz) during 10 steps -> timeseries must still be <= 5 Hz (>= 0.2s apart)
    for step_idx in range(10):
        is_left = step_idx % 2 == 0
        for lift in (0.0, 0.02, 0.08, 0.04, 0.0, 0.0):
            _, ev = engine.process_frame(
                _pose(
                    t,
                    left_lift=lift if is_left else 0.0,
                    right_lift=0.0 if is_left else lift,
                ),
                OrientationSample(
                    t,
                    yaw_deg=-1.5 * (step_idx + 1),
                    tilt_deg=-1.0,
                    confidence=0.95,
                    source="camera_pose",
                ),
                t,
            )
            if ev is not None:
                events.append((step_idx + 1, ev))
            t += 0.05

    assert [ev for _, ev in events] == ["halfway", "completed"]
    assert events[0][0] == 5

    summary = engine.get_summary()
    assert summary is not None
    assert summary.clinical_flag == "Normal"
    assert summary.rotation_direction == "Kiri"
    assert len(summary.timeseries) >= 2
    for prev, curr in zip(summary.timeseries, summary.timeseries[1:]):
        assert (curr.t - prev.t) >= 0.2 - 1e-6


def test_anatomical_sway_sign_forward_shift_and_quality_notes():
    engine = FSTSessionEngine(load_config())
    engine.begin_precheck(
        participant_height_cm=170.0, sensor_mode="camera_aruco", target_steps=6
    )
    t = _calibrate(engine, 0.0) + 0.1
    baseline = engine.get_calibration_baseline()
    assert baseline is not None

    # Step 1 & 2: move hip toward image right (hip_x = 0.55 -> anatomical Left -> negative sway_cm)
    # and torso grows by 1.2x (stepped closer -> positive est_forward_shift_cm), with ArUco fallback
    for i in range(2):
        is_left = i % 2 == 0
        for lift in (0.0, 0.08, 0.0):
            live, _ = engine.process_frame(
                _pose(
                    t,
                    left_lift=lift if is_left else 0.0,
                    right_lift=0.0 if is_left else lift,
                    hip_x=0.55,
                    torso_scale=1.2,
                ),
                OrientationSample(t, -6.0, -1.0, 0.85, "camera_pose"),
                t,
                aruco_fallback_used=True,
            )
            t += 0.15
    assert live.sway_cm < 0.0
    assert live.fallback_active is True
    assert len(live.quality_warnings) >= 1

    # Step 3..6: move hip toward image left (hip_x = 0.45 -> anatomical Right -> positive sway_cm)
    # and crop ankles to trigger knee fallback
    for i in range(2, 6):
        is_left = i % 2 == 0
        for lift in (0.0, 0.08, 0.0):
            live, _ = engine.process_frame(
                _pose(
                    t,
                    left_lift=lift if is_left else 0.0,
                    right_lift=0.0 if is_left else lift,
                    hip_x=0.45,
                    ankle_vis=0.05,
                    torso_scale=1.2,
                ),
                OrientationSample(t, 8.0, 1.0, 0.9, "camera_aruco"),
                t,
                aruco_fallback_used=False,
            )
            t += 0.15

    summary = engine.get_summary()
    assert summary is not None
    assert summary.completion_status == "completed"
    # Final hip_x=0.45 -> (0.5 - 0.45) * 640 * cm_per_px > 0 (anatomical Right)
    expected_lat = (0.5 - 0.45) * 640.0 * baseline.cm_per_px
    assert summary.est_lateral_shift_cm == pytest.approx(expected_lat, rel=1e-4)
    assert summary.sway_range_cm == pytest.approx(2.0 * abs(expected_lat), rel=1e-4)
    assert summary.sway_rms_cm > 0.0
    # Torso grew 1.2x -> 300 * (1 - 1/1.2) = 50 cm forward
    assert summary.est_forward_shift_cm == pytest.approx(50.0, rel=1e-3)
    assert "ArUco" in summary.quality_notes
    assert "lutut" in summary.quality_notes.lower()


def test_state_guards_cancel_and_missing_frames_resilience():
    cfg = load_config()
    engine = FSTSessionEngine(cfg)

    with pytest.raises(ValueError):
        engine.begin_precheck(participant_height_cm=0.0, sensor_mode="camera_pose")
    with pytest.raises(ValueError):
        engine.begin_precheck(participant_height_cm=170.0, sensor_mode="")
    with pytest.raises(ValueError):
        engine.begin_precheck(
            participant_height_cm=170.0, sensor_mode="camera_pose", target_steps=0
        )

    with pytest.raises(RuntimeError):
        engine.start_calibration(0.0)
    with pytest.raises(RuntimeError):
        engine.stop_manual(0.0)

    engine.begin_precheck(participant_height_cm=170.0, sensor_mode="camera_pose")
    t = _calibrate(engine, 0.0) + 0.1

    # Drop frames + non-finite inputs during RUNNING must not corrupt accumulators
    engine.process_frame(None, None, t)
    engine.process_frame(
        _pose(t + 0.1),
        OrientationSample(t + 0.1, float("nan"), float("inf"), 0.5, "camera_pose"),
        t + 0.1,
    )
    engine.process_frame(
        _pose(t + 0.2),
        OrientationSample(t + 0.2, 12.0, -3.0, 0.9, "camera_pose"),
        t + 0.2,
    )
    summary = engine.stop_manual(t + 0.3)
    assert summary.final_yaw_deg == pytest.approx(12.0)
    assert summary.mean_tilt_deg == pytest.approx(-3.0)
    assert summary.sway_rms_cm == pytest.approx(0.0)
    assert summary.quality_notes == ""

    # cancel() resets state machine cleanly to IDLE and restores default target_steps
    engine.begin_precheck(
        participant_height_cm=170.0, sensor_mode="camera_pose", target_steps=12
    )
    engine.cancel()
    assert engine.state == "IDLE"
    assert engine.get_summary() is None
    assert engine.get_calibration_baseline() is None
    idle_live, idle_ev = engine.process_frame(_pose(5.0), None, 5.0)
    assert idle_live.state == "IDLE"
    assert idle_live.target_steps == cfg.target_steps
    assert idle_ev is None
    with pytest.raises(RuntimeError):
        engine.start_calibration(5.0)
