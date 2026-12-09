"""Tests for Pose and ArUco 3D orientation providers and anatomical sign contracts."""

import cv2
import numpy as np
import pytest

from app.models.domain import Landmark2D, PoseFrame
from app.sensors.aruco_provider import ArucoOrientationProvider
from app.sensors.base import OrientationProvider
from app.sensors.pose_provider import PoseOrientationProvider


def _pose_with_turn(
    yaw_rad: float = 0.0,
    tilt_rad: float = 0.0,
    frame_width: int = 640,
    frame_height: int = 480,
) -> PoseFrame:
    # Unmirrored camera facing participant: anatomical LEFT shoulder is on image RIGHT (+x).
    # Turning toward anatomical LEFT (yaw < 0) moves left shoulder BACK (+z) and right shoulder FORWARD (-z).
    half_w = 0.15
    dx = half_w * np.cos(yaw_rad)
    dz = half_w * np.sin(yaw_rad)
    dy = half_w * np.sin(tilt_rad)
    # Anatomical Left lean (tilt < 0): left shoulder drops lower (larger image y).
    lm = {
        "left_shoulder": Landmark2D(x=0.5 + dx, y=0.3 - dy, z=-dz, visibility=0.95),
        "right_shoulder": Landmark2D(x=0.5 - dx, y=0.3 + dy, z=+dz, visibility=0.95),
        "left_hip": Landmark2D(x=0.5 + 0.8 * dx, y=0.6 - 0.8 * dy, z=-0.8 * dz, visibility=0.95),
        "right_hip": Landmark2D(x=0.5 - 0.8 * dx, y=0.6 + 0.8 * dy, z=+0.8 * dz, visibility=0.95),
    }
    return PoseFrame(timestamp_s=1.0, landmarks=lm, frame_width=frame_width, frame_height=frame_height)


def _render_projected_aruco(
    marker_id: int = 0,
    yaw_deg: float = 0.0,
    tilt_deg: float = 0.0,
    distance_m: float = 1.5,
    width: int = 640,
    height: int = 480,
    marker_size_m: float = 0.14,
) -> np.ndarray:
    """Render an upright perspective-projected ArUco marker facing the camera.

    Uses the exact anatomical contract:
    - yaw_deg < 0: participant turns toward anatomical Left (chest normal tilts toward +X image right)
    - yaw_deg > 0: participant turns toward anatomical Right (chest normal tilts toward -X image left)
    - tilt_deg < 0: participant leans toward anatomical Left (left side drops toward +Y image down)
    """
    aruco_dict = cv2.aruco.getPredefinedDictionary(cv2.aruco.DICT_4X4_50)
    marker = cv2.aruco.generateImageMarker(aruco_dict, marker_id, 400)
    padded = np.full((480, 480, 3), 255, dtype=np.uint8)
    padded[40:440, 40:440] = cv2.cvtColor(marker, cv2.COLOR_GRAY2BGR)
    src_corners = np.array([[40, 40], [440, 40], [440, 440], [40, 440]], dtype=np.float32)

    half = marker_size_m / 2.0
    obj_pts = np.array(
        [[-half, half, 0.0], [half, half, 0.0], [half, -half, 0.0], [-half, -half, 0.0]],
        dtype=np.float64,
    )
    f = 0.9 * max(width, height)
    camera_matrix = np.array(
        [[f, 0.0, width / 2.0], [0.0, f, height / 2.0], [0.0, 0.0, 1.0]],
        dtype=np.float64,
    )

    th = np.deg2rad(yaw_deg)
    rh = np.deg2rad(tilt_deg)
    r_yaw = np.array(
        [[np.cos(th), 0.0, np.sin(th)], [0.0, 1.0, 0.0], [-np.sin(th), 0.0, np.cos(th)]],
        dtype=np.float64,
    )
    r_base = np.diag([1.0, -1.0, -1.0])
    r_roll = np.array(
        [[np.cos(rh), -np.sin(rh), 0.0], [np.sin(rh), np.cos(rh), 0.0], [0.0, 0.0, 1.0]],
        dtype=np.float64,
    )
    r_true = r_yaw @ r_base @ r_roll
    t_true = np.array([[0.0], [0.0], [distance_m]], dtype=np.float64)
    rvec_true, _ = cv2.Rodrigues(r_true)

    projected, _ = cv2.projectPoints(obj_pts, rvec_true, t_true, camera_matrix, None)
    homography, _ = cv2.findHomography(src_corners, projected.reshape(4, 2).astype(np.float32))
    return cv2.warpPerspective(padded, homography, (width, height), borderValue=(255, 255, 255))


