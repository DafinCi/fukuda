"""Adaptive 3-second anthropometric and orientation baseline calibration."""

from dataclasses import dataclass
import math
import statistics

from app.models.domain import (
    CalibrationBaseline,
    Landmark2D,
    OrientationSample,
    PoseFrame,
)

_REQUIRED_BODY_LANDMARKS: tuple[str, ...] = (
    "left_shoulder",
    "right_shoulder",
    "left_hip",
    "right_hip",
    "left_knee",
    "right_knee",
    "left_ankle",
    "right_ankle",
)
_MIN_VALID_SAMPLES = 5
_MIN_VISIBILITY = 0.5
_TIME_EPSILON_S = 1e-9


@dataclass(frozen=True)
class _FrameGeometry:
    height_px: float
    torso_px: float
    leg_length_px: float
    thigh_length_px: float
    hip_center_x_px: float


class CalibrationEngine:
    """Collect standing baseline samples over ``duration_s`` seconds and compute medians."""

    def __init__(
        self,
        participant_height_cm: float,
        duration_s: float = 3.0,
        *,
        min_samples: int = _MIN_VALID_SAMPLES,
        min_visibility: float = _MIN_VISIBILITY,
    ) -> None:
        height_cm = float(participant_height_cm)
        if not math.isfinite(height_cm) or height_cm <= 0.0:
            raise ValueError(
                "Tinggi badan peserta untuk kalibrasi harus berupa angka positif."
            )

        duration = float(duration_s)
        if not math.isfinite(duration) or duration <= 0.0:
            raise ValueError("Durasi kalibrasi harus lebih besar dari 0 detik.")

        vis = float(min_visibility)
        if not math.isfinite(vis) or not (0.0 <= vis <= 1.0):
            raise ValueError(
                f"min_visibility kalibrasi harus di antara 0.0 dan 1.0, bukan {min_visibility!r}"
            )

        if int(min_samples) < 1:
            raise ValueError("min_samples kalibrasi minimal harus 1 frame.")

        self.participant_height_cm = height_cm
        self.duration_s = duration
        self._min_samples = int(min_samples)
        self._min_visibility = vis

        self._start_time_s: float | None = None
        self._geometries: list[_FrameGeometry] = []
        self._yaw_samples: list[float] = []
        self._tilt_samples: list[float] = []

    def start(self, now_s: float) -> None:
        """Reset buffers and begin a new calibration window at ``now_s``."""
        start_time = float(now_s)
        if not math.isfinite(start_time):
            raise ValueError("Waktu mulai kalibrasi harus bernilai hingga.")

        self._start_time_s = start_time
        self._geometries.clear()
        self._yaw_samples.clear()
        self._tilt_samples.clear()

    def add_sample(
        self,
        pose: PoseFrame | None,
        orientation: OrientationSample | None,
        now_s: float,
    ) -> tuple[bool, float]:
        """Accumulate a frame sample and return ``(done, remaining_s)``."""
        current_time = float(now_s)
        if not math.isfinite(current_time):
            return False, self.duration_s

        if self._start_time_s is None:
            self.start(current_time)

        assert self._start_time_s is not None
        elapsed_s = max(0.0, current_time - self._start_time_s)
        done = elapsed_s >= (self.duration_s - _TIME_EPSILON_S)
        remaining_s = 0.0 if done else max(0.0, self.duration_s - elapsed_s)

        geometry = _extract_geometry(pose, self._min_visibility)
        if geometry is not None:
            self._geometries.append(geometry)
            if orientation is not None:
                yaw_deg = float(orientation.yaw_deg)
                tilt_deg = float(orientation.tilt_deg)
                if math.isfinite(yaw_deg) and math.isfinite(tilt_deg):
                    self._yaw_samples.append(yaw_deg)
                    self._tilt_samples.append(tilt_deg)

        return done, remaining_s

    def finalize(self) -> CalibrationBaseline:
        """Compute median anthropometric and orientation baseline from collected frames."""
        sample_count = len(self._geometries)
        if sample_count < self._min_samples:
            raise ValueError(
                f"Data kalibrasi tidak cukup ({sample_count}/{self._min_samples} frame valid). "
                "Pastikan seluruh tubuh terlihat jelas selama kalibrasi."
            )

        height_px = float(statistics.median(g.height_px for g in self._geometries))
        torso_px = float(statistics.median(g.torso_px for g in self._geometries))
        leg_length_px = float(statistics.median(g.leg_length_px for g in self._geometries))
        thigh_length_px = float(statistics.median(g.thigh_length_px for g in self._geometries))
        baseline_hip_center_x = float(
            statistics.median(g.hip_center_x_px for g in self._geometries)
        )
        baseline_yaw_deg = (
            float(statistics.median(self._yaw_samples)) if self._yaw_samples else 0.0
        )
        baseline_tilt_deg = (
            float(statistics.median(self._tilt_samples)) if self._tilt_samples else 0.0
        )

        positive_metrics = (height_px, torso_px, leg_length_px, thigh_length_px)
        if any(not math.isfinite(val) or val <= 0.0 for val in positive_metrics):
            raise ValueError(
                "Data kalibrasi tidak valid: dimensi tubuh pada kamera tidak terukur positif."
            )

        cm_per_px = self.participant_height_cm / height_px
        all_metrics = (
            *positive_metrics,
            cm_per_px,
            baseline_hip_center_x,
            baseline_yaw_deg,
            baseline_tilt_deg,
        )
        if any(not math.isfinite(val) for val in all_metrics) or cm_per_px <= 0.0:
            raise ValueError(
                "Data kalibrasi tidak valid: skala atau orientasi dasar tidak terukur."
            )

        return CalibrationBaseline(
            participant_height_cm=self.participant_height_cm,
            height_px=height_px,
            torso_px=torso_px,
            leg_length_px=leg_length_px,
            thigh_length_px=thigh_length_px,
            cm_per_px=cm_per_px,
            baseline_hip_center_x=baseline_hip_center_x,
            baseline_yaw_deg=baseline_yaw_deg,
            baseline_tilt_deg=baseline_tilt_deg,
            sample_count=sample_count,
        )


