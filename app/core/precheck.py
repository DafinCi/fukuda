"""Pre-test readiness verification with Indonesian operator guidance."""

import math

import cv2
import numpy as np

from app.models.domain import Landmark2D, PoseFrame, PrecheckStatus

_CORE_LANDMARKS: tuple[str, ...] = (
    "left_shoulder",
    "right_shoulder",
    "left_hip",
    "right_hip",
    "left_knee",
    "right_knee",
    "left_ankle",
    "right_ankle",
)

_FRAME_MARGIN_MIN = 0.02
_FRAME_MARGIN_MAX = 0.98
_CENTER_X_MIN = 0.25
_CENTER_X_MAX = 0.75
_BODY_SPAN_MIN = 0.40
_BODY_SPAN_MAX = 0.92
_MIN_MEAN_LUMINANCE = 40.0


class PreTestChecker:
    """Evaluate camera framing, lighting, full-body visibility, and optional ArUco."""

    def __init__(self, require_aruco: bool = False, min_visibility: float = 0.5) -> None:
        vis = float(min_visibility)
        if not math.isfinite(vis) or not (0.0 <= vis <= 1.0):
            raise ValueError(f"min_visibility must be in [0.0, 1.0], got {min_visibility!r}")
        self.require_aruco = bool(require_aruco)
        self.min_visibility = vis

    def evaluate(
        self,
        frame_bgr: np.ndarray,
        pose: PoseFrame | None,
        aruco_detected: bool | None = None,
        *,
        aruco_issue: str | None = None,
        aruco_detected_id: int | None = None,
        expected_aruco_id: int = 0,
        mirror_enabled: bool | None = None,
    ) -> PrecheckStatus:
        """Check whether lighting, body framing, scale, and ArUco marker are ready."""
        messages: list[str] = []

        lighting_ok = _check_lighting(frame_bgr)
        if not lighting_ok:
            messages.append(
                "Pencahayaan terlalu gelap. Tambah lampu ruangan agar tubuh terlihat jelas."
            )

        if pose is None:
            full_body_visible = False
            centered = False
            scale_ok = False
            messages.append(
                "Tubuh peserta belum terdeteksi. Pastikan seluruh badan menghadap kamera."
            )
        else:
            full_body_visible = _check_core_landmarks(pose, self.min_visibility)
            if not full_body_visible:
                messages.append(
                    "Seluruh tubuh dari bahu hingga pergelangan kaki harus terlihat jelas dan tidak terpotong."
                )

            centered = _check_centering(pose, self.min_visibility)
            if not centered:
                messages.append(
                    "Posisi peserta kurang di tengah layar. Geser ke bagian tengah frame."
                )

            scale_ok, scale_msg = _check_scale(pose, self.min_visibility)
            if not scale_ok and scale_msg:
                messages.append(scale_msg)

        if self.require_aruco:
            aruco_visible: bool | None = aruco_detected is True
            aruco_ok = aruco_visible
            resolved_issue: str | None = None
            resolved_id: int | None = (
                int(aruco_detected_id) if aruco_detected_id is not None else None
            )
            if not aruco_ok:
                aruco_msg, resolved_issue = _aruco_failure_guidance(
                    aruco_issue=aruco_issue,
                    aruco_detected_id=resolved_id,
                    expected_aruco_id=int(expected_aruco_id),
                    mirror_enabled=bool(mirror_enabled),
                )
                messages.append(aruco_msg)
        else:
            aruco_visible = aruco_detected
            aruco_ok = True
            resolved_issue = None
            resolved_id = None

        ready = full_body_visible and centered and scale_ok and lighting_ok and aruco_ok
        if ready and not messages:
            messages.append(
                "Posisi tubuh, jarak, dan pencahayaan siap. Tekan Mulai Kalibrasi."
            )

        resolved_mirror: bool | None = (
            None if mirror_enabled is None else bool(mirror_enabled)
        )
        return PrecheckStatus(
            full_body_visible=full_body_visible,
            centered=centered,
            scale_ok=scale_ok,
            lighting_ok=lighting_ok,
            aruco_visible=aruco_visible,
            ready=ready,
            messages=tuple(messages),
            aruco_issue=resolved_issue,
            aruco_detected_id=resolved_id,
            mirror_enabled=resolved_mirror,
        )