def test_pose_provider_anatomical_left_right_and_tilt_signs():
    p = PoseOrientationProvider(ema_alpha=1.0)
    left_turn = p.update(None, _pose_with_turn(yaw_rad=-np.deg2rad(30.0)), 1.0)
    assert left_turn is not None and left_turn.yaw_deg < -20.0
    p.reset()
    right_turn = p.update(None, _pose_with_turn(yaw_rad=np.deg2rad(30.0)), 2.0)
    assert right_turn is not None and right_turn.yaw_deg > 20.0
    p.reset()
    left_lean = p.update(None, _pose_with_turn(tilt_rad=-np.deg2rad(10.0)), 3.0)
    assert left_lean is not None and left_lean.tilt_deg < -5.0


def test_pose_provider_applies_zero_offset():
    p = PoseOrientationProvider(ema_alpha=1.0)
    p.set_zero_offset(yaw_deg=10.0, tilt_deg=-2.0)
    sample = p.update(None, _pose_with_turn(yaw_rad=np.deg2rad(10.0), tilt_rad=-np.deg2rad(2.0)), 1.0)
    assert sample is not None
    assert abs(sample.yaw_deg) < 2.0
    assert abs(sample.tilt_deg) < 1.0


def test_aruco_provider_detects_marker_and_falls_back_on_occlusion():
    aruco_dict = cv2.aruco.getPredefinedDictionary(cv2.aruco.DICT_4X4_50)
    marker_img = cv2.aruco.generateImageMarker(aruco_dict, 0, 160)
    canvas = np.full((480, 640, 3), 255, dtype=np.uint8)
    canvas[160:320, 240:400] = cv2.cvtColor(marker_img, cv2.COLOR_GRAY2BGR)
    provider = ArucoOrientationProvider(marker_size_m=0.14, ema_alpha=1.0)
    pose = _pose_with_turn(yaw_rad=0.0)
    s_visible = provider.update(canvas, pose, 1.0)
    assert s_visible is not None and s_visible.source == "camera_aruco"
    assert abs(s_visible.yaw_deg) < 5.0 and provider.last_used_fallback is False
    # Blank frame simulates arm occlusion -> seamless fallback to PoseOrientationProvider
    blank = np.full((480, 640, 3), 255, dtype=np.uint8)
    s_occluded = provider.update(blank, _pose_with_turn(yaw_rad=np.deg2rad(25.0)), 1.1)
    assert s_occluded is not None and provider.last_used_fallback is True
    assert s_occluded.yaw_deg > 15.0


def test_aruco_provider_perspective_projected_anatomical_signs_match_pose():
    provider = ArucoOrientationProvider(marker_size_m=0.14, ema_alpha=1.0)

    left_frame = _render_projected_aruco(yaw_deg=-30.0, tilt_deg=-12.0)
    left_sample = provider.update(left_frame, None, 1.0)
    assert left_sample is not None
    assert left_sample.source == "camera_aruco"
    assert left_sample.yaw_deg < -20.0
    assert left_sample.tilt_deg < -6.0

    provider.reset()
    right_frame = _render_projected_aruco(yaw_deg=30.0, tilt_deg=12.0)
    right_sample = provider.update(right_frame, None, 2.0)
    assert right_sample is not None
    assert right_sample.source == "camera_aruco"
    assert right_sample.yaw_deg > 20.0
    assert right_sample.tilt_deg > 6.0


