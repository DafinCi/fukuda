"""Modular orientation provider protocol and angle smoothing utilities."""

import math
from dataclasses import dataclass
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