def _aruco_failure_guidance(
    *,
    aruco_issue: str | None,
    aruco_detected_id: int | None,
    expected_aruco_id: int,
    mirror_enabled: bool,
) -> tuple[str, str | None]:
    """Build actionable Indonesian guidance for missing, mirrored, or wrong-ID markers."""
    if aruco_issue == "mirrored":
        if mirror_enabled:
            return (
                "Marker ArUco terdeteksi terbalik cermin saat 'Cerminkan Horizontal' aktif. "
                "Klik 'Matikan Cermin Horizontal' agar orientasi kembali normal "
                "(pastikan kertas cetak tidak terbalik).",
                "mirrored",
            )
        return (
            "Marker ArUco terdeteksi terbalik cermin (umum pada kamera depan/DroidCam). "
            "Klik 'Aktifkan Cermin Horizontal Sekarang' atau pakai kamera belakang / "
            "matikan Mirror di DroidCam (pastikan kertas cetak tidak terbalik).",
            "mirrored",
        )
    if aruco_issue == "wrong_id":
        if aruco_detected_id is not None:
            return (
                f"Marker ArUco salah ID (terdeteksi ID {aruco_detected_id}, dibutuhkan ID {expected_aruco_id}). "
                "Cetak ulang dari app/assets/aruco_marker_14cm.pdf.",
                "wrong_id",
            )
        return (
            f"Marker ArUco salah ID (dibutuhkan ID {expected_aruco_id}). "
            "Cetak ulang dari app/assets/aruco_marker_14cm.pdf.",
            "wrong_id",
        )
    return (
        "Marker ArUco belum terdeteksi. Pastikan kartu ArUco menghadap kamera.",
        None,
    )


def _check_lighting(frame_bgr: np.ndarray | None) -> bool:
    if frame_bgr is None or frame_bgr.size == 0:
        return False
    if frame_bgr.ndim == 2:
        gray = frame_bgr
    elif frame_bgr.ndim == 3 and frame_bgr.shape[2] == 3:
        gray = cv2.cvtColor(frame_bgr, cv2.COLOR_BGR2GRAY)
    elif frame_bgr.ndim == 3 and frame_bgr.shape[2] == 4:
        gray = cv2.cvtColor(frame_bgr, cv2.COLOR_BGRA2GRAY)
    else:
        return False
    return float(np.mean(gray)) >= _MIN_MEAN_LUMINANCE


def _is_valid_landmark(lm: Landmark2D | None) -> bool:
    if lm is None:
        return False
    return (
        math.isfinite(lm.x)
        and math.isfinite(lm.y)
        and math.isfinite(lm.visibility)
    )


def _check_core_landmarks(pose: PoseFrame, min_visibility: float) -> bool:
    for key in _CORE_LANDMARKS:
        lm = pose.landmarks.get(key)
        if not _is_valid_landmark(lm):
            return False
        assert lm is not None
        if lm.visibility < min_visibility:
            return False
        if not (_FRAME_MARGIN_MIN <= lm.x <= _FRAME_MARGIN_MAX):
            return False
        if not (_FRAME_MARGIN_MIN <= lm.y <= _FRAME_MARGIN_MAX):
            return False
    return True


def _check_centering(pose: PoseFrame, min_visibility: float) -> bool:
    left_hip = pose.landmarks.get("left_hip")
    right_hip = pose.landmarks.get("right_hip")
    if not (_is_valid_landmark(left_hip) and _is_valid_landmark(right_hip)):
        return False
    assert left_hip is not None and right_hip is not None
    if left_hip.visibility < min_visibility or right_hip.visibility < min_visibility:
        return False
    hip_center_x = 0.5 * (left_hip.x + right_hip.x)
    return _CENTER_X_MIN <= hip_center_x <= _CENTER_X_MAX


def _check_scale(pose: PoseFrame, min_visibility: float) -> tuple[bool, str | None]:
    top_candidates = [
        pose.landmarks.get(key)
        for key in ("nose", "left_ear", "right_ear")
    ]
    visible_tops = [
        lm.y
        for lm in top_candidates
        if _is_valid_landmark(lm) and lm is not None and lm.visibility >= min_visibility
    ]
    if not visible_tops:
        shoulder_candidates = [
            pose.landmarks.get(key) for key in ("left_shoulder", "right_shoulder")
        ]
        visible_tops = [
            lm.y
            for lm in shoulder_candidates
            if _is_valid_landmark(lm) and lm is not None and lm.visibility >= min_visibility
        ]

    ankle_candidates = [pose.landmarks.get(key) for key in ("left_ankle", "right_ankle")]
    visible_ankles = [
        lm.y
        for lm in ankle_candidates
        if _is_valid_landmark(lm) and lm is not None and lm.visibility >= min_visibility
    ]

    if not visible_tops or not visible_ankles:
        return False, None

    body_span = max(visible_ankles) - min(visible_tops)
    if body_span < _BODY_SPAN_MIN:
        return (
            False,
            "Peserta terlalu jauh dari kamera. Maju lebih dekat agar ukuran tubuh memadai.",
        )
    if body_span > _BODY_SPAN_MAX:
        return (
            False,
            "Peserta terlalu dekat dengan kamera. Mundur lebih jauh agar tubuh tidak terpotong.",
        )
    return True, None