def test_providers_reset_clears_smoothing_and_zero_offsets():
    pose_provider = PoseOrientationProvider(ema_alpha=0.25)
    pose_provider.set_zero_offset(yaw_deg=15.0, tilt_deg=-3.0)
    pose_provider.update(None, _pose_with_turn(yaw_rad=np.deg2rad(35.0)), 1.0)
    pose_provider.reset()
    after_reset = pose_provider.update(None, _pose_with_turn(yaw_rad=np.deg2rad(20.0)), 2.0)
    assert after_reset is not None
    assert abs(after_reset.yaw_deg - 20.0) < 0.5
    assert abs(after_reset.tilt_deg) < 0.5

    aruco_provider = ArucoOrientationProvider(marker_size_m=0.14, ema_alpha=0.3)
    aruco_provider.set_zero_offset(yaw_deg=15.0, tilt_deg=-3.0)
    blank = np.full((480, 640, 3), 255, dtype=np.uint8)
    occ = aruco_provider.update(blank, _pose_with_turn(yaw_rad=np.deg2rad(15.0)), 1.0)
    assert occ is not None and aruco_provider.last_used_fallback is True
    assert abs(occ.yaw_deg) < 1.0
    aruco_provider.reset()
    assert aruco_provider.last_used_fallback is False
    left_frame = _render_projected_aruco(yaw_deg=-30.0)
    after_aruco_reset = aruco_provider.update(left_frame, None, 2.0)
    assert after_aruco_reset is not None
    assert abs(after_aruco_reset.yaw_deg - (-30.0)) < 4.0


def test_aruco_provider_forwards_zero_offset_during_occlusion_and_recovers():
    provider = ArucoOrientationProvider(marker_size_m=0.14, ema_alpha=1.0)
    provider.set_zero_offset(yaw_deg=12.0, tilt_deg=-2.0)

    blank = np.full((480, 640, 3), 255, dtype=np.uint8)
    s_occ = provider.update(
        blank,
        _pose_with_turn(yaw_rad=np.deg2rad(12.0), tilt_rad=-np.deg2rad(2.0)),
        1.0,
    )
    assert s_occ is not None
    assert provider.last_used_fallback is True
    assert s_occ.source == "camera_pose"
    assert abs(s_occ.yaw_deg) < 2.0
    assert abs(s_occ.tilt_deg) < 1.0

    visible_frame = _render_projected_aruco(yaw_deg=12.0)
    s_vis = provider.update(visible_frame, None, 1.1)
    assert s_vis is not None
    assert provider.last_used_fallback is False
    assert s_vis.source == "camera_aruco"
    assert abs(s_vis.yaw_deg) < 3.0


def test_providers_protocol_ema_and_graceful_missing_inputs():
    pose_p = PoseOrientationProvider(ema_alpha=0.25)
    aruco_p = ArucoOrientationProvider(marker_size_m=0.14, ema_alpha=0.3)
    assert isinstance(pose_p, OrientationProvider)
    assert isinstance(aruco_p, OrientationProvider)
    assert pose_p.source_name == "camera_pose"
    assert aruco_p.source_name == "camera_aruco"

    assert pose_p.update(None, None, 1.0) is None
    assert aruco_p.update(None, None, 1.0) is None
    assert aruco_p.last_used_fallback is False

    # Low-visibility shoulders with valid hips still produces reading from hips
    hip_only = PoseFrame(
        timestamp_s=1.0,
        landmarks={
            "left_shoulder": Landmark2D(0.65, 0.3, 0.0, visibility=0.05),
            "right_shoulder": Landmark2D(0.35, 0.3, 0.0, visibility=0.05),
            "left_hip": Landmark2D(0.60, 0.6, 0.05, visibility=0.9),
            "right_hip": Landmark2D(0.40, 0.6, -0.05, visibility=0.9),
        },
        frame_width=640,
        frame_height=480,
    )
    s_hip = pose_p.update(None, hip_only, 1.0)
    assert s_hip is not None and s_hip.yaw_deg < -10.0

    # EMA smoothing: step from 0 to +40 deg with alpha=0.25 yields 0.25*40 = 10 deg
    pose_p.reset()
    pose_p.update(None, _pose_with_turn(yaw_rad=0.0), 1.0)
    s_step = pose_p.update(None, _pose_with_turn(yaw_rad=np.deg2rad(40.0)), 1.1)
    assert s_step is not None and abs(s_step.yaw_deg - 10.0) < 0.5

    # Wrong marker ID falls back cleanly
    wrong_id_frame = _render_projected_aruco(marker_id=7, yaw_deg=-25.0)
    assert aruco_p.update(wrong_id_frame, None, 1.0) is None

    with pytest.raises(ValueError):
        PoseOrientationProvider(ema_alpha=0.0)
    with pytest.raises(ValueError):
        ArucoOrientationProvider(marker_size_m=0.0)