def _is_valid_in_frame_landmark(lm: Landmark2D | None, min_visibility: float) -> bool:
    if lm is None:
        return False
    if not (
        math.isfinite(lm.x)
        and math.isfinite(lm.y)
        and math.isfinite(lm.visibility)
    ):
        return False
    if lm.visibility < min_visibility:
        return False
    return 0.0 <= lm.x <= 1.0 and 0.0 <= lm.y <= 1.0


def _resolve_head_y(landmarks: dict[str, Landmark2D], min_visibility: float) -> float | None:
    left_ear = landmarks.get("left_ear")
    right_ear = landmarks.get("right_ear")
    left_ok = _is_valid_in_frame_landmark(left_ear, min_visibility)
    right_ok = _is_valid_in_frame_landmark(right_ear, min_visibility)

    if left_ok and right_ok:
        assert left_ear is not None and right_ear is not None
        return 0.5 * (left_ear.y + right_ear.y)

    nose = landmarks.get("nose")
    if _is_valid_in_frame_landmark(nose, min_visibility):
        assert nose is not None
        return nose.y

    if left_ok:
        assert left_ear is not None
        return left_ear.y
    if right_ok:
        assert right_ear is not None
        return right_ear.y
    return None


def _extract_geometry(
    pose: PoseFrame | None,
    min_visibility: float,
) -> _FrameGeometry | None:
    if pose is None:
        return None

    width = float(pose.frame_width)
    height = float(pose.frame_height)
    if not (math.isfinite(width) and math.isfinite(height) and width > 0.0 and height > 0.0):
        return None

    landmarks = pose.landmarks
    resolved: dict[str, Landmark2D] = {}
    for key in _REQUIRED_BODY_LANDMARKS:
        lm = landmarks.get(key)
        if not _is_valid_in_frame_landmark(lm, min_visibility):
            return None
        assert lm is not None
        resolved[key] = lm

    head_y_norm = _resolve_head_y(landmarks, min_visibility)
    if head_y_norm is None:
        return None

    mid_shoulder_y = 0.5 * (
        resolved["left_shoulder"].y + resolved["right_shoulder"].y
    )
    mid_hip_y = 0.5 * (resolved["left_hip"].y + resolved["right_hip"].y)
    mid_hip_x = 0.5 * (resolved["left_hip"].x + resolved["right_hip"].x)
    mid_ankle_y = 0.5 * (resolved["left_ankle"].y + resolved["right_ankle"].y)

    height_px = (mid_ankle_y - head_y_norm) * height
    torso_px = (mid_hip_y - mid_shoulder_y) * height
    left_leg_px = (resolved["left_ankle"].y - resolved["left_hip"].y) * height
    right_leg_px = (resolved["right_ankle"].y - resolved["right_hip"].y) * height
    left_thigh_px = (resolved["left_knee"].y - resolved["left_hip"].y) * height
    right_thigh_px = (resolved["right_knee"].y - resolved["right_hip"].y) * height

    segments = (
        height_px,
        torso_px,
        left_leg_px,
        right_leg_px,
        left_thigh_px,
        right_thigh_px,
    )
    if any(not math.isfinite(seg) or seg <= 0.0 for seg in segments):
        return None

    leg_length_px = 0.5 * (left_leg_px + right_leg_px)
    thigh_length_px = 0.5 * (left_thigh_px + right_thigh_px)
    hip_center_x_px = mid_hip_x * width
    if not math.isfinite(hip_center_x_px):
        return None

    return _FrameGeometry(
        height_px=height_px,
        torso_px=torso_px,
        leg_length_px=leg_length_px,
        thigh_length_px=thigh_length_px,
        hip_center_x_px=hip_center_x_px,
    )
