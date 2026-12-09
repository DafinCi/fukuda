"""3D ArUco chest/waist marker orientation provider with Pose occlusion fallback."""

import math

import cv2
import numpy as np

from app.models.domain import OrientationSample, PoseFrame
from app.sensors.base import (
    SUPPORTED_LENS_PROFILES,
    OrientationSmoother,
    estimate_focal_px,
    wrap_angle_deg,
)
from app.sensors.pose_provider import PoseOrientationProvider

_AMBIGUITY_ABS_ERR_DIFF_PX = 0.65
_AMBIGUITY_RATIO = 3.5
_MAX_BOTH_REPROJ_ERR_PX = 1.5
_MIN_POSE_TIEBREAK_YAW_DEG = 5.0
_MAX_SINGLE_FRAME_FLIP_DEG = 35.0
_ALT_CONTINUITY_MAX_DEG = 25.0
_FLIP_CONFIRM_FRAMES = 3
_POSE_CONFIRM_YAW_DEG = 8.0
_MAX_UPRIGHT_ROLL_DEG = 45.0


class ArucoOrientationProvider:
    """Estimate 3D anatomical yaw via OpenCV ArUco + ``SOLVEPNP_IPPE_SQUARE``.

    Falls back to ``PoseOrientationProvider`` whenever the target marker is
    occluded or absent, using a single unified EMA smoother over separated
    ArUco and Pose zero-offsets.
    """

    source_name: str = "camera_aruco"

    def __init__(
        self,
        marker_size_m: float = 0.14,
        marker_id: int = 0,
        fallback_provider: PoseOrientationProvider | None = None,
        ema_alpha: float = 0.3,
        lens_profile: str = "auto",
    ) -> None:
        size_m = float(marker_size_m)
        if not math.isfinite(size_m) or size_m <= 0.0:
            raise ValueError(f"marker_size_m must be positive, got {marker_size_m!r}")

        self.marker_size_m = size_m
        self.marker_id = int(marker_id)
        self._lens_profile = _validate_lens_profile(lens_profile)
        self._smoother = OrientationSmoother(ema_alpha=ema_alpha)
        self._fallback_provider = (
            fallback_provider
            if fallback_provider is not None
            else PoseOrientationProvider(ema_alpha=ema_alpha)
        )
        self._aruco_zero_yaw = 0.0
        self._aruco_zero_tilt = 0.0
        self._pose_zero_yaw = 0.0
        self._pose_zero_tilt = 0.0

        self._last_used_fallback = False
        self._last_raw_yaw_deg: float | None = None
        self._flip_streak = 0
        self._last_diagnostic: str = "not_found"
        self._last_detected_id: int | None = None
        self._last_unoffset_aruco: tuple[float, float] | None = None
        self._last_unoffset_pose: tuple[float, float] | None = None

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
        """Most recent detection state: detected, mirrored, rotated, wrong_id, or not_found."""
        return self._last_diagnostic

    @property
    def last_detected_id(self) -> int | None:
        """Raw ArUco marker ID seen during most recent detection, if any."""
        return self._last_detected_id

    @property
    def last_unoffset_aruco(self) -> tuple[float, float] | None:
        """Most recent un-offset raw ``(yaw_deg, tilt_deg)`` from ArUco, if detected."""
        return self._last_unoffset_aruco

    @property
    def last_unoffset_pose(self) -> tuple[float, float] | None:
        """Most recent un-offset raw ``(yaw_deg, tilt_deg)`` from Pose, if available."""
        return self._last_unoffset_pose

    def set_lens_profile(self, lens_profile: str) -> None:
        """Update active camera lens FOV profile (``auto``, ``webcam``, or ``phone``)."""
        self._lens_profile = _validate_lens_profile(lens_profile)

    def set_zero_offset(self, yaw_deg: float, tilt_deg: float) -> None:
        """Set identical calibration offsets on both ArUco and fallback Pose."""
        self.set_dual_zero_offset(yaw_deg, tilt_deg, yaw_deg, tilt_deg)

    def set_dual_zero_offset(
        self,
        aruco_yaw_deg: float,
        aruco_tilt_deg: float,
        pose_yaw_deg: float,
        pose_tilt_deg: float,
    ) -> None:
        """Store independent baseline offsets for ArUco and fallback Pose."""
        vals = [float(aruco_yaw_deg), float(aruco_tilt_deg), float(pose_yaw_deg), float(pose_tilt_deg)]
        if not all(math.isfinite(v) for v in vals):
            raise ValueError(f"zero offsets must be finite, got {vals!r}")
        self._aruco_zero_yaw, self._aruco_zero_tilt, self._pose_zero_yaw, self._pose_zero_tilt = vals
        self._smoother.reset()
        self._fallback_provider.set_zero_offset(self._pose_zero_yaw, self._pose_zero_tilt)

    def reset(self) -> None:
        """Clear smoothing state, zero-offsets, and fallback state for a new trial."""
        self._smoother.reset()
        self._fallback_provider.reset()
        self._aruco_zero_yaw = 0.0
        self._aruco_zero_tilt = 0.0
        self._pose_zero_yaw = 0.0
        self._pose_zero_tilt = 0.0
        self._last_used_fallback = False
        self._last_raw_yaw_deg = None
        self._flip_streak = 0
        self._last_diagnostic = "not_found"
        self._last_detected_id = None
        self._last_unoffset_aruco = None
        self._last_unoffset_pose = None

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
        self._last_unoffset_pose = (
            (float(pose_raw[0]), float(pose_raw[1])) if pose_raw is not None else None
        )

        marker_pose = self._estimate_marker_pose(
            frame_bgr,
            pose,
            pose_raw,
            diagnose_mirror=diagnose_mirror,
        )
        if marker_pose is None:
            self._last_unoffset_aruco = None
            if diagnose_mirror or pose_raw is None:
                self._last_used_fallback = False
                return None

            raw_pose_yaw, raw_pose_tilt, pose_conf = pose_raw
            cal_yaw = wrap_angle_deg(raw_pose_yaw - self._pose_zero_yaw)
            cal_tilt = wrap_angle_deg(raw_pose_tilt - self._pose_zero_tilt)
            yaw_deg, tilt_deg = self._smoother.apply(cal_yaw, cal_tilt)
            self._last_raw_yaw_deg = wrap_angle_deg(cal_yaw + self._aruco_zero_yaw)
            self._flip_streak = 0
            self._last_used_fallback = True
            return OrientationSample(
                timestamp_s=float(timestamp_s),
                yaw_deg=yaw_deg,
                tilt_deg=tilt_deg,
                confidence=pose_conf,
                source=self._fallback_provider.source_name,
            )

        raw_yaw_deg, marker_roll_deg, reprojection_err = marker_pose
        raw_tilt_deg = pose_raw[1] if pose_raw is not None else marker_roll_deg
        self._last_unoffset_aruco = (float(raw_yaw_deg), float(raw_tilt_deg))
        self._last_used_fallback = False

        cal_yaw = wrap_angle_deg(raw_yaw_deg - self._aruco_zero_yaw)
        cal_tilt = wrap_angle_deg(raw_tilt_deg - self._aruco_zero_tilt)
        yaw_deg, tilt_deg = self._smoother.apply(cal_yaw, cal_tilt)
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
        pose: PoseFrame | None,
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
        matches = np.where(flat_ids == self.marker_id)[0]

        if matches.size == 0:
            if diagnose_mirror:
                _, flipped_ids, _ = self._detector.detectMarkers(cv2.flip(gray, 1))
                flat_flipped = (
                    flipped_ids.reshape(-1)
                    if flipped_ids is not None
                    else np.empty(0, dtype=np.int32)
                )
                if np.any(flat_flipped == self.marker_id):
                    self._last_diagnostic = "mirrored"
                    self._last_detected_id = self.marker_id
                    return None
                if flat_ids.size > 0:
                    self._last_diagnostic = "wrong_id"
                    self._last_detected_id = int(flat_ids[0])
                    return None
                if flat_flipped.size > 0:
                    self._last_diagnostic = "wrong_id"
                    self._last_detected_id = int(flat_flipped[0])
                return None

            if flat_ids.size > 0:
                self._last_diagnostic = "wrong_id"
                self._last_detected_id = int(flat_ids[0])
            return None

        height, width = gray.shape[:2]
        match_idx = _pick_target_marker_index(corners, matches, pose, width, height)
        image_points = np.ascontiguousarray(
            corners[match_idx].reshape(4, 2), dtype=np.float64
        )
        focal = estimate_focal_px(width, height, self._lens_profile)
        camera_matrix = np.array(
            [[focal, 0.0, width / 2.0], [0.0, focal, height / 2.0], [0.0, 0.0, 1.0]],
            dtype=np.float64,
        )

        candidates: list[tuple[float, float, float]] = []
        ok, rvecs, _tvecs, reproj_errs = cv2.solvePnPGeneric(
            self._object_points,
            image_points,
            camera_matrix,
            None,
            flags=cv2.SOLVEPNP_IPPE_SQUARE,
        )
        if ok and rvecs:
            candidates = _extract_candidates(rvecs, reproj_errs)

        if not candidates:
            ok_it, rvec_it, tvec_it = cv2.solvePnP(
                self._object_points,
                image_points,
                camera_matrix,
                None,
                flags=cv2.SOLVEPNP_ITERATIVE,
            )
            if ok_it and rvec_it is not None and tvec_it is not None:
                proj, _ = cv2.projectPoints(
                    self._object_points, rvec_it, tvec_it, camera_matrix, None
                )
                err_px = float(np.mean(np.linalg.norm(proj.reshape(4, 2) - image_points, axis=1)))
                candidates = _extract_candidates([rvec_it], np.array([err_px]))

        if not candidates:
            return None

        selected = self._select_candidate(candidates, pose_raw)
        if diagnose_mirror and abs(selected[1]) > _MAX_UPRIGHT_ROLL_DEG:
            self._last_diagnostic = "rotated"
            self._last_detected_id = self.marker_id
            return None

        self._last_raw_yaw_deg = selected[0]
        self._last_diagnostic = "detected"
        self._last_detected_id = self.marker_id
        return selected

    def _select_candidate(
        self,
        candidates: list[tuple[float, float, float]],
        pose_raw: tuple[float, float, float] | None,
    ) -> tuple[float, float, float]:
        best = candidates[0]
        if len(candidates) == 1:
            self._flip_streak = 0
            return best

        second = candidates[1]
        err0, err1 = best[2], second[2]
        near_tie = (
            abs(err1 - err0) < _AMBIGUITY_ABS_ERR_DIFF_PX
            and err1 < _AMBIGUITY_RATIO * max(err0, 1e-6)
        )
        both_low_err = err0 < _MAX_BOTH_REPROJ_ERR_PX and err1 < _MAX_BOTH_REPROJ_ERR_PX

        ref_yaw = self._last_raw_yaw_deg
        if ref_yaw is None and pose_raw is not None:
            pose_cal = wrap_angle_deg(pose_raw[0] - self._pose_zero_yaw)
            if abs(pose_cal) >= _MIN_POSE_TIEBREAK_YAW_DEG:
                ref_yaw = wrap_angle_deg(pose_cal + self._aruco_zero_yaw)

        chosen = best
        alt = second
        if ref_yaw is not None and (near_tie or both_low_err):
            dist0 = abs(wrap_angle_deg(best[0] - ref_yaw))
            dist1 = abs(wrap_angle_deg(second[0] - ref_yaw))
            if dist1 < dist0:
                chosen, alt = second, best

        if self._last_raw_yaw_deg is not None:
            jump_chosen = abs(wrap_angle_deg(chosen[0] - self._last_raw_yaw_deg))
            jump_alt = abs(wrap_angle_deg(alt[0] - self._last_raw_yaw_deg))
            if jump_chosen > _MAX_SINGLE_FRAME_FLIP_DEG and jump_alt < _ALT_CONTINUITY_MAX_DEG:
                pose_confirms = False
                if pose_raw is not None:
                    pose_cal = wrap_angle_deg(pose_raw[0] - self._pose_zero_yaw)
                    chosen_cal = wrap_angle_deg(chosen[0] - self._aruco_zero_yaw)
                    if abs(pose_cal) >= _POSE_CONFIRM_YAW_DEG and (pose_cal * chosen_cal) > 0.0:
                        pose_confirms = True
                if not pose_confirms:
                    self._flip_streak += 1
                    if self._flip_streak < _FLIP_CONFIRM_FRAMES:
                        return alt

        self._flip_streak = 0
        return chosen


