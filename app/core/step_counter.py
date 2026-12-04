"""Adaptive hysteresis step counter with cropped-body knee fallback."""

import math

from app.models.domain import CalibrationBaseline, Landmark2D, PoseFrame

_ANKLE_MIN_VISIBILITY = 0.45
_KNEE_MIN_VISIBILITY = 0.45
_HIP_MIN_VISIBILITY = 0.45
_SHOULDER_MIN_VISIBILITY = 0.45

_ANKLE_UP_THRESH = 0.12
_ANKLE_DOWN_THRESH = 0.05

_KNEE_UP_THRESH = 0.15
_KNEE_DOWN_THRESH = 0.06

_MIN_SCALE_FACTOR = 0.5
_MAX_SCALE_FACTOR = 2.0

_SAME_FOOT_RECOVERY_TIMEOUT_S = 1.2
_TIME_EPSILON_S = 1e-9


class StepCounter:
    """Count alternating steps relative to standing baseline leg/thigh lengths."""

    def __init__(self, baseline: CalibrationBaseline, min_interval_s: float = 0.25) -> None:
        if not (
            math.isfinite(baseline.leg_length_px)
            and baseline.leg_length_px > 0.0
            and math.isfinite(baseline.thigh_length_px)
            and baseline.thigh_length_px > 0.0
        ):
            raise ValueError(
                "baseline.leg_length_px and baseline.thigh_length_px must be positive and finite"
            )

        interval = float(min_interval_s)
        if not math.isfinite(interval) or interval < 0.0:
            raise ValueError(
                f"min_interval_s must be non-negative and finite, got {min_interval_s!r}"
            )

        self._baseline = baseline
        self._min_interval_s = interval
        self._step_count = 0
        self._used_knee_fallback = False
        self._foot_state: dict[str, str] = {"left": "DOWN", "right": "DOWN"}
        self._last_step_time_s: float | None = None
        self._last_step_foot: str | None = None

    @property
    def step_count(self) -> int:
        """Total valid steps counted so far."""
        return self._step_count

    @property
    def used_knee_fallback(self) -> bool:
        """Whether cropped-body knee fallback has been activated during this session."""
        return self._used_knee_fallback

    def update(self, pose: PoseFrame | None, timestamp_s: float) -> int:
        """Process one pose frame and return the updated total step count."""
        ts = float(timestamp_s)
        if not math.isfinite(ts) or pose is None:
            return self._step_count

        frame_height = float(pose.frame_height)
        frame_width = float(pose.frame_width)
        if not (
            math.isfinite(frame_height)
            and math.isfinite(frame_width)
            and frame_height > 0.0
            and frame_width > 0.0
        ):
            return self._step_count

        hips = _extract_pair(pose, "left_hip", "right_hip", _HIP_MIN_VISIBILITY)
        if hips is None:
            return self._step_count
        left_hip, right_hip = hips
        scale_factor = _compute_scale_factor(
            pose, left_hip, right_hip, frame_height, self._baseline.torso_px
        )

        ankles = _extract_pair(pose, "left_ankle", "right_ankle", _ANKLE_MIN_VISIBILITY)
        if ankles is not None:
            left_ankle, right_ankle = ankles
            left_lift = _normalized_lift(
                left_hip,
                left_ankle,
                frame_height,
                self._baseline.leg_length_px,
                scale_factor=scale_factor,
            )
            right_lift = _normalized_lift(
                right_hip,
                right_ankle,
                frame_height,
                self._baseline.leg_length_px,
                scale_factor=scale_factor,
            )
            self._apply_lift_update(
                left_lift,
                right_lift,
                up_thresh=_ANKLE_UP_THRESH,
                down_thresh=_ANKLE_DOWN_THRESH,
                timestamp_s=ts,
            )
            return self._step_count

        knees = _extract_pair(pose, "left_knee", "right_knee", _KNEE_MIN_VISIBILITY)
        if knees is not None:
            self._used_knee_fallback = True
            left_knee, right_knee = knees
            left_lift = _normalized_lift(
                left_hip,
                left_knee,
                frame_height,
                self._baseline.thigh_length_px,
                scale_factor=scale_factor,
            )
            right_lift = _normalized_lift(
                right_hip,
                right_knee,
                frame_height,
                self._baseline.thigh_length_px,
                scale_factor=scale_factor,
            )
            self._apply_lift_update(
                left_lift,
                right_lift,
                up_thresh=_KNEE_UP_THRESH,
                down_thresh=_KNEE_DOWN_THRESH,
                timestamp_s=ts,
            )

        return self._step_count

    def _apply_lift_update(
        self,
        left_lift: float,
        right_lift: float,
        *,
        up_thresh: float,
        down_thresh: float,
        timestamp_s: float,
    ) -> None:
        for side, lift in (("left", left_lift), ("right", right_lift)):
            if not math.isfinite(lift):
                continue
            state = self._foot_state[side]
            if state == "DOWN":
                if lift >= up_thresh:
                    self._foot_state[side] = "UP"
                    if self._can_count_step(side, timestamp_s):
                        self._step_count += 1
                        self._last_step_time_s = timestamp_s
                        self._last_step_foot = side
            elif lift <= down_thresh:
                self._foot_state[side] = "DOWN"

    def _can_count_step(self, side: str, timestamp_s: float) -> bool:
        if self._last_step_time_s is None:
            return True
        dt = timestamp_s - self._last_step_time_s
        if dt < self._min_interval_s - _TIME_EPSILON_S:
            return False
        if self._last_step_foot is None or side != self._last_step_foot:
            return True
        return dt > _SAME_FOOT_RECOVERY_TIMEOUT_S


