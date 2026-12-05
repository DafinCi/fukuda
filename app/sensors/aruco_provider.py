"""3D ArUco chest/waist marker orientation provider with Pose occlusion fallback."""

import math

import cv2
import numpy as np

from app.models.domain import OrientationSample, PoseFrame
from app.sensors.base import OrientationSmoother, wrap_angle_deg
from app.sensors.pose_provider import PoseOrientationProvider

_AMBIGUITY_ABS_ERR_DIFF_PX = 0.05
_AMBIGUITY_RATIO = 1.25
_MIN_POSE_TIEBREAK_YAW_DEG = 5.0


class ArucoOrientationProvider:
    """Estimate 3D anatomical yaw via OpenCV ArUco + ``SOLVEPNP_IPPE_SQUARE``.

    Falls back to ``PoseOrientationProvider`` whenever the target marker is
    occluded or absent, while forwarding calibration zero-offsets cleanly.
    """

    source_name: str = "camera_aruco"

    def __init__(
        self,
        marker_size_m: float = 0.14,
        marker_id: int = 0,
        fallback_provider: PoseOrientationProvider | None = None,
        ema_alpha: float = 0.3,
    ) -> None:
        size_m = float(marker_size_m)
        if not math.isfinite(size_m) or size_m <= 0.0:
            raise ValueError(f"marker_size_m must be positive, got {marker_size_m!r}")

        self.marker_size_m = size_m
        self.marker_id = int(marker_id)
        self._smoother = OrientationSmoother(ema_alpha=ema_alpha)
        self._fallback_provider = (
            fallback_provider
            if fallback_provider is not None
            else PoseOrientationProvider(ema_alpha=ema_alpha)
        )
        self._last_used_fallback = False
        self._last_raw_yaw_deg: float | None = None
        self._last_diagnostic: str = "not_found"
        self._last_detected_id: int | None = None

        dictionary = cv2.aruco.getPredefinedDictionary(cv2.aruco.DICT_4X4_50)
        detector_params = cv2.aruco.DetectorParameters()
        detector_params.cornerRefinementMethod = cv2.aruco.CORNER_REFINE_SUBPIX
        self._detector = cv2.aruco.ArucoDetector(dictionary, detector_params)

        # SOLVEPNP_IPPE_SQUARE requires TL, TR, BR, BL order in the Z=0 marker plane.
        half = size_m / 2.0
        self._object_points = np.array(
            [
                [-half, half, 0.0],
                [half, half, 0.0],
                [half, -half, 0.0],
                [-half, -half, 0.0],
            ],
            dtype=np.float64,
        )

    @property
    def last_used_fallback(self) -> bool:
        """Whether the most recent ``update()`` fell back to pose estimation."""
        return self._last_used_fallback

    @property
    def last_diagnostic(self) -> str:
        """Diagnostic status from most recent detection: detected, mirrored, wrong_id, or not_found."""
        return self._last_diagnostic

    @property
    def last_detected_id(self) -> int | None:
        """Raw ArUco marker ID seen during most recent detection, if any."""
        return self._last_detected_id

    def set_zero_offset(self, yaw_deg: float, tilt_deg: float) -> None:
        """Set calibration offsets on both ArUco and its fallback pose provider."""
        self._smoother.set_zero_offset(yaw_deg, tilt_deg)
        self._fallback_provider.set_zero_offset(yaw_deg, tilt_deg)

    def reset(self) -> None:
        """Clear smoothing state, zero-offsets, and fallback state for a new trial."""
        self._smoother.reset()
        self._fallback_provider.reset()
        self._last_used_fallback = False
        self._last_raw_yaw_deg = None
        self._last_diagnostic = "not_found"
        self._last_detected_id = None

    def update(
        self,
        frame_bgr: np.ndarray | None,
        pose: PoseFrame | None,
        timestamp_s: float,
        *,
        diagnose_mirror: bool = False,
    ) -> OrientationSample | None:
        """Detect target ArUco marker and solve 3D orientation, or fall back to Pose."""
        pose_raw = (
            self._fallback_provider.estimate_raw(pose)
            if pose is not None and isinstance(self._fallback_provider, PoseOrientationProvider)
            else None
        )

        marker_pose = self._estimate_marker_pose(
            frame_bgr,
            pose_raw,
            diagnose_mirror=diagnose_mirror,
        )
        if marker_pose is None:
            fallback_sample = self._fallback_provider.update(frame_bgr, pose, timestamp_s)
            self._last_used_fallback = fallback_sample is not None
            return fallback_sample

        # Keep fallback pose EMA warm so occlusion transitions stay smooth.
        if pose is not None:
            self._fallback_provider.update(None, pose, timestamp_s)

        raw_yaw_deg, marker_roll_deg, reprojection_err = marker_pose
        raw_tilt_deg = pose_raw[1] if pose_raw is not None else marker_roll_deg

        self._last_raw_yaw_deg = raw_yaw_deg
        self._last_used_fallback = False
        yaw_deg, tilt_deg = self._smoother.apply(raw_yaw_deg, raw_tilt_deg)
        confidence = max(0.1, min(1.0, 1.0 - reprojection_err / 10.0))

        return OrientationSample(
            timestamp_s=float(timestamp_s),
            yaw_deg=yaw_deg,
            tilt_deg=tilt_deg,
            confidence=confidence,
            source=self.source_name,
        )

    def _estimate_marker_pose(
        self,
        frame_bgr: np.ndarray | None,
        pose_raw: tuple[float, float, float] | None,
        *,
        diagnose_mirror: bool = False,
    ) -> tuple[float, float, float] | None:
        self._last_diagnostic = "not_found"
        self._last_detected_id = None

        gray = _to_grayscale(frame_bgr)
        if gray is None:
            return None

        corners, ids, _ = self._detector.detectMarkers(gray)
        flat_ids = ids.reshape(-1) if ids is not None else np.empty(0, dtype=np.int32)
        if flat_ids.size == 0:
            if diagnose_mirror:
                _, flipped_ids, _ = self._detector.detectMarkers(cv2.flip(gray, 1))
                flat_flipped = (
                    flipped_ids.reshape(-1)
                    if flipped_ids is not None
                    else np.empty(0, dtype=np.int32)
                )
                if flat_flipped.size > 0:
                    if np.any(flat_flipped == self.marker_id):
                        self._last_diagnostic = "mirrored"
                        self._last_detected_id = self.marker_id
                    else:
                        self._last_diagnostic = "wrong_id"
                        self._last_detected_id = int(flat_flipped[0])
            return None

        matches = np.where(flat_ids == self.marker_id)[0]
        if matches.size == 0:
            self._last_diagnostic = "wrong_id"
            self._last_detected_id = int(flat_ids[0])
            return None

        image_points = np.ascontiguousarray(
            corners[int(matches[0])].reshape(4, 2), dtype=np.float64
        )
        height, width = gray.shape[:2]
        focal = 0.9 * float(max(width, height))
        camera_matrix = np.array(
            [[focal, 0.0, width / 2.0], [0.0, focal, height / 2.0], [0.0, 0.0, 1.0]],
            dtype=np.float64,
        )

        ok, rvecs, _tvecs, reproj_errs = cv2.solvePnPGeneric(
            self._object_points,
            image_points,
            camera_matrix,
            None,
            flags=cv2.SOLVEPNP_IPPE_SQUARE,
        )
        if not ok or not rvecs:
            return None

        candidates = _extract_candidates(rvecs, reproj_errs)
        if not candidates:
            return None

        self._last_diagnostic = "detected"
        self._last_detected_id = self.marker_id
        return self._select_candidate(candidates, pose_raw)

    def _select_candidate(
        self,
        candidates: list[tuple[float, float, float]],
        pose_raw: tuple[float, float, float] | None,
    ) -> tuple[float, float, float]:
        best = candidates[0]
        if len(candidates) == 1:
            return best

        second = candidates[1]
        err0, err1 = best[2], second[2]
        near_tie = (
            abs(err1 - err0) < _AMBIGUITY_ABS_ERR_DIFF_PX
            and err1 < _AMBIGUITY_RATIO * max(err0, 1e-6)
        )
        if not near_tie:
            return best

        ref_yaw = self._last_raw_yaw_deg
        if ref_yaw is None and pose_raw is not None and abs(pose_raw[0]) > _MIN_POSE_TIEBREAK_YAW_DEG:
            ref_yaw = pose_raw[0]
        if ref_yaw is None:
            return best

        dist0 = abs(wrap_angle_deg(best[0] - ref_yaw))
        dist1 = abs(wrap_angle_deg(second[0] - ref_yaw))
        return second if dist1 < dist0 else best


