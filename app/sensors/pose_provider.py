"""MediaPipe Pose-based anatomical orientation provider."""

import math

import numpy as np

from app.models.domain import Landmark2D, OrientationSample, PoseFrame
from app.sensors.base import OrientationSmoother

_SHOULDER_WEIGHT = 0.65
_HIP_WEIGHT = 0.35
_MIN_LANDMARK_VISIBILITY = 0.2
_MIN_VECTOR_NORM = 1e-6


class PoseOrientationProvider:
    """Estimate anatomical yaw and frontal tilt from unmirrored 2D/3D pose landmarks."""

    source_name: str = "camera_pose"

    def __init__(self, ema_alpha: float = 0.25) -> None:
        self._smoother = OrientationSmoother(ema_alpha=ema_alpha)

    def set_zero_offset(self, yaw_deg: float, tilt_deg: float) -> None:
        """Set baseline yaw and tilt offsets (in degrees)."""
        self._smoother.set_zero_offset(yaw_deg, tilt_deg)

    def reset(self) -> None:
        """Clear smoothing state and calibrated zero-offsets."""
        self._smoother.reset()

    def estimate_raw(self, pose: PoseFrame | None) -> tuple[float, float, float] | None:
        """Compute un-smoothed ``(yaw_deg, tilt_deg, confidence)`` from a pose frame."""
        if pose is None:
            return None

        width = float(pose.frame_width) if pose.frame_width > 0 else 1.0
        height = float(pose.frame_height) if pose.frame_height > 0 else 1.0

        world = pose.world_landmarks or {}
        shoulder = _pair_angles(
            pose.landmarks.get("left_shoulder"),
            pose.landmarks.get("right_shoulder"),
            width=width,
            height=height,
            left_world=world.get("left_shoulder"),
            right_world=world.get("right_shoulder"),
        )
        hip = _pair_angles(
            pose.landmarks.get("left_hip"),
            pose.landmarks.get("right_hip"),
            width=width,
            height=height,
            left_world=world.get("left_hip"),
            right_world=world.get("right_hip"),
        )

        if shoulder is not None and hip is not None:
            s_yaw, s_tilt, s_vis = shoulder
            h_yaw, h_tilt, h_vis = hip
            yaw_rad = _blend_angles(s_yaw, _SHOULDER_WEIGHT, h_yaw, _HIP_WEIGHT)
            tilt_rad = _blend_angles(s_tilt, _SHOULDER_WEIGHT, h_tilt, _HIP_WEIGHT)
            confidence = _SHOULDER_WEIGHT * s_vis + _HIP_WEIGHT * h_vis
        elif shoulder is not None:
            yaw_rad, tilt_rad, confidence = shoulder
        elif hip is not None:
            yaw_rad, tilt_rad, confidence = hip
        else:
            return None

        return (
            math.degrees(yaw_rad),
            math.degrees(tilt_rad),
            min(1.0, max(0.0, confidence)),
        )

    def update(
        self,
        frame_bgr: np.ndarray | None,
        pose: PoseFrame | None,
        timestamp_s: float,
    ) -> OrientationSample | None:
        """Return smoothed, zero-offset orientation from ``pose`` landmarks."""
        del frame_bgr  # Pose provider relies strictly on extracted pose landmarks.
        raw = self.estimate_raw(pose)
        if raw is None:
            return None

        raw_yaw_deg, raw_tilt_deg, confidence = raw
        yaw_deg, tilt_deg = self._smoother.apply(raw_yaw_deg, raw_tilt_deg)
        return OrientationSample(
            timestamp_s=float(timestamp_s),
            yaw_deg=yaw_deg,
            tilt_deg=tilt_deg,
            confidence=confidence,
            source=self.source_name,
        )


def _pair_angles(
    left: Landmark2D | None,
    right: Landmark2D | None,
    *,
    width: float,
    height: float,
    left_world: Landmark2D | None = None,
    right_world: Landmark2D | None = None,
) -> tuple[float, float, float] | None:
    """Compute ``(yaw_rad, tilt_rad, mean_visibility)`` from a left/right landmark pair."""
    if not (_is_valid_landmark(left) and _is_valid_landmark(right)):
        return None
    assert left is not None and right is not None

    # MediaPipe x and z share width-normalized scale; y is height-normalized.
    dx = left.x - right.x
    dz = right.z - left.z
    span_xz = math.hypot(dx, dz)
    if not math.isfinite(span_xz) or span_xz < _MIN_VECTOR_NORM:
        return None

    yaw_rad = math.atan2(dz, dx)
    if _is_valid_landmark(left_world) and _is_valid_landmark(right_world):
        assert left_world is not None and right_world is not None
        wdx = left_world.x - right_world.x
        wdz = right_world.z - left_world.z
        wspan_xz = math.hypot(wdx, wdz)
        if math.isfinite(wspan_xz) and wspan_xz >= _MIN_VECTOR_NORM:
            yaw_rad = math.atan2(wdz, wdx)

    # Convert frontal coordinates to isotropic pixel space so 16:9 and 9:16 match.
    span_px = span_xz * width
    dy_px = (right.y - left.y) * height
    tilt_rad = math.atan2(dy_px, span_px) if math.hypot(span_px, dy_px) >= _MIN_VECTOR_NORM else 0.0

    visibility = 0.5 * (left.visibility + right.visibility)
    return yaw_rad, tilt_rad, visibility


def _is_valid_landmark(lm: Landmark2D | None) -> bool:
    if lm is None:
        return False
    if not (
        math.isfinite(lm.x)
        and math.isfinite(lm.y)
        and math.isfinite(lm.z)
        and math.isfinite(lm.visibility)
    ):
        return False
    return lm.visibility >= _MIN_LANDMARK_VISIBILITY


def _blend_angles(a_rad: float, w_a: float, b_rad: float, w_b: float) -> float:
    """Blend two angles on the unit circle to avoid +/-pi wrap-around artifacts."""
    cos_sum = w_a * math.cos(a_rad) + w_b * math.cos(b_rad)
    sin_sum = w_a * math.sin(a_rad) + w_b * math.sin(b_rad)
    return math.atan2(sin_sum, cos_sum)
