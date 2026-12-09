"""Tests for 3-second adaptive calibration and step counting with cropped-body fallback."""

import math

import pytest

from app.core.calibration import CalibrationEngine
from app.core.step_counter import StepCounter
from app.models.domain import CalibrationBaseline, Landmark2D, OrientationSample, PoseFrame


def _standing_pose(
    t: float,
    left_lift: float = 0.0,
    right_lift: float = 0.0,
    ankle_vis: float = 0.95,
    scale: float = 1.0,
    hip_x: float = 0.5,
    head_vis: float = 0.95,
) -> PoseFrame:
    # Vertical height in normalized coords: ear/nose at 0.15, ankle at 0.15 + 0.70*scale
    hip_y = 0.15 + 0.35 * scale
    knee_y = 0.15 + 0.53 * scale
    ankle_y = 0.15 + 0.70 * scale
    lm = {
        "nose": Landmark2D(hip_x, 0.15, 0.0, head_vis),
        "left_ear": Landmark2D(hip_x + 0.03, 0.15, 0.0, head_vis),
        "right_ear": Landmark2D(hip_x - 0.03, 0.15, 0.0, head_vis),
        "left_shoulder": Landmark2D(hip_x + 0.08, 0.15 + 0.12 * scale, 0.0, 0.95),
        "right_shoulder": Landmark2D(hip_x - 0.08, 0.15 + 0.12 * scale, 0.0, 0.95),
        "left_hip": Landmark2D(hip_x + 0.06, hip_y, 0.0, 0.95),
        "right_hip": Landmark2D(hip_x - 0.06, hip_y, 0.0, 0.95),
        "left_knee": Landmark2D(hip_x + 0.06, knee_y - left_lift * 0.8, 0.0, 0.95),
        "right_knee": Landmark2D(hip_x - 0.06, knee_y - right_lift * 0.8, 0.0, 0.95),
        "left_ankle": Landmark2D(hip_x + 0.06, ankle_y - left_lift, 0.0, ankle_vis),
        "right_ankle": Landmark2D(hip_x - 0.06, ankle_y - right_lift, 0.0, ankle_vis),
    }
    return PoseFrame(timestamp_s=t, landmarks=lm, frame_width=640, frame_height=480)


def test_calibration_scales_adaptively_for_short_and_tall_participants():
    for height_cm, scale in [(150.0, 0.8), (185.0, 1.0)]:
        cal = CalibrationEngine(participant_height_cm=height_cm, duration_s=3.0)
        cal.start(0.0)
        for i in range(31):
            t = i * 0.1
            done, remaining = cal.add_sample(
                _standing_pose(t, scale=scale, hip_x=0.52),
                OrientationSample(t, 4.0, -1.5, 0.9, "camera_pose"),
                t,
            )
        assert done is True
        assert remaining == 0.0
        base = cal.finalize()
        assert abs(base.cm_per_px * base.height_px - (height_cm * 0.897)) < 0.5
        assert abs(base.baseline_yaw_deg - 4.0) < 0.1
        assert abs(base.baseline_tilt_deg - (-1.5)) < 0.1
        assert abs(base.baseline_hip_center_x - 0.52 * 640.0) < 0.5
        assert base.torso_px > 0 and base.leg_length_px > 0 and base.thigh_length_px > 0
        assert base.sample_count == 31


def test_calibration_fails_gracefully_when_no_valid_frames():
    cal = CalibrationEngine(participant_height_cm=170.0, duration_s=3.0)
    cal.start(0.0)
    done, remaining = cal.add_sample(None, None, 3.1)
    assert done is True
    assert remaining == 0.0
    with pytest.raises(ValueError, match="kalibrasi"):
        cal.finalize()