def test_pose_provider_tilt_consistent_across_16_9_and_9_16_aspects():
    """Physical 15-degree shoulder tilt yields ~15 deg on both 16:9 and 9:16 frames."""
    provider = PoseOrientationProvider(ema_alpha=1.0)
    half_span_px = 80.0
    tilt_rad = np.deg2rad(-15.0)
    dx_px = half_span_px * np.cos(tilt_rad)
    dy_px = half_span_px * np.sin(tilt_rad)

    samples = []
    for width, height in [(1280, 720), (720, 1280)]:
        provider.reset()
        cx, cy = width / 2.0, height * 0.3
        lm = {
            "left_shoulder": Landmark2D((cx + dx_px) / width, (cy - dy_px) / height, 0.0, 0.95),
            "right_shoulder": Landmark2D((cx - dx_px) / width, (cy + dy_px) / height, 0.0, 0.95),
            "left_hip": Landmark2D((cx + 0.8 * dx_px) / width, (cy + 200 - 0.8 * dy_px) / height, 0.0, 0.95),
            "right_hip": Landmark2D((cx - 0.8 * dx_px) / width, (cy + 200 + 0.8 * dy_px) / height, 0.0, 0.95),
        }
        s = provider.update(None, PoseFrame(1.0, lm, width, height), 1.0)
        assert s is not None
        samples.append(s.tilt_deg)

    assert abs(samples[0] - (-15.0)) < 0.5
    assert abs(samples[1] - (-15.0)) < 0.5


def test_providers_ignore_non_finite_inputs_and_track_3m_hd_aruco():
    pose_p = PoseOrientationProvider(ema_alpha=1.0)
    nan_pose = PoseFrame(
        timestamp_s=1.0,
        landmarks={
            "left_shoulder": Landmark2D(float("nan"), 0.3, 0.0, 0.95),
            "right_shoulder": Landmark2D(0.35, 0.3, 0.0, 0.95),
            "left_hip": Landmark2D(0.60, 0.6, float("inf"), 0.95),
            "right_hip": Landmark2D(0.40, 0.6, 0.0, 0.95),
        },
        frame_width=640,
        frame_height=480,
    )
    assert pose_p.update(None, nan_pose, 1.0) is None

    aruco_p = ArucoOrientationProvider(marker_size_m=0.14, ema_alpha=1.0)
    for expected_yaw in (-15.0, 15.0):
        aruco_p.reset()
        frame = _render_projected_aruco(
            yaw_deg=expected_yaw, distance_m=3.0, width=1280, height=720
        )
        s = aruco_p.update(frame, None, 1.0)
        assert s is not None
        assert s.source == "camera_aruco"
        assert abs(s.yaw_deg - expected_yaw) < 3.0


def test_aruco_provider_diagnoses_mirrored_wrong_id_and_skips_flip_when_disabled(monkeypatch):
    provider = ArucoOrientationProvider(marker_size_m=0.14, marker_id=0)
    assert provider.last_diagnostic == "not_found"
    assert provider.last_detected_id is None

    normal_id0 = _render_projected_aruco(marker_id=0, yaw_deg=0.0)
    mirrored_id0 = cv2.flip(normal_id0, 1)
    normal_id5 = _render_projected_aruco(marker_id=5, yaw_deg=0.0)
    mirrored_id5 = cv2.flip(normal_id5, 1)

    # 1. Normal ID 0 -> detected
    sample_ok = provider.update(normal_id0, _pose_with_turn(), 1.0, diagnose_mirror=True)
    assert sample_ok is not None and sample_ok.source == "camera_aruco"
    assert provider.last_diagnostic == "detected"
    assert provider.last_detected_id == 0

    # 2. Mirrored ID 0 with diagnose_mirror=True -> never returns camera_aruco pose, reports "mirrored"
    sample_mir = provider.update(mirrored_id0, None, 2.0, diagnose_mirror=True)
    assert sample_mir is None
    assert provider.last_diagnostic == "mirrored"
    assert provider.last_detected_id == 0

    # 3. Normal wrong ID 5 -> reports "wrong_id" with id=5 (no flipped pass needed)
    sample_wrong = provider.update(normal_id5, None, 3.0, diagnose_mirror=True)
    assert sample_wrong is None
    assert provider.last_diagnostic == "wrong_id"
    assert provider.last_detected_id == 5

    # 4. Mirrored wrong ID 5 -> reports "wrong_id" with id=5 (NOT "mirrored")
    sample_mir_wrong = provider.update(mirrored_id5, None, 4.0, diagnose_mirror=True)
    assert sample_mir_wrong is None
    assert provider.last_diagnostic == "wrong_id"
    assert provider.last_detected_id == 5

    # 5. diagnose_mirror=False (default, used during CALIBRATING/RUNNING) skips cv2.flip
    flip_calls = []
    orig_flip = cv2.flip
    monkeypatch.setattr(
        cv2,
        "flip",
        lambda *args, **kwargs: (flip_calls.append(1), orig_flip(*args, **kwargs))[1],
    )
    sample_no_diag = provider.update(mirrored_id0, None, 5.0)
    assert sample_no_diag is None
    assert provider.last_diagnostic == "not_found"
    assert provider.last_detected_id is None
    assert flip_calls == []

    # 6. reset() clears diagnostic state
    provider.update(normal_id5, None, 6.0, diagnose_mirror=False)
    assert provider.last_diagnostic == "wrong_id"
    provider.reset()
    assert provider.last_diagnostic == "not_found"
    assert provider.last_detected_id is None


