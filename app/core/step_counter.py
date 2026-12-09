"""Adaptive hysteresis step counter with debounced knee fallback and per-side occlusion tracking."""

import math

from app.models.domain import CalibrationBaseline, Landmark2D, PoseFrame

_ANKLE_MIN_VISIBILITY = 0.45
_KNEE_MIN_VISIBILITY = 0.45
_HIP_MIN_VISIBILITY = 0.45
_SHOULDER_MIN_VISIBILITY = 0.45

_PROFILES: dict[str, tuple[float, float, float, float]] = {
    "standard": (0.075, 0.030, 0.080, 0.035),
    "low_lift": (0.052, 0.020, 0.055, 0.022),
}

_MIN_SCALE_FACTOR = 0.5
_MAX_SCALE_FACTOR = 2.0

_SAME_FOOT_RECOVERY_TIMEOUT_S = 0.95
_KNEE_FALLBACK_DEBOUNCE_FRAMES = 3
_TIME_EPSILON_S = 1e-9


class StepCounter:
    """Count alternating steps relative to standing baseline leg/thigh lengths."""

    def __init__(
        self,
        baseline: CalibrationBaseline,
        min_interval_s: float = 0.25,
        *,
        sensitivity: str = "standard",
    ) -> None:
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

        prof_key = str(sensitivity).strip().lower()
        if prof_key not in _PROFILES:
            raise ValueError(
                f"Unsupported sensitivity={sensitivity!r}; expected one of {tuple(_PROFILES)}"
            )

        self._baseline = baseline
        self._min_interval_s = interval
        self._ankle_up, self._ankle_down, self._knee_up, self._knee_down = _PROFILES[prof_key]
        self._step_count = 0
        self._used_knee_fallback = False
        self._ankle_state: dict[str, str] = {"left": "DOWN", "right": "DOWN"}
        self._knee_state: dict[str, str] = {"left": "DOWN", "right": "DOWN"}
        self._missing_ankle_streak: dict[str, int] = {"left": 0, "right": 0}
        self._pending_knee_step: dict[str, tuple[float, bool] | None] = {
            "left": None,
            "right": None,
        }
        self._last_scale_factor = 1.0
        self._last_step_time_s: float | None = None
        self._last_step_foot: str | None = None
        self._step_timestamps: list[float] = []

    @property
    def step_count(self) -> int:
        """Total valid steps counted so far."""
        return self._step_count

    @property
    def used_knee_fallback(self) -> bool:
        """Whether cropped-body knee fallback has been confirmed during this session."""
        return self._used_knee_fallback

    @property
    def is_any_foot_up(self) -> bool:
        """Whether either leg is currently lifted above the landing threshold."""
        return any(
            self._ankle_state[s] == "UP" or self._knee_state[s] == "UP"
            for s in ("left", "right")
        )

    @property
    def cycle_window_start_s(self) -> float | None:
        """Timestamp of the ``N-1`` step (start of the final 2-step cycle), if available."""
        if len(self._step_timestamps) >= 2:
            return self._step_timestamps[-2]
        if len(self._step_timestamps) == 1:
            return self._step_timestamps[0]
        return None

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

        hips: dict[str, Landmark2D | None] = {
            "left": _valid_in_frame_landmark(pose.landmarks.get("left_hip"), _HIP_MIN_VISIBILITY),
            "right": _valid_in_frame_landmark(pose.landmarks.get("right_hip"), _HIP_MIN_VISIBILITY),
        }
        if hips["left"] is None and hips["right"] is None:
            return self._step_count

        scale_factor = _compute_scale_factor(
            pose,
            hips["left"],
            hips["right"],
            frame_height,
            self._baseline.torso_px,
            default_scale=self._last_scale_factor,
        )
        self._last_scale_factor = scale_factor

        for side in ("left", "right"):
            hip = hips[side]
            if hip is None:
                continue
            self._process_side(side, hip, pose, frame_height, scale_factor, ts)

        return self._step_count

    def _process_side(
        self,
        side: str,
        hip: Landmark2D,
        pose: PoseFrame,
        frame_height: float,
        scale_factor: float,
        ts: float,
    ) -> None:
        ankle = _valid_in_frame_landmark(pose.landmarks.get(f"{side}_ankle"), _ANKLE_MIN_VISIBILITY)
        if ankle is not None:
            if self._knee_state[side] == "UP":
                self._ankle_state[side] = "UP"
            self._missing_ankle_streak[side] = 0
            self._knee_state[side] = "DOWN"
            self._pending_knee_step[side] = None

            lift = _normalized_lift(
                hip,
                ankle,
                frame_height,
                self._baseline.leg_length_px,
                scale_factor=scale_factor,
            )
            self._step_hysteresis(
                self._ankle_state,
                side,
                lift,
                up_thresh=self._ankle_up,
                down_thresh=self._ankle_down,
                ts=ts,
            )
            return

        self._missing_ankle_streak[side] += 1
        knee = _valid_in_frame_landmark(pose.landmarks.get(f"{side}_knee"), _KNEE_MIN_VISIBILITY)
        if self._missing_ankle_streak[side] < _KNEE_FALLBACK_DEBOUNCE_FRAMES:
            if knee is not None and self._ankle_state[side] == "DOWN":
                k_lift = _normalized_lift(
                    hip,
                    knee,
                    frame_height,
                    self._baseline.thigh_length_px,
                    scale_factor=scale_factor,
                )
                if math.isfinite(k_lift):
                    pending = self._pending_knee_step[side]
                    if pending is None and k_lift >= self._knee_up:
                        self._pending_knee_step[side] = (ts, False)
                    elif pending is not None and k_lift <= self._knee_down:
                        self._pending_knee_step[side] = (pending[0], True)
            return

        if self._missing_ankle_streak[side] == _KNEE_FALLBACK_DEBOUNCE_FRAMES:
            if self._ankle_state[side] == "UP":
                self._knee_state[side] = "UP"
                self._ankle_state[side] = "DOWN"
                self._pending_knee_step[side] = None
            else:
                pending = self._pending_knee_step[side]
                self._pending_knee_step[side] = None
                if pending is not None:
                    p_ts, p_landed = pending
                    self._used_knee_fallback = True
                    if self._can_count_step(side, p_ts):
                        self._record_step(side, p_ts)
                        self._knee_state[side] = "DOWN" if p_landed else "UP"
                        return
                    self._knee_state[side] = "DOWN"

        if knee is not None:
            self._used_knee_fallback = True
            k_lift = _normalized_lift(
                hip,
                knee,
                frame_height,
                self._baseline.thigh_length_px,
                scale_factor=scale_factor,
            )
            self._step_hysteresis(
                self._knee_state,
                side,
                k_lift,
                up_thresh=self._knee_up,
                down_thresh=self._knee_down,
                ts=ts,
            )

    def _step_hysteresis(
        self,
        state_map: dict[str, str],
        side: str,
        lift: float,
        *,
        up_thresh: float,
        down_thresh: float,
        ts: float,
    ) -> None:
        if not math.isfinite(lift):
            return
        if state_map[side] == "DOWN":
            if lift >= up_thresh and self._can_count_step(side, ts):
                state_map[side] = "UP"
                self._record_step(side, ts)
        elif lift <= down_thresh:
            state_map[side] = "DOWN"

    def _record_step(self, side: str, ts: float) -> None:
        self._step_count += 1
        self._last_step_time_s = ts
        self._last_step_foot = side
        self._step_timestamps.append(ts)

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