def _valid_in_frame_landmark(
    lm: Landmark2D | None,
    min_visibility: float,
) -> Landmark2D | None:
    if lm is None:
        return None
    if not (
        math.isfinite(lm.x)
        and math.isfinite(lm.y)
        and math.isfinite(lm.visibility)
    ):
        return None
    if lm.visibility < min_visibility:
        return None
    if not (0.0 <= lm.x <= 1.0 and 0.0 <= lm.y <= 1.0):
        return None
    return lm


def _extract_pair(
    pose: PoseFrame,
    left_key: str,
    right_key: str,
    min_visibility: float,
) -> tuple[Landmark2D, Landmark2D] | None:
    left_lm = _valid_in_frame_landmark(pose.landmarks.get(left_key), min_visibility)
    right_lm = _valid_in_frame_landmark(pose.landmarks.get(right_key), min_visibility)
    if left_lm is None or right_lm is None:
        return None
    return left_lm, right_lm


def _compute_scale_factor(
    pose: PoseFrame,
    left_hip: Landmark2D,
    right_hip: Landmark2D,
    frame_height: float,
    baseline_torso_px: float,
) -> float:
    if not math.isfinite(baseline_torso_px) or baseline_torso_px <= 0.0:
        return 1.0
    shoulders = _extract_pair(
        pose, "left_shoulder", "right_shoulder", _SHOULDER_MIN_VISIBILITY
    )
    if shoulders is None:
        return 1.0
    left_shoulder, right_shoulder = shoulders
    mid_shoulder_y = 0.5 * (left_shoulder.y + right_shoulder.y)
    mid_hip_y = 0.5 * (left_hip.y + right_hip.y)
    current_torso_px = (mid_hip_y - mid_shoulder_y) * frame_height
    if not math.isfinite(current_torso_px) or current_torso_px <= 0.0:
        return 1.0
    raw_scale = current_torso_px / baseline_torso_px
    return max(_MIN_SCALE_FACTOR, min(_MAX_SCALE_FACTOR, raw_scale))


def _normalized_lift(
    hip: Landmark2D,
    distal: Landmark2D,
    frame_height: float,
    baseline_length_px: float,
    scale_factor: float = 1.0,
) -> float:
    scaled_baseline_px = baseline_length_px * scale_factor
    if not math.isfinite(scaled_baseline_px) or scaled_baseline_px <= 0.0:
        return float("nan")
    current_px = (distal.y - hip.y) * frame_height
    return (scaled_baseline_px - current_px) / scaled_baseline_px