def test_aruco_ippe_resists_noisy_pose_flip_at_3_5m(monkeypatch):
    from app.sensors.base import estimate_focal_px

    provider = ArucoOrientationProvider(marker_size_m=0.14, ema_alpha=1.0, lens_profile="webcam")
    width, height = 1280, 720
    focal = estimate_focal_px(width, height, "webcam")
    cam_mtx = np.array(
        [[focal, 0.0, width / 2.0], [0.0, focal, height / 2.0], [0.0, 0.0, 1.0]],
        dtype=np.float64,
    )
    half = 0.07
    obj_pts = np.array(
        [[-half, half, 0.0], [half, half, 0.0], [half, -half, 0.0], [-half, -half, 0.0]],
        dtype=np.float64,
    )
    th = np.deg2rad(20.0)
    r_true = np.array(
        [[np.cos(th), 0.0, np.sin(th)], [0.0, 1.0, 0.0], [-np.sin(th), 0.0, np.cos(th)]],
        dtype=np.float64,
    ) @ np.diag([1.0, -1.0, -1.0])
    rvec_true, _ = cv2.Rodrigues(r_true)
    t_true = np.array([[0.0], [0.0], [3.5]], dtype=np.float64)
    projected, _ = cv2.projectPoints(obj_pts, rvec_true, t_true, cam_mtx, None)
    base_corners = projected.reshape(1, 4, 2)

    rng = np.random.default_rng(42)
    current_corners = {"arr": base_corners.copy()}

    class _NoisyDetector:
        def detectMarkers(self, _gray):
            return (current_corners["arr"].astype(np.float32),), np.array([[0]], dtype=np.int32), None

    monkeypatch.setattr(provider, "_detector", _NoisyDetector())
    dummy_gray = np.full((height, width), 200, dtype=np.uint8)

    # Seed with clean +20 deg frame
    seed = provider.update(dummy_gray, None, 0.0)
    assert seed is not None and seed.yaw_deg > 10.0

    flips = 0
    trials = 200
    for i in range(trials):
        jitter = rng.normal(0.0, 0.35, size=(1, 4, 2))
        current_corners["arr"] = base_corners + jitter
        sample = provider.update(dummy_gray, None, 0.1 + i * 0.03)
        assert sample is not None
        if sample.yaw_deg < -2.0:
            flips += 1

    assert (flips / trials) < 0.02

    # NaN / empty IPPE result falls back cleanly to SOLVEPNP_ITERATIVE
    orig_generic = cv2.solvePnPGeneric
    monkeypatch.setattr(
        cv2,
        "solvePnPGeneric",
        lambda *args, **kwargs: (False, [], [], None),
    )
    current_corners["arr"] = base_corners.copy()
    iter_sample = provider.update(dummy_gray, None, 9.0)
    assert iter_sample is not None and iter_sample.yaw_deg > 10.0
    monkeypatch.setattr(cv2, "solvePnPGeneric", orig_generic)