def _compute_scale_factor(
    pose: PoseFrame,
    left_hip: Landmark2D | None,
    right_hip: Landmark2D | None,
    frame_height: float,
    baseline_torso_px: float,
    *,
    default_scale: float = 1.0,
) -> float:
    if not math.isfinite(baseline_torso_px) or baseline_torso_px <= 0.0:
        return 1.0

    ls = _valid_in_frame_landmark(pose.landmarks.get("left_shoulder"), _SHOULDER_MIN_VISIBILITY)
    rs = _valid_in_frame_landmark(pose.landmarks.get("right_shoulder"), _SHOULDER_MIN_VISIBILITY)
    if ls is not None and rs is not None and left_hip is not None and right_hip is not None:
        mid_shoulder_y = 0.5 * (ls.y + rs.y)
        mid_hip_y = 0.5 * (left_hip.y + right_hip.y)
    elif ls is not None and left_hip is not None:
        mid_shoulder_y = ls.y
        mid_hip_y = left_hip.y
    elif rs is not None and right_hip is not None:
        mid_shoulder_y = rs.y
        mid_hip_y = right_hip.y
    else:
        return default_scale

    current_torso_px = (mid_hip_y - mid_shoulder_y) * frame_height
    if not math.isfinite(current_torso_px) or current_torso_px <= 0.0:
        return default_scale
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