def test_calibration_rejects_corrupted_or_insufficient_frames_without_nan_or_zero_div():
    with pytest.raises(ValueError, match="kalibrasi"):
        CalibrationEngine(participant_height_cm=0.0)
    with pytest.raises(ValueError, match="kalibrasi"):
        CalibrationEngine(participant_height_cm=170.0, duration_s=-1.0)

    # Fewer than 5 valid frames amidst NaN/inf/zero-dimension/low-vis frames must fail cleanly
    cal_short = CalibrationEngine(participant_height_cm=170.0, duration_s=3.0)
    cal_short.start(0.0)
    bad_pose_nan = _standing_pose(0.1)
    bad_pose_nan.landmarks["left_ankle"] = Landmark2D(0.56, float("nan"), 0.0, 0.95)
    bad_pose_zero_dim = PoseFrame(
        timestamp_s=0.2,
        landmarks=_standing_pose(0.2).landmarks,
        frame_width=0,
        frame_height=480,
    )
    inverted_pose = _standing_pose(0.3)
    inverted_pose.landmarks["left_ankle"] = Landmark2D(0.56, 0.10, 0.0, 0.95)
    inverted_pose.landmarks["right_ankle"] = Landmark2D(0.44, 0.10, 0.0, 0.95)

    cal_short.add_sample(bad_pose_nan, OrientationSample(0.1, float("inf"), 0.0, 0.9, "camera_pose"), 0.1)
    cal_short.add_sample(bad_pose_zero_dim, None, 0.2)
    cal_short.add_sample(inverted_pose, None, 0.3)
    cal_short.add_sample(_standing_pose(0.4, ankle_vis=0.2), None, 0.4)
    for k in range(4):
        cal_short.add_sample(_standing_pose(1.0 + k * 0.1), None, 1.0 + k * 0.1)

    with pytest.raises(ValueError, match="kalibrasi"):
        cal_short.finalize()

    # Exactly 5 valid frames mixed with invalid frames should succeed with finite positive values
    cal_ok = CalibrationEngine(participant_height_cm=168.0, duration_s=3.0)
    cal_ok.start(10.0)
    cal_ok.add_sample(bad_pose_nan, None, 10.1)
    for k in range(7):
        t = 10.5 + k * 0.1
        cal_ok.add_sample(
            _standing_pose(t, head_vis=0.95 if k % 2 == 0 else 0.1),
            OrientationSample(t, 2.0, 1.0, 0.9, "camera_pose") if k < 3 else None,
            t,
        )
    # Mix in a frame where ears are occluded but nose is visible
    nose_only = _standing_pose(11.3)
    nose_only.landmarks["left_ear"] = Landmark2D(0.53, 0.15, 0.0, 0.1)
    nose_only.landmarks["right_ear"] = Landmark2D(0.47, 0.15, 0.0, 0.1)
    cal_ok.add_sample(nose_only, OrientationSample(11.3, float("nan"), 0.0, 0.9, "camera_pose"), 11.3)

    baseline = cal_ok.finalize()
    assert baseline.sample_count == 5
    for val in (
        baseline.height_px,
        baseline.torso_px,
        baseline.leg_length_px,
        baseline.thigh_length_px,
        baseline.cm_per_px,
        baseline.baseline_hip_center_x,
        baseline.baseline_yaw_deg,
        baseline.baseline_tilt_deg,
    ):
        assert math.isfinite(val)
    assert baseline.height_px > 0 and baseline.cm_per_px > 0


def test_step_counter_counts_50_steps_ignores_jitter_and_handles_cropped_ankles():
    cal = CalibrationEngine(participant_height_cm=170.0, duration_s=1.0)
    cal.start(0.0)
    for i in range(11):
        cal.add_sample(
            _standing_pose(i * 0.1),
            OrientationSample(i * 0.1, 0.0, 0.0, 0.9, "camera_pose"),
            i * 0.1,
        )
    counter = StepCounter(cal.finalize(), min_interval_s=0.25)
    t = 1.0
    # Micro-jitter should yield 0 steps
    for _ in range(10):
        counter.update(_standing_pose(t, left_lift=0.005, right_lift=0.005), t)
        t += 0.1
    assert counter.step_count == 0
    assert counter.used_knee_fallback is False

    # 50 alternating steps; ankles disappear after step 30 to test cropped-body knee fallback
    for step_idx in range(50):
        ankle_vis = 0.95 if step_idx < 30 else 0.05
        is_left = step_idx % 2 == 0
        for lift in (0.0, 0.08, 0.0):
            counter.update(
                _standing_pose(
                    t,
                    left_lift=lift if is_left else 0.0,
                    right_lift=0.0 if is_left else lift,
                    ankle_vis=ankle_vis,
                ),
                t,
            )
            t += 0.15
    assert counter.step_count == 50
    assert counter.used_knee_fallback is True