def _to_grayscale(frame_bgr: np.ndarray | None) -> np.ndarray | None:
    if frame_bgr is None or frame_bgr.size == 0 or frame_bgr.dtype != np.uint8:
        return None
    if frame_bgr.ndim == 2:
        return frame_bgr
    if frame_bgr.ndim == 3 and frame_bgr.shape[2] == 3:
        return cv2.cvtColor(frame_bgr, cv2.COLOR_BGR2GRAY)
    if frame_bgr.ndim == 3 and frame_bgr.shape[2] == 4:
        return cv2.cvtColor(frame_bgr, cv2.COLOR_BGRA2GRAY)
    return None


def _extract_candidates(
    rvecs: list[np.ndarray] | tuple[np.ndarray, ...],
    reproj_errs: np.ndarray | None,
) -> list[tuple[float, float, float]]:
    candidates: list[tuple[float, float, float]] = []
    flat_errs = (
        reproj_errs.reshape(-1) if reproj_errs is not None else np.zeros(len(rvecs))
    )
    for idx, rvec in enumerate(rvecs):
        rot_mat, _ = cv2.Rodrigues(rvec)
        # Marker +Z points out toward the camera; +X points right (participant Left).
        yaw_deg = float(np.degrees(np.arctan2(-rot_mat[0, 2], -rot_mat[2, 2])))
        roll_deg = float(np.degrees(np.arctan2(-rot_mat[1, 0], -rot_mat[1, 1])))
        err = float(flat_errs[idx]) if idx < len(flat_errs) else 0.0
        if np.isfinite(yaw_deg) and np.isfinite(roll_deg) and np.isfinite(err):
            candidates.append((yaw_deg, roll_deg, err))
    candidates.sort(key=lambda item: item[2])
    return candidates
