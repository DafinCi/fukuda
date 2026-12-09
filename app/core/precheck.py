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
_HEAD_LANDMARKS: tuple[str, ...] = ("left_ear", "right_ear", "nose")

_FRAME_MARGIN_MIN = 0.02
_FRAME_MARGIN_MAX = 0.98
_CENTER_X_MIN = 0.25
_CENTER_X_MAX = 0.75
_LANDSCAPE_SPAN_MIN = 0.38
_LANDSCAPE_SPAN_MAX = 0.88
_PORTRAIT_SPAN_MIN = 0.30
_PORTRAIT_SPAN_MAX = 0.86
_MIN_MEAN_LUMINANCE = 40.0
_BACKLIGHT_FRAME_MIN_MEAN = 150.0
_BACKLIGHT_TORSO_MAX_MEAN = 50.0
_BACKLIGHT_RATIO_MIN = 3.2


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

        lighting_ok, lighting_msg = _check_lighting(frame_bgr, pose, self.min_visibility)
        if not lighting_ok and lighting_msg:
            messages.append(lighting_msg)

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
                    "Seluruh tubuh dari kepala hingga pergelangan kaki harus terlihat jelas dan tidak terpotong."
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
    """Build actionable Indonesian guidance for missing, mirrored, rotated, or wrong-ID markers."""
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
    if aruco_issue == "rotated":
        return (
            "Kartu ArUco tertempel miring atau terbalik. Putar kartu hingga tanda ▲ ATAS menghadap lurus ke atas.",
            "rotated",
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


def _check_lighting(
    frame_bgr: np.ndarray | None,
    pose: PoseFrame | None = None,
    min_visibility: float = 0.5,
) -> tuple[bool, str]:
    if frame_bgr is None or frame_bgr.size == 0:
        return False, "Pencahayaan terlalu gelap. Tambah lampu ruangan agar tubuh terlihat jelas."
    if frame_bgr.ndim == 2:
        gray = frame_bgr
    elif frame_bgr.ndim == 3 and frame_bgr.shape[2] == 3:
        gray = cv2.cvtColor(frame_bgr, cv2.COLOR_BGR2GRAY)
    elif frame_bgr.ndim == 3 and frame_bgr.shape[2] == 4:
        gray = cv2.cvtColor(frame_bgr, cv2.COLOR_BGRA2GRAY)
    else:
        return False, "Pencahayaan terlalu gelap. Tambah lampu ruangan agar tubuh terlihat jelas."

    frame_mean = float(np.mean(gray))
    torso_mean = _torso_roi_mean(gray, pose, min_visibility)
    if torso_mean is not None:
        if (
            frame_mean >= _BACKLIGHT_FRAME_MIN_MEAN
            and torso_mean < _BACKLIGHT_TORSO_MAX_MEAN
            and (frame_mean / max(torso_mean, 1.0)) >= _BACKLIGHT_RATIO_MIN
        ):
            return (
                False,
                "Cahaya latar di belakang peserta terlalu silau (siluet/backlight). "
                "Hindari membelakangi jendela atau tambah lampu dari arah depan.",
            )
        if torso_mean < _MIN_MEAN_LUMINANCE:
            return (
                False,
                "Pencahayaan pada tubuh peserta terlalu gelap. Tambah lampu ruangan agar tubuh terlihat jelas.",
            )
        return True, ""

    if frame_mean < _MIN_MEAN_LUMINANCE:
        return False, "Pencahayaan terlalu gelap. Tambah lampu ruangan agar tubuh terlihat jelas."
    return True, ""


def _torso_roi_mean(
    gray: np.ndarray,
    pose: PoseFrame | None,
    min_visibility: float,
) -> float | None:
    if pose is None or gray.ndim != 2 or gray.shape[0] < 8 or gray.shape[1] < 8:
        return None
    pts: list[Landmark2D] = []
    for key in ("left_shoulder", "right_shoulder", "left_hip", "right_hip"):
        lm = pose.landmarks.get(key)
        if not _is_valid_landmark(lm) or lm is None or lm.visibility < min_visibility:
            return None
        pts.append(lm)

    h, w = gray.shape[:2]
    xs = [max(0.0, min(1.0, p.x)) * (w - 1) for p in pts]
    ys = [max(0.0, min(1.0, p.y)) * (h - 1) for p in pts]
    x0 = max(0, int(math.floor(min(xs))))
    x1 = min(w, int(math.ceil(max(xs))) + 1)
    y0 = max(0, int(math.floor(min(ys))))
    y1 = min(h, int(math.ceil(max(ys))) + 1)
    if (x1 - x0) < 8:
        cx = (x0 + x1) // 2
        x0 = max(0, min(w - 8, cx - 4))
        x1 = min(w, x0 + 8)
    if (y1 - y0) < 8:
        cy = (y0 + y1) // 2
        y0 = max(0, min(h - 8, cy - 4))
        y1 = min(h, y0 + 8)
    roi = gray[y0:y1, x0:x1]
    if roi.size == 0:
        return None
    return float(np.mean(roi))


def _is_valid_landmark(lm: Landmark2D | None) -> bool:
    if lm is None:
        return False
    return (
        math.isfinite(lm.x)
        and math.isfinite(lm.y)
        and math.isfinite(lm.visibility)
    )


def _is_visible_in_margin(lm: Landmark2D | None, min_visibility: float) -> bool:
    if not _is_valid_landmark(lm):
        return False
    assert lm is not None
    if lm.visibility < min_visibility:
        return False
    return (_FRAME_MARGIN_MIN <= lm.x <= _FRAME_MARGIN_MAX) and (
        _FRAME_MARGIN_MIN <= lm.y <= _FRAME_MARGIN_MAX
    )


def _has_visible_head(pose: PoseFrame, min_visibility: float) -> bool:
    return any(
        _is_visible_in_margin(pose.landmarks.get(key), min_visibility)
        for key in _HEAD_LANDMARKS
    )


def _check_core_landmarks(pose: PoseFrame, min_visibility: float) -> bool:
    for key in _CORE_LANDMARKS:
        if not _is_visible_in_margin(pose.landmarks.get(key), min_visibility):
            return False
    return _has_visible_head(pose, min_visibility)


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
    visible_tops = [
        lm.y
        for key in _HEAD_LANDMARKS
        if _is_visible_in_margin(lm := pose.landmarks.get(key), min_visibility) and lm is not None
    ]
    visible_ankles = [
        lm.y
        for key in ("left_ankle", "right_ankle")
        if _is_valid_landmark(lm := pose.landmarks.get(key))
        and lm is not None
        and lm.visibility >= min_visibility
    ]

    if not visible_tops or not visible_ankles:
        return False, None

    is_portrait = pose.frame_height > pose.frame_width
    span_min = _PORTRAIT_SPAN_MIN if is_portrait else _LANDSCAPE_SPAN_MIN
    span_max = _PORTRAIT_SPAN_MAX if is_portrait else _LANDSCAPE_SPAN_MAX

    body_span = max(visible_ankles) - min(visible_tops)
    if body_span < span_min:
        return (
            False,
            "Peserta terlalu jauh dari kamera. Maju lebih dekat agar ukuran tubuh memadai.",
        )
    if body_span > span_max:
        return (
            False,
            "Peserta terlalu dekat dengan kamera. Mundur lebih jauh agar tubuh tidak terpotong.",
        )
    return True, None