def _validate_lens_profile(lens_profile: str) -> str:
    cleaned = str(lens_profile).strip().lower()
    if cleaned not in SUPPORTED_LENS_PROFILES:
        raise ValueError(
            f"Unsupported lens_profile={lens_profile!r}; expected one of {SUPPORTED_LENS_PROFILES}"
        )
    return cleaned


def _pick_target_marker_index(
    corners: tuple[np.ndarray, ...] | list[np.ndarray],
    matches: np.ndarray,
    pose: PoseFrame | None,
    width: int,
    height: int,
) -> int:
    if matches.size <= 1 or pose is None:
        return int(matches[0])

    torso_pts: list[tuple[float, float]] = []
    for key in ("left_shoulder", "right_shoulder", "left_hip", "right_hip"):
        lm = pose.landmarks.get(key)
        if lm is not None and math.isfinite(lm.x) and math.isfinite(lm.y) and lm.visibility >= 0.2:
            torso_pts.append((lm.x * width, lm.y * height))
    if not torso_pts:
        return int(matches[0])

    cx = sum(p[0] for p in torso_pts) / len(torso_pts)
    cy = sum(p[1] for p in torso_pts) / len(torso_pts)

    best_idx = int(matches[0])
    best_dist = float("inf")
    for m in matches:
        pts = corners[int(m)].reshape(4, 2)
        mx = float(np.mean(pts[:, 0]))
        my = float(np.mean(pts[:, 1]))
        d = math.hypot(mx - cx, my - cy)
        if d < best_dist:
            best_dist = d
            best_idx = int(m)
    return best_idx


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