def test_aruco_pose_occlusion_reacquisition_has_no_ema_jump_and_separates_zero_offsets():
    provider = ArucoOrientationProvider(marker_size_m=0.14, ema_alpha=0.3)
    provider.set_dual_zero_offset(
        aruco_yaw_deg=10.0,
        aruco_tilt_deg=0.0,
        pose_yaw_deg=-8.0,
        pose_tilt_deg=0.0,
    )

    neutral_aruco = _render_projected_aruco(yaw_deg=10.0, distance_m=1.5)
    neutral_pose = _pose_with_turn(yaw_rad=np.deg2rad(-8.0))
    s_start = provider.update(neutral_aruco, neutral_pose, 0.0)
    assert s_start is not None
    assert abs(s_start.yaw_deg) < 2.5

    blank = np.full((480, 640, 3), 255, dtype=np.uint8)
    s_occ_neutral = provider.update(blank, neutral_pose, 0.1)
    assert s_occ_neutral is not None and provider.last_used_fallback is True
    assert abs(s_occ_neutral.yaw_deg) < 2.5

    # Rotate +40 deg relative while occluded (pose_raw = +32 deg)
    rotated_pose = _pose_with_turn(yaw_rad=np.deg2rad(32.0))
    last_occ = None
    for i in range(25):
        last_occ = provider.update(blank, rotated_pose, 0.2 + i * 0.05)
    assert last_occ is not None
    assert last_occ.yaw_deg == pytest.approx(40.0, abs=3.0)

    # Re-acquire ArUco at +40 deg relative (aruco_raw = +50 deg) -> zero EMA jump!
    rotated_aruco = _render_projected_aruco(yaw_deg=50.0, distance_m=1.5)
    s_reacq = provider.update(rotated_aruco, rotated_pose, 2.0)
    assert s_reacq is not None and provider.last_used_fallback is False
    assert abs(s_reacq.yaw_deg - last_occ.yaw_deg) < 3.0


def test_aruco_precheck_detects_upside_down_or_90deg_rotated_card_and_prioritizes_mirror_over_wrong_id():
    provider = ArucoOrientationProvider(marker_size_m=0.14, marker_id=0)

    upside_down = _render_projected_aruco(marker_id=0, yaw_deg=0.0, tilt_deg=180.0)
    assert provider.update(upside_down, None, 1.0, diagnose_mirror=True) is None
    assert provider.last_diagnostic == "rotated"

    sideways = _render_projected_aruco(marker_id=0, yaw_deg=0.0, tilt_deg=90.0)
    assert provider.update(sideways, _pose_with_turn(), 2.0, diagnose_mirror=True) is None
    assert provider.last_diagnostic == "rotated"

    # Composite image with BOTH unmirrored wrong ID 5 and mirrored target ID 0 -> must prioritize "mirrored"
    wrong_id5 = _render_projected_aruco(marker_id=5, yaw_deg=0.0, width=320, height=480)
    mir_id0 = cv2.flip(_render_projected_aruco(marker_id=0, yaw_deg=0.0, width=320, height=480), 1)
    composite = np.hstack([wrong_id5, mir_id0])
    assert provider.update(composite, None, 3.0, diagnose_mirror=True) is None
    assert provider.last_diagnostic == "mirrored"
    assert provider.last_detected_id == 0


def test_pose_provider_uses_world_landmarks_for_yaw_when_present():
    provider = PoseOrientationProvider(ema_alpha=1.0)
    yaw_rad = np.deg2rad(30.0)
    dx = 0.20 * np.cos(yaw_rad)
    dz = 0.20 * np.sin(yaw_rad)
    world_lm = {
        "left_shoulder": Landmark2D(x=dx, y=-0.4, z=-dz, visibility=0.95),
        "right_shoulder": Landmark2D(x=-dx, y=-0.4, z=dz, visibility=0.95),
        "left_hip": Landmark2D(x=0.8 * dx, y=0.0, z=-0.8 * dz, visibility=0.95),
        "right_hip": Landmark2D(x=-0.8 * dx, y=0.0, z=0.8 * dz, visibility=0.95),
    }
    # 2D landmarks deliberately have z=0.0 (zero yaw) so only world_landmarks gives +30 deg
    pose_2d_flat = _pose_with_turn(yaw_rad=0.0, tilt_rad=0.0, frame_width=720, frame_height=1280)
    pose = PoseFrame(
        timestamp_s=1.0,
        landmarks=pose_2d_flat.landmarks,
        frame_width=pose_2d_flat.frame_width,
        frame_height=pose_2d_flat.frame_height,
        world_landmarks=world_lm,
    )
    sample = provider.update(None, pose, 1.0)
    assert sample is not None
    assert sample.yaw_deg == pytest.approx(30.0, abs=1.0)