def test_step_counter_hysteresis_min_interval_and_same_foot_occlusion_recovery():
    cal = CalibrationEngine(participant_height_cm=170.0, duration_s=1.0)
    cal.start(0.0)
    for i in range(6):
        cal.add_sample(_standing_pose(i * 0.1), None, i * 0.1)
    counter = StepCounter(cal.finalize(), min_interval_s=0.25)

    # Missing pose alone should not trigger knee fallback
    assert counter.update(None, 1.0) == 0
    assert counter.used_knee_fallback is False

    # Step 1 (left): leg_length_px = 0.35 * 480; lift=0.05 -> 0.143 >= 0.12 (UP)
    assert counter.update(_standing_pose(1.1, left_lift=0.05), 1.1) == 1
    # Hysteresis: dropping to 0.03 -> 0.086 > 0.05 stays UP, then back up to 0.05 does not double-count
    assert counter.update(_standing_pose(1.4, left_lift=0.03), 1.4) == 1
    assert counter.update(_standing_pose(1.7, left_lift=0.05), 1.7) == 1
    # Dropping below down_thresh (0.01 -> 0.029 <= 0.05) resets to DOWN
    assert counter.update(_standing_pose(1.9, left_lift=0.01), 1.9) == 1

    # Right foot within min_interval_s of a prior step is blocked, so first test fast same-foot blocked within 1.2s
    assert counter.update(_standing_pose(2.0, left_lift=0.05), 2.0) == 1
    assert counter.update(_standing_pose(2.1, left_lift=0.0), 2.1) == 1

    # Right foot faster than min_interval_s (0.10s after 1.1? No, after 2.2s let's count right, then too-fast left)
    assert counter.update(_standing_pose(2.2, right_lift=0.05), 2.2) == 2
    assert counter.update(_standing_pose(2.3, right_lift=0.0), 2.3) == 2
    # Left lifts only 0.15s after right step at 2.2 -> blocked by min_interval_s=0.25
    assert counter.update(_standing_pose(2.35, left_lift=0.05), 2.35) == 2
    assert counter.update(_standing_pose(2.50, left_lift=0.0), 2.50) == 2

    # Same-foot (right again) after > 1.2s timeout from last step at 2.2 -> allowed at 3.5 (dt = 1.3s)
    assert counter.update(_standing_pose(3.5, right_lift=0.05), 3.5) == 3

    # Out-of-frame ankle coordinate (y > 1.0) across 3 consecutive frames engages knee fallback
    for dt_idx, ts_val in enumerate((3.74, 3.77, 3.80)):
        cropped_pose = _standing_pose(ts_val, left_lift=0.08, ankle_vis=0.95)
        cropped_pose.landmarks["left_ankle"] = Landmark2D(0.56, 1.05, 0.0, 0.95)
        count = counter.update(cropped_pose, ts_val)
        if dt_idx < 2:
            assert counter.used_knee_fallback is False
    assert count == 4
    assert counter.used_knee_fallback is True


def _centered_scaled_pose(
    t: float,
    *,
    scale: float = 1.0,
    left_lift: float = 0.0,
    right_lift: float = 0.0,
    ankle_vis: float = 0.95,
    shoulder_vis: float = 0.95,
    hip_x: float = 0.5,
) -> PoseFrame:
    """Pose centered at mid-hip y=0.50 so scaling up to 1.30x keeps all landmarks in [0, 1]."""
    head_y = 0.50 - 0.35 * scale
    shoulder_y = 0.50 - 0.23 * scale
    hip_y = 0.50
    knee_y = 0.50 + 0.18 * scale
    ankle_y = 0.50 + 0.35 * scale
    lm = {
        "nose": Landmark2D(hip_x, head_y, 0.0, 0.95),
        "left_ear": Landmark2D(hip_x + 0.03, head_y, 0.0, 0.95),
        "right_ear": Landmark2D(hip_x - 0.03, head_y, 0.0, 0.95),
        "left_shoulder": Landmark2D(hip_x + 0.08, shoulder_y, 0.0, shoulder_vis),
        "right_shoulder": Landmark2D(hip_x - 0.08, shoulder_y, 0.0, shoulder_vis),
        "left_hip": Landmark2D(hip_x + 0.06, hip_y, 0.0, 0.95),
        "right_hip": Landmark2D(hip_x - 0.06, hip_y, 0.0, 0.95),
        "left_knee": Landmark2D(hip_x + 0.06, knee_y - left_lift * 0.8, 0.0, 0.95),
        "right_knee": Landmark2D(hip_x - 0.06, knee_y - right_lift * 0.8, 0.0, 0.95),
        "left_ankle": Landmark2D(hip_x + 0.06, ankle_y - left_lift, 0.0, ankle_vis),
        "right_ankle": Landmark2D(hip_x - 0.06, ankle_y - right_lift, 0.0, ankle_vis),
    }
    return PoseFrame(timestamp_s=t, landmarks=lm, frame_width=640, frame_height=480)


