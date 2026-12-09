"""Modular orientation provider protocol and angle smoothing utilities."""

from collections.abc import Sequence
from dataclasses import dataclass
import math
from typing import Protocol, runtime_checkable

import numpy as np

from app.models.domain import OrientationSample, PoseFrame


@runtime_checkable
class OrientationProvider(Protocol):
    """Unified interface for Pose, ArUco 3D, and future Phase 2 IMU sensors.

    Global anatomical coordinate contract (unmirrored upright camera frame):
    - ``yaw_deg < 0``: participant turning toward anatomical Left (``Kiri``).
    - ``yaw_deg > 0``: participant turning toward anatomical Right (``Kanan``).
    - ``tilt_deg < 0``: participant leaning toward anatomical Left.
    - ``tilt_deg > 0``: participant leaning toward anatomical Right.
    """

    source_name: str

    def set_zero_offset(self, yaw_deg: float, tilt_deg: float) -> None:
        """Set calibration baseline offsets subtracted from subsequent readings."""
        ...

    def reset(self) -> None:
        """Clear internal smoothing state and zero-offsets for a fresh trial."""
        ...

    def update(
        self,
        frame_bgr: np.ndarray | None,
        pose: PoseFrame | None,
        timestamp_s: float,
    ) -> OrientationSample | None:
        """Compute the next orientation sample or ``None`` if unavailable."""
        ...


def validate_ema_alpha(ema_alpha: float) -> float:
    """Validate that ``ema_alpha`` lies in ``(0.0, 1.0]``."""
    alpha = float(ema_alpha)
    if not (0.0 < alpha <= 1.0):
        raise ValueError(f"ema_alpha must be in (0.0, 1.0], got {ema_alpha!r}")
    return alpha


def wrap_angle_deg(angle_deg: float) -> float:
    """Wrap an angle in degrees to the principal interval ``[-180.0, 180.0)``."""
    wrapped = (float(angle_deg) + 180.0) % 360.0 - 180.0
    # Keep +180 normalized cleanly while preserving -0.0 elimination.
    return 0.0 if wrapped == 0.0 else wrapped


SUPPORTED_LENS_PROFILES: tuple[str, ...] = ("auto", "webcam", "phone")
_WEBCAM_LONG_EDGE_FOV_DEG = 62.0
_PHONE_LONG_EDGE_FOV_DEG = 75.0


def estimate_focal_px(
    width: int,
    height: int,
    lens_profile: str = "auto",
) -> float:
    """Estimate camera focal length in pixels from frame dimensions and lens profile."""
    profile = str(lens_profile).strip().lower()
    if profile not in SUPPORTED_LENS_PROFILES:
        raise ValueError(
            f"Unsupported lens_profile={lens_profile!r}; expected one of {SUPPORTED_LENS_PROFILES}"
        )
    w = float(width)
    h = float(height)
    if not (math.isfinite(w) and math.isfinite(h) and w > 0.0 and h > 0.0):
        raise ValueError(f"Frame dimensions must be positive and finite, got {width}x{height}")

    resolved = ("phone" if h > w else "webcam") if profile == "auto" else profile
    fov_deg = _PHONE_LONG_EDGE_FOV_DEG if resolved == "phone" else _WEBCAM_LONG_EDGE_FOV_DEG
    return (0.5 * max(w, h)) / math.tan(math.radians(0.5 * fov_deg))


def circular_mean_deg(angles_deg: Sequence[float]) -> float:
    """Compute circular mean in ``[-180.0, 180.0)`` safe across ``+/-180`` wrap-around."""
    sin_sum = 0.0
    cos_sum = 0.0
    count = 0
    for angle in angles_deg:
        val = float(angle)
        if not math.isfinite(val):
            continue
        rad = math.radians(val)
        sin_sum += math.sin(rad)
        cos_sum += math.cos(rad)
        count += 1
    if count == 0 or math.hypot(sin_sum, cos_sum) < 1e-12:
        return 0.0
    return wrap_angle_deg(math.degrees(math.atan2(sin_sum, cos_sum)))


@dataclass
class OrientationSmoother:
    """Shared EMA smoothing and zero-offset state for orientation providers."""

    ema_alpha: float
    _smoothed_yaw_deg: float | None = None
    _smoothed_tilt_deg: float | None = None
    _zero_yaw_deg: float = 0.0
    _zero_tilt_deg: float = 0.0

    def __post_init__(self) -> None:
        self.ema_alpha = validate_ema_alpha(self.ema_alpha)

    def set_zero_offset(self, yaw_deg: float, tilt_deg: float) -> None:
        """Store baseline yaw and tilt offsets (in degrees)."""
        yaw = float(yaw_deg)
        tilt = float(tilt_deg)
        if not (math.isfinite(yaw) and math.isfinite(tilt)):
            raise ValueError(
                f"zero offsets must be finite, got ({yaw_deg!r}, {tilt_deg!r})"
            )
        self._zero_yaw_deg = yaw
        self._zero_tilt_deg = tilt

    def reset(self) -> None:
        """Clear EMA history and reset zero-offsets back to ``(0.0, 0.0)``."""
        self._smoothed_yaw_deg = None
        self._smoothed_tilt_deg = None
        self._zero_yaw_deg = 0.0
        self._zero_tilt_deg = 0.0

    def apply(
        self,
        raw_yaw_deg: float,
        raw_tilt_deg: float,
    ) -> tuple[float, float]:
        """Apply shortest-arc EMA smoothing and subtract calibrated zero-offsets."""
        self._smoothed_yaw_deg = _smooth_angle_deg(
            self._smoothed_yaw_deg, raw_yaw_deg, self.ema_alpha
        )
        self._smoothed_tilt_deg = _smooth_angle_deg(
            self._smoothed_tilt_deg, raw_tilt_deg, self.ema_alpha
        )
        yaw_out = wrap_angle_deg(self._smoothed_yaw_deg - self._zero_yaw_deg)
        tilt_out = wrap_angle_deg(self._smoothed_tilt_deg - self._zero_tilt_deg)
        return yaw_out, tilt_out


def _smooth_angle_deg(
    prev_deg: float | None, current_deg: float, alpha: float
) -> float:
    if prev_deg is None:
        return wrap_angle_deg(current_deg)
    delta = wrap_angle_deg(current_deg - prev_deg)
    return wrap_angle_deg(prev_deg + alpha * delta)