def test_step_counter_compensates_forward_and_backward_drift_perspective_scale():
    cal = CalibrationEngine(participant_height_cm=170.0, duration_s=1.0)
    cal.start(0.0)
    for i in range(11):
        cal.add_sample(_centered_scaled_pose(i * 0.1, scale=1.0), None, i * 0.1)
    baseline = cal.finalize()

    # 1. Forward drift (scale growing 1.0 -> 1.30x) across 50 steps with ankles visible
    ankle_counter = StepCounter(baseline, min_interval_s=0.25)
    t = 1.0
    for step_idx in range(50):
        scale = 1.0 + 0.30 * (step_idx / 49.0)
        is_left = step_idx % 2 == 0
        for lift in (0.0, 0.08, 0.0):
            ankle_counter.update(
                _centered_scaled_pose(
                    t,
                    scale=scale,
                    left_lift=lift if is_left else 0.0,
                    right_lift=0.0 if is_left else lift,
                    ankle_vis=0.95,
                ),
                t,
            )
            t += 0.15
    assert ankle_counter.step_count == 50
    assert ankle_counter.used_knee_fallback is False

    # 2. Forward drift (scale growing 1.0 -> 1.30x) across 50 steps with cropped-body knee fallback
    knee_counter = StepCounter(baseline, min_interval_s=0.25)
    t = 1.0
    for step_idx in range(50):
        scale = 1.0 + 0.30 * (step_idx / 49.0)
        is_left = step_idx % 2 == 0
        for lift in (0.0, 0.08, 0.0):
            knee_counter.update(
                _centered_scaled_pose(
                    t,
                    scale=scale,
                    left_lift=lift if is_left else 0.0,
                    right_lift=0.0 if is_left else lift,
                    ankle_vis=0.05,
                ),
                t,
            )
            t += 0.15
    assert knee_counter.step_count == 50
    assert knee_counter.used_knee_fallback is True

    # 3. Backward drift (scale shrinking 1.0 -> 0.85x) while standing still -> 0 false steps
    still_counter = StepCounter(baseline, min_interval_s=0.25)
    t = 1.0
    for i in range(30):
        scale = 1.0 - 0.15 * (i / 29.0)
        still_counter.update(_centered_scaled_pose(t, scale=scale, ankle_vis=0.95), t)
        t += 0.15
    assert still_counter.step_count == 0
    for i in range(30):
        scale = 1.0 - 0.15 * (i / 29.0)
        still_counter.update(_centered_scaled_pose(t, scale=scale, ankle_vis=0.05), t)
        t += 0.15
    assert still_counter.step_count == 0

    # 4. Missing shoulder visibility or torso_px <= 0 defaults scale_factor safely to 1.0
    zero_torso_base = CalibrationBaseline(
        participant_height_cm=baseline.participant_height_cm,
        height_px=baseline.height_px,
        torso_px=0.0,
        leg_length_px=baseline.leg_length_px,
        thigh_length_px=baseline.thigh_length_px,
        cm_per_px=baseline.cm_per_px,
        baseline_hip_center_x=baseline.baseline_hip_center_x,
        baseline_yaw_deg=baseline.baseline_yaw_deg,
        baseline_tilt_deg=baseline.baseline_tilt_deg,
        sample_count=baseline.sample_count,
    )
    fallback_counter = StepCounter(zero_torso_base, min_interval_s=0.25)
    assert fallback_counter.update(_centered_scaled_pose(1.0, scale=1.0, left_lift=0.08), 1.0) == 1
    no_shoulder_counter = StepCounter(baseline, min_interval_s=0.25)
    assert (
        no_shoulder_counter.update(
            _centered_scaled_pose(1.0, scale=1.0, shoulder_vis=0.1, right_lift=0.08),
            1.0,
        )
        == 1
    )


def test_calibration_applies_anthropometric_span_fraction_and_aruco_requirement():
    # Ear-visible pose uses 0.897 fraction
    cal_ear = CalibrationEngine(participant_height_cm=170.0, duration_s=1.0)
    cal_ear.start(0.0)
    for i in range(6):
        cal_ear.add_sample(
            _standing_pose(i * 0.2),
            OrientationSample(i * 0.2, 179.0 if i % 2 == 0 else -179.0, 0.0, 0.9, "camera_pose"),
            i * 0.2,
        )
    base_ear = cal_ear.finalize()
    assert base_ear.cm_per_px == pytest.approx((170.0 * 0.897) / base_ear.height_px)
    # Circular mean across +/-180 deg wrap-around stays near +/-180, NOT 0.0
    assert abs(abs(base_ear.baseline_yaw_deg) - 180.0) < 0.5

    # Nose-only pose (occluded ears) uses 0.876 fraction
    cal_nose = CalibrationEngine(participant_height_cm=170.0, duration_s=1.0)
    cal_nose.start(0.0)
    for i in range(6):
        p = _standing_pose(i * 0.2)
        p.landmarks["left_ear"] = Landmark2D(0.53, 0.15, 0.0, 0.1)
        p.landmarks["right_ear"] = Landmark2D(0.47, 0.15, 0.0, 0.1)
        cal_nose.add_sample(p, OrientationSample(i * 0.2, 0.0, 0.0, 0.9, "camera_pose"), i * 0.2)
    base_nose = cal_nose.finalize()
    assert base_nose.cm_per_px == pytest.approx((170.0 * 0.876) / base_nose.height_px)

    # require_aruco=True fails if fewer than 5 frames had real ArUco detection
    cal_aruco = CalibrationEngine(participant_height_cm=170.0, duration_s=1.0, require_aruco=True)
    cal_aruco.start(0.0)
    for i in range(6):
        cal_aruco.add_sample(
            _standing_pose(i * 0.2),
            OrientationSample(i * 0.2, 5.0, 0.0, 0.9, "camera_pose"),
            i * 0.2,
            aruco_valid=False,
        )
    with pytest.raises(ValueError, match="ArUco"):
        cal_aruco.finalize()


def test_step_counter_fixes_fast_latch_drop_1frame_knee_flicker_low_lift_and_side_occlusion():
    cal = CalibrationEngine(participant_height_cm=170.0, duration_s=1.0)
    cal.start(0.0)
    for i in range(6):
        cal.add_sample(_standing_pose(i * 0.2), None, i * 0.2)
    baseline = cal.finalize()

    # 1. Fast latch fix: Left @ 1.00s, Right lifts at 1.20s (< 1.25s) and stays UP at 1.28s (>= 1.25s)
    fast = StepCounter(baseline, min_interval_s=0.25)
    assert fast.update(_standing_pose(1.00, left_lift=0.05), 1.00) == 1
    assert fast.update(_standing_pose(1.10, left_lift=0.00), 1.10) == 1
    assert fast.update(_standing_pose(1.20, right_lift=0.05), 1.20) == 1  # blocked by min_interval, stays DOWN
    assert fast.update(_standing_pose(1.28, right_lift=0.05), 1.28) == 2  # still up -> counted once dt >= 0.25!
    assert fast.update(_standing_pose(1.40, right_lift=0.00), 1.40) == 2
    assert fast.update(_standing_pose(1.75, left_lift=0.05), 1.75) == 3

    # 2. 1-frame ankle visibility dip mid-air must NOT trigger knee fallback or double count
    flicker = StepCounter(baseline, min_interval_s=0.25)
    assert flicker.update(_standing_pose(1.00, left_lift=0.05, ankle_vis=0.95), 1.00) == 1
    assert flicker.update(_standing_pose(1.05, left_lift=0.05, ankle_vis=0.10), 1.05) == 1
    assert flicker.used_knee_fallback is False
    assert flicker.update(_standing_pose(1.10, left_lift=0.05, ankle_vis=0.95), 1.10) == 1
    assert flicker.update(_standing_pose(1.25, left_lift=0.00, ankle_vis=0.95), 1.25) == 1
    assert flicker.used_knee_fallback is False

    # 3. Dual sensitivity: ~0.057 normalized lift (approx 4.8 cm) ignored in "standard", counted in "low_lift"
    small_lift = 0.020  # 0.020 / 0.35 = 0.0571 (between 0.052 and 0.075)
    std_counter = StepCounter(baseline, min_interval_s=0.25, sensitivity="standard")
    low_counter = StepCounter(baseline, min_interval_s=0.25, sensitivity="low_lift")
    assert std_counter.update(_standing_pose(1.0, left_lift=small_lift), 1.0) == 0
    assert low_counter.update(_standing_pose(1.0, left_lift=small_lift), 1.0) == 1

    # 4. Sideways ~90 deg self-occlusion: right leg invisible (vis=0.1), left leg stepping every 1.0s
    side_counter = StepCounter(baseline, min_interval_s=0.25)
    t = 1.0
    for expected in range(1, 5):
        for lift in (0.05, 0.0):
            p = _standing_pose(t, left_lift=lift)
            p.landmarks["right_ankle"] = Landmark2D(0.44, 0.85, 0.0, 0.1)
            p.landmarks["right_knee"] = Landmark2D(0.44, 0.68, 0.0, 0.1)
            side_counter.update(p, t)
            t += 0.5
    assert side_counter.step_count == 4
