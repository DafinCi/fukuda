"""Tests for camera transforms/probing, offline Pose wrapper, and pre-test checker."""

from pathlib import Path
from types import SimpleNamespace

import cv2
import numpy as np
import pytest

from app.core.camera import CameraDevice, CameraStream, list_cameras, transform_frame
from app.core.pose_detector import OfflinePoseDetector, draw_pose_overlay
from app.core.precheck import PreTestChecker
from app.models.domain import Landmark2D, PoseFrame


def _full_body_pose(
    ankle_vis: float = 0.9,
    hip_x: float = 0.5,
    head_y: float = 0.12,
    ankle_y: float = 0.88,
) -> PoseFrame:
    lm = {
        "nose": Landmark2D(hip_x, head_y, 0.0, 0.95),
        "left_ear": Landmark2D(hip_x + 0.03, head_y, 0.0, 0.9),
        "right_ear": Landmark2D(hip_x - 0.03, head_y, 0.0, 0.9),
        "left_shoulder": Landmark2D(hip_x + 0.10, 0.28, 0.0, 0.95),
        "right_shoulder": Landmark2D(hip_x - 0.10, 0.28, 0.0, 0.95),
        "left_hip": Landmark2D(hip_x + 0.08, 0.52, 0.0, 0.95),
        "right_hip": Landmark2D(hip_x - 0.08, 0.52, 0.0, 0.95),
        "left_knee": Landmark2D(hip_x + 0.08, 0.70, 0.0, 0.95),
        "right_knee": Landmark2D(hip_x - 0.08, 0.70, 0.0, 0.95),
        "left_ankle": Landmark2D(hip_x + 0.08, ankle_y, 0.0, ankle_vis),
        "right_ankle": Landmark2D(hip_x - 0.08, ankle_y, 0.0, ankle_vis),
    }
    return PoseFrame(timestamp_s=0.0, landmarks=lm, frame_width=640, frame_height=480)


def test_transform_frame_rotation_and_mirror():
    img = np.zeros((100, 200, 3), dtype=np.uint8)
    img[0, 0] = (10, 20, 30)

    rot90 = transform_frame(img, rotation_deg=90, mirror=False)
    assert rot90.shape == (200, 100, 3)
    assert tuple(rot90[0, 99]) == (10, 20, 30)

    rot180 = transform_frame(img, rotation_deg=180, mirror=False)
    assert rot180.shape == (100, 200, 3)
    assert tuple(rot180[99, 199]) == (10, 20, 30)

    rot270 = transform_frame(img, rotation_deg=270, mirror=False)
    assert rot270.shape == (200, 100, 3)
    assert tuple(rot270[199, 0]) == (10, 20, 30)

    flipped = transform_frame(img, rotation_deg=0, mirror=True)
    assert tuple(flipped[0, 199]) == (10, 20, 30)

    with pytest.raises(ValueError, match="rotation_deg"):
        transform_frame(img, rotation_deg=45, mirror=False)


def test_offline_pose_detector_raises_clear_error_when_model_missing(tmp_path: Path):
    with pytest.raises(FileNotFoundError, match="pose_landmarker"):
        OfflinePoseDetector(tmp_path / "pose_landmarker_full.task")


def test_precheck_passes_for_centered_full_body_and_fails_on_clipped_ankles_or_dark_frame():
    bright = np.full((480, 640, 3), 140, dtype=np.uint8)
    dark = np.full((480, 640, 3), 15, dtype=np.uint8)
    checker = PreTestChecker(require_aruco=True)

    ok = checker.evaluate(bright, _full_body_pose(), aruco_detected=True)
    assert ok.ready is True and ok.full_body_visible is True and ok.lighting_ok is True

    clipped = checker.evaluate(bright, _full_body_pose(ankle_vis=0.1), aruco_detected=True)
    assert clipped.ready is False and clipped.full_body_visible is False

    dim = checker.evaluate(dark, _full_body_pose(), aruco_detected=True)
    assert dim.ready is False and dim.lighting_ok is False

    no_marker = checker.evaluate(bright, _full_body_pose(), aruco_detected=False)
    assert no_marker.ready is False and no_marker.aruco_visible is False


def test_camera_stream_dshow_fallback_and_list_cameras_releases_handles(monkeypatch):
    calls: list[tuple[int, int | None]] = []
    created_caps: list[object] = []

    class FakeCapture:
        def __init__(self, index: int, api: int | None = None) -> None:
            calls.append((index, api))
            created_caps.append(self)
            self.index = index
            self.api = api
            self.released = False
            # Index 0 fails on CAP_DSHOW, succeeds on default backend; index 2 opens on CAP_DSHOW.
            if index == 0 and api == cv2.CAP_DSHOW:
                self._opened = False
            elif index in (0, 2):
                self._opened = True
            else:
                self._opened = False

        def isOpened(self) -> bool:
            return self._opened and not self.released

        def read(self):
            if not self.isOpened():
                return False, None
            return True, np.zeros((480, 640, 3), dtype=np.uint8)

        def getBackendName(self) -> str:
            return "DSHOW" if self.api == cv2.CAP_DSHOW else "MSMF"

        def release(self) -> None:
            self.released = True

    def fake_video_capture(index: int, api: int | None = None):
        return FakeCapture(index, api)

    monkeypatch.setattr("app.core.camera.cv2.VideoCapture", fake_video_capture)
    monkeypatch.setattr("app.core.camera.sys.platform", "win32")
    monkeypatch.setattr("app.core.camera._query_qt_video_inputs", lambda: [])

    stream = CameraStream(index=0)
    assert stream.open() is True
    assert (0, cv2.CAP_DSHOW) in calls
    assert (0, None) in calls
    ok, frame = stream.read()
    assert ok is True and frame is not None and frame.shape == (480, 640, 3)
    stream.release()
    assert stream.read() == (False, None)

    created_caps.clear()
    devices = list_cameras(max_index=4)
    assert devices == [
        CameraDevice(index=0, name="Camera 0 (MSMF)", backend="MSMF"),
        CameraDevice(index=2, name="Camera 2 (DSHOW)", backend="DSHOW"),
    ]
    assert all(cap.released for cap in created_caps)


def test_offline_pose_detector_maps_landmarks_and_enforces_monotonic_timestamps(
    tmp_path: Path, monkeypatch
):
    model_file = tmp_path / "pose_landmarker_full.task"
    model_file.write_bytes(b"dummy-task-bytes")

    captured_options = []
    captured_calls = []

    fake_landmarks = [
        SimpleNamespace(
            x=0.01 * i,
            y=0.02 * i,
            z=-0.01 * i,
            visibility=0.9 if i != 27 else None,
        )
        for i in range(33)
    ]

    class FakeLandmarker:
        def __init__(self) -> None:
            self.closed = False
            self.return_empty = False

        def detect_for_video(self, image, timestamp_ms: int):
            captured_calls.append((image.numpy_view().copy(), timestamp_ms))
            if self.return_empty:
                return SimpleNamespace(pose_landmarks=[])
            return SimpleNamespace(pose_landmarks=[fake_landmarks])

        def close(self) -> None:
            self.closed = True

    fake_instance = FakeLandmarker()

    def fake_create_from_options(options):
        captured_options.append(options)
        return fake_instance

    monkeypatch.setattr(
        "app.core.pose_detector.PoseLandmarker.create_from_options",
        fake_create_from_options,
    )

    detector = OfflinePoseDetector(model_file)
    assert len(captured_options) == 1
    assert captured_options[0].base_options.model_asset_path == str(model_file)

    bgr = np.zeros((120, 160, 3), dtype=np.uint8)
    bgr[10, 20] = (10, 50, 200)  # BGR -> RGB should swap to (200, 50, 10)

    pose1 = detector.detect(bgr, timestamp_ms=100)
    pose2 = detector.detect(bgr, timestamp_ms=100)
    pose3 = detector.detect(bgr, timestamp_ms=50)

    assert [ts for _, ts in captured_calls] == [100, 101, 102]
    assert tuple(captured_calls[0][0][10, 20]) == (200, 50, 10)
    assert pose1 is not None
    assert pose1.timestamp_s == pytest.approx(0.100)
    assert pose2 is not None and pose2.timestamp_s == pytest.approx(0.101)
    assert pose3 is not None and pose3.timestamp_s == pytest.approx(0.102)
    assert pose1.frame_width == 160 and pose1.frame_height == 120

    expected_keys = {
        "nose",
        "left_ear",
        "right_ear",
        "left_shoulder",
        "right_shoulder",
        "left_hip",
        "right_hip",
        "left_knee",
        "right_knee",
        "left_ankle",
        "right_ankle",
    }
    assert set(pose1.landmarks.keys()) == expected_keys
    assert pose1.landmarks["nose"].x == pytest.approx(0.0)
    assert pose1.landmarks["left_shoulder"].y == pytest.approx(0.22)
    assert pose1.landmarks["left_ankle"].visibility == 0.0
    assert pose1.world_landmarks is None

    # When pose_world_landmarks is populated, OfflinePoseDetector extracts all 11 world landmarks
    fake_world_landmarks = [
        SimpleNamespace(
            x=0.1 * i,
            y=-0.05 * i,
            z=0.02 * i,
            visibility=0.85,
        )
        for i in range(33)
    ]

    class FakeLandmarkerWithWorld(FakeLandmarker):
        def detect_for_video(self, image, timestamp_ms: int):
            captured_calls.append((image.numpy_view().copy(), timestamp_ms))
            return SimpleNamespace(
                pose_landmarks=[fake_landmarks],
                pose_world_landmarks=[fake_world_landmarks],
            )

    monkeypatch.setattr(
        "app.core.pose_detector.PoseLandmarker.create_from_options",
        lambda _opts: FakeLandmarkerWithWorld(),
    )
    detector_world = OfflinePoseDetector(model_file)
    pose_world = detector_world.detect(bgr, timestamp_ms=10)
    assert pose_world is not None
    assert pose_world.world_landmarks is not None
    assert set(pose_world.world_landmarks.keys()) == expected_keys
    assert pose_world.world_landmarks["left_shoulder"].x == pytest.approx(1.1)
    assert pose_world.world_landmarks["left_shoulder"].z == pytest.approx(0.22)

    fake_instance.return_empty = True
    assert detector.detect(bgr, timestamp_ms=200) is None

    detector.close()
    detector.close()
    assert fake_instance.closed is True
    assert detector.detect(bgr, timestamp_ms=300) is None


def test_draw_pose_overlay_does_not_mutate_input_and_draws_skeleton():
    frame = np.zeros((240, 320, 3), dtype=np.uint8)
    baseline = frame.copy()

    no_pose_out = draw_pose_overlay(frame, None)
    assert np.array_equal(no_pose_out, baseline)
    assert no_pose_out is not frame

    pose = _full_body_pose()
    annotated = draw_pose_overlay(frame, pose)
    assert np.array_equal(frame, baseline)
    assert annotated.shape == frame.shape
    assert int(annotated.sum()) > 0


def test_precheck_centering_scale_bounds_and_optional_aruco():
    bright = np.full((480, 640, 3), 130, dtype=np.uint8)
    checker = PreTestChecker(require_aruco=False)

    ready = checker.evaluate(bright, _full_body_pose(), aruco_detected=None)
    assert ready.ready is True
    assert ready.aruco_visible is None
    assert len(ready.messages) >= 1

    off_center = checker.evaluate(bright, _full_body_pose(hip_x=0.15))
    assert off_center.ready is False
    assert off_center.centered is False
    assert any("tengah" in msg.lower() for msg in off_center.messages)

    too_far = checker.evaluate(bright, _full_body_pose(head_y=0.35, ankle_y=0.65))
    assert too_far.ready is False
    assert too_far.scale_ok is False
    assert any("jauh" in msg.lower() or "dekat" in msg.lower() for msg in too_far.messages)

    too_close = checker.evaluate(bright, _full_body_pose(head_y=0.03, ankle_y=0.97))
    assert too_close.ready is False
    assert too_close.scale_ok is False
    assert any("mundur" in msg.lower() or "dekat" in msg.lower() for msg in too_close.messages)

    missing_pose = checker.evaluate(bright, None)
    assert missing_pose.ready is False
    assert missing_pose.full_body_visible is False
    assert missing_pose.centered is False
    assert missing_pose.scale_ok is False
    assert len(missing_pose.messages) >= 1


def test_precheck_reports_mirrored_and_wrong_id_aruco_messages():
    frame = np.full((240, 320, 3), 180, dtype=np.uint8)
    pose = _full_body_pose()
    checker = PreTestChecker(require_aruco=True)

    # Mirrored with mirror_enabled=False -> advises enabling mirror / rear camera
    st_mir_off = checker.evaluate(
        frame,
        pose,
        aruco_detected=False,
        aruco_issue="mirrored",
        aruco_detected_id=0,
        mirror_enabled=False,
    )
    assert st_mir_off.ready is False
    assert st_mir_off.aruco_visible is False
    assert st_mir_off.aruco_issue == "mirrored"
    assert st_mir_off.aruco_detected_id == 0
    assert any(
        "terbalik cermin" in m.lower() and "aktifkan cermin horizontal" in m.lower()
        for m in st_mir_off.messages
    )

    # Mirrored with mirror_enabled=True -> advises disabling mirror
    st_mir_on = checker.evaluate(
        frame,
        pose,
        aruco_detected=False,
        aruco_issue="mirrored",
        aruco_detected_id=0,
        mirror_enabled=True,
    )
    assert st_mir_on.ready is False
    assert st_mir_on.aruco_issue == "mirrored"
    assert any("matikan cermin horizontal" in m.lower() for m in st_mir_on.messages)

    # Wrong ID -> reports detected ID vs expected ID 0
    st_wrong = checker.evaluate(
        frame,
        pose,
        aruco_detected=False,
        aruco_issue="wrong_id",
        aruco_detected_id=5,
        expected_aruco_id=0,
    )
    assert st_wrong.ready is False
    assert st_wrong.aruco_visible is False
    assert st_wrong.aruco_issue == "wrong_id"
    assert st_wrong.aruco_detected_id == 5
    assert any(
        "ID 5" in m and "ID 0" in m and "aruco_marker_14cm.pdf" in m
        for m in st_wrong.messages
    )

    # Pose mode (require_aruco=False) ignores aruco_issue and stays ready
    pose_checker = PreTestChecker(require_aruco=False)
    st_pose = pose_checker.evaluate(
        frame, pose, aruco_detected=None, aruco_issue="mirrored", aruco_detected_id=0
    )
    assert st_pose.ready is True
    assert st_pose.aruco_issue is None
    assert st_pose.aruco_detected_id is None


def test_camera_stream_requests_720p_mjpg_on_open_but_not_during_list_cameras(monkeypatch):
    set_calls: list[tuple[int, int, float]] = []

    class FakeCapture:
        def __init__(self, index: int, api: int | None = None) -> None:
            self.index = index
            self.api = api
            self.released = False

        def isOpened(self) -> bool:
            return self.index == 0 and not self.released

        def set(self, prop_id: int, value: float) -> bool:
            set_calls.append((self.index, int(prop_id), float(value)))
            return True

        def getBackendName(self) -> str:
            return "DSHOW"

        def release(self) -> None:
            self.released = True

    monkeypatch.setattr(
        "app.core.camera.cv2.VideoCapture",
        lambda index, api=None: FakeCapture(index, api),
    )
    monkeypatch.setattr("app.core.camera.sys.platform", "win32")
    monkeypatch.setattr("app.core.camera._query_qt_video_inputs", lambda: [])

    devices = list_cameras(max_index=2)
    assert len(devices) == 1
    assert set_calls == []

    stream = CameraStream(index=0)
    assert stream.open() is True
    props = {prop_id: value for _, prop_id, value in set_calls}
    assert props[cv2.CAP_PROP_FOURCC] == float(cv2.VideoWriter_fourcc(*"MJPG"))
    assert props[cv2.CAP_PROP_FRAME_WIDTH] == 1280.0
    assert props[cv2.CAP_PROP_FRAME_HEIGHT] == 720.0
    stream.release()


def test_precheck_fails_when_head_cut_off_and_passes_portrait_9_16_at_0_34_span():
    bright_land = np.full((720, 1280, 3), 130, dtype=np.uint8)
    bright_port = np.full((1280, 720, 3), 130, dtype=np.uint8)
    checker = PreTestChecker(require_aruco=False)

    # Shoulders..ankles visible in [0.15, 0.90], but head landmarks cropped off (y = -0.01)
    cut_head = _full_body_pose(head_y=-0.01, ankle_y=0.88)
    res_cut = checker.evaluate(bright_land, cut_head)
    assert res_cut.full_body_visible is False
    assert res_cut.ready is False
    assert any("kepala" in m.lower() for m in res_cut.messages)

    # Low-vis head landmarks also fail
    low_vis_head = _full_body_pose(head_y=0.12, ankle_y=0.88)
    for k in ("nose", "left_ear", "right_ear"):
        low_vis_head.landmarks[k] = Landmark2D(0.5, 0.12, 0.0, 0.1)
    res_low_vis = checker.evaluate(bright_land, low_vis_head)
    assert res_low_vis.full_body_visible is False
    assert res_low_vis.ready is False

    # body_span = 0.34 -> OK on portrait 9:16 (720x1280), too far on landscape 16:9 (1280x720)
    span_34_port = PoseFrame(
        timestamp_s=0.0,
        landmarks=_full_body_pose(head_y=0.30, ankle_y=0.64).landmarks,
        frame_width=720,
        frame_height=1280,
    )
    span_34_land = PoseFrame(
        timestamp_s=0.0,
        landmarks=_full_body_pose(head_y=0.30, ankle_y=0.64).landmarks,
        frame_width=1280,
        frame_height=720,
    )
    assert checker.evaluate(bright_port, span_34_port).scale_ok is True
    assert checker.evaluate(bright_land, span_34_land).scale_ok is False


def test_precheck_detects_backlit_silhouette_and_rotated_aruco_guidance():
    # Bright background (230) with dark torso silhouette (25) inside shoulder-hip box
    backlit = np.full((480, 640, 3), 230, dtype=np.uint8)
    backlit[int(0.28 * 480) : int(0.52 * 480), int(0.40 * 640) : int(0.60 * 640)] = 25

    pose = _full_body_pose()
    checker_pose = PreTestChecker(require_aruco=False)
    st_backlit = checker_pose.evaluate(backlit, pose)
    assert st_backlit.lighting_ok is False
    assert st_backlit.ready is False
    assert any("siluet" in m.lower() or "cahaya latar" in m.lower() for m in st_backlit.messages)

    bright = np.full((480, 640, 3), 150, dtype=np.uint8)
    checker_aruco = PreTestChecker(require_aruco=True)
    st_rot = checker_aruco.evaluate(
        bright,
        pose,
        aruco_detected=False,
        aruco_issue="rotated",
        aruco_detected_id=0,
    )
    assert st_rot.ready is False
    assert st_rot.aruco_issue == "rotated"
    assert any("ATAS" in m and "miring" in m.lower() for m in st_rot.messages)


def test_camera_stream_falls_back_from_corrupt_green_mjpg_to_native_dshow_and_msmf(
    monkeypatch,
):
    from app.core.camera import _is_corrupt_green_frame

    yuv_zero_green = np.zeros((480, 640, 3), dtype=np.uint8)
    yuv_zero_green[:, :] = (0, 135, 0)  # BGR of Y=0, U=0, V=0
    assert _is_corrupt_green_frame(yuv_zero_green) is True

    # Real frame with person wearing green shirt against normal room -> NOT corrupt green
    real_frame = np.full((480, 640, 3), (180, 175, 170), dtype=np.uint8)
    real_frame[120:320, 220:420] = (20, 190, 30)
    assert _is_corrupt_green_frame(real_frame) is False

    # Case 1: DSHOW + MJPG yields solid green; native DSHOW (no MJPG/720p) yields real frame
    opened_caps: list[object] = []

    class _DroidCamMjpgBrokenCapture:
        def __init__(self, index: int, api: int | None = None) -> None:
            self.index = index
            self.api = api
            self.released = False
            self.mjpg_or_hd_set = False
            opened_caps.append(self)

        def isOpened(self) -> bool:
            return not self.released

        def set(self, prop_id: int, value: float) -> bool:
            if prop_id in (
                cv2.CAP_PROP_FOURCC,
                cv2.CAP_PROP_FRAME_WIDTH,
                cv2.CAP_PROP_FRAME_HEIGHT,
            ):
                self.mjpg_or_hd_set = True
            return True

        def read(self):
            if self.released:
                return False, None
            if self.api == cv2.CAP_DSHOW and self.mjpg_or_hd_set:
                return True, yuv_zero_green.copy()
            return True, real_frame.copy()

        def release(self) -> None:
            self.released = True

    monkeypatch.setattr(
        "app.core.camera.cv2.VideoCapture",
        lambda index, api=None: _DroidCamMjpgBrokenCapture(index, api),
    )
    monkeypatch.setattr("app.core.camera.sys.platform", "win32")

    stream1 = CameraStream(index=1)
    assert stream1.open() is True
    assert len(opened_caps) == 2  # Tier 1 (DSHOW+MJPG) released -> Tier 2 (DSHOW native) kept
    assert opened_caps[0].released is True
    assert opened_caps[1].released is False
    assert opened_caps[1].api == cv2.CAP_DSHOW
    assert opened_caps[1].mjpg_or_hd_set is False
    ok, frame = stream1.read()
    assert ok is True and frame is not None
    assert _is_corrupt_green_frame(frame) is False
    stream1.release()
    assert opened_caps[1].released is True

    # Case 2: All DSHOW handles yield solid green; default (MSMF) yields real frame
    opened_caps.clear()

    class _DroidCamDshowGreenCapture(_DroidCamMjpgBrokenCapture):
        def read(self):
            if self.released:
                return False, None
            if self.api == cv2.CAP_DSHOW:
                return True, yuv_zero_green.copy()
            return True, real_frame.copy()

    monkeypatch.setattr(
        "app.core.camera.cv2.VideoCapture",
        lambda index, api=None: _DroidCamDshowGreenCapture(index, api),
    )

    stream2 = CameraStream(index=1)
    assert stream2.open() is True
    assert len(opened_caps) == 3  # Tier 1 + Tier 2 released -> Tier 3 (default/MSMF) kept
    assert opened_caps[0].released is True
    assert opened_caps[1].released is True
    assert opened_caps[2].released is False
    assert opened_caps[2].api is None
    ok2, frame2 = stream2.read()
    assert ok2 is True and frame2 is not None
    assert _is_corrupt_green_frame(frame2) is False
    stream2.release()
    assert opened_caps[2].released is True

    # Case 3: All backends temporarily yield green (e.g. phone paused) -> stays open on native backend
    opened_caps.clear()

    class _AllGreenCapture(_DroidCamMjpgBrokenCapture):
        def read(self):
            if self.released:
                return False, None
            return True, yuv_zero_green.copy()

    monkeypatch.setattr(
        "app.core.camera.cv2.VideoCapture",
        lambda index, api=None: _AllGreenCapture(index, api),
    )

    stream3 = CameraStream(index=1)
    assert stream3.open() is True
    assert opened_caps[0].released is True
    assert opened_caps[1].released is True
    assert opened_caps[2].released is False
    stream3.release()
    assert opened_caps[2].released is True


def test_list_cameras_uses_qt_media_devices_with_numbered_names_without_opening_opencv(monkeypatch):
    class _FakeQtCameraDevice:
        def __init__(self, description: str) -> None:
            self._description = description

        def description(self) -> str:
            return self._description

    def _forbid_opencv_open(*_args, **_kwargs):
        raise AssertionError("cv2.VideoCapture must not be called when Qt devices are available")

    monkeypatch.setattr("app.core.camera.sys.platform", "win32")
    monkeypatch.setattr("app.core.camera.cv2.VideoCapture", _forbid_opencv_open)
    monkeypatch.setattr(
        "app.core.camera._query_qt_video_inputs",
        lambda: [
            _FakeQtCameraDevice("DroidCam Video"),
            _FakeQtCameraDevice("V2157 (Windows Virtual Camera)"),
            _FakeQtCameraDevice("   "),
        ],
    )

    devices = list_cameras(max_index=6)
    assert devices == [
        CameraDevice(index=0, name="0 · DroidCam Video", backend="MSMF"),
        CameraDevice(index=1, name="1 · V2157 (Windows Virtual Camera)", backend="MSMF"),
        CameraDevice(index=2, name="2 · Kamera 2", backend="MSMF"),
    ]
    assert list_cameras(max_index=2) == devices[:2]


def test_list_cameras_falls_back_to_opencv_when_qt_devices_unavailable(monkeypatch):
    created_caps: list[object] = []

    class _FallbackCap:
        def __init__(self, index: int, api: int | None = None) -> None:
            self.index = index
            self.api = api
            self.released = False
            created_caps.append(self)

        def isOpened(self) -> bool:
            return self.index == 0 and self.api == cv2.CAP_DSHOW and not self.released

        def getBackendName(self) -> str:
            return "DSHOW"

        def release(self) -> None:
            self.released = True

    monkeypatch.setattr("app.core.camera.sys.platform", "win32")
    monkeypatch.setattr("app.core.camera._query_qt_video_inputs", lambda: [])
    monkeypatch.setattr(
        "app.core.camera.cv2.VideoCapture",
        lambda index, api=None: _FallbackCap(index, api),
    )

    devices = list_cameras(max_index=2)
    assert devices == [CameraDevice(index=0, name="Camera 0 (DSHOW)", backend="DSHOW")]
    assert all(cap.released for cap in created_caps)


def test_camera_stream_prefers_msmf_when_requested_and_falls_back_safely(monkeypatch):
    from app.core.camera import _is_corrupt_green_frame

    yuv_zero_green = np.zeros((240, 320, 3), dtype=np.uint8)
    yuv_zero_green[:, :, 1] = 135
    real_frame = np.full((240, 320, 3), (95, 110, 125), dtype=np.uint8)

    opened_caps: list[object] = []

    class _MsmfHealthyCap:
        def __init__(self, index: int, api: int | None = None) -> None:
            self.index = index
            self.api = api
            self.released = False
            self.hd_requested = False
            opened_caps.append(self)

        def isOpened(self) -> bool:
            return not self.released

        def set(self, prop_id: int, value: float) -> bool:
            if prop_id in (
                cv2.CAP_PROP_FOURCC,
                cv2.CAP_PROP_FRAME_WIDTH,
                cv2.CAP_PROP_FRAME_HEIGHT,
            ):
                self.hd_requested = True
            return True

        def read(self):
            if self.released:
                return False, None
            return True, real_frame.copy()

        def release(self) -> None:
            self.released = True

    monkeypatch.setattr("app.core.camera.sys.platform", "win32")
    monkeypatch.setattr(
        "app.core.camera.cv2.VideoCapture",
        lambda index, api=None: _MsmfHealthyCap(index, api),
    )

    # Case 1: MSMF healthy on Tier 1 -> opens MSMF directly, never touches DSHOW
    stream1 = CameraStream(index=1, preferred_backend="MSMF")
    assert stream1.open() is True
    assert len(opened_caps) == 1
    assert opened_caps[0].api == cv2.CAP_MSMF
    assert opened_caps[0].hd_requested is True
    stream1.release()

    # Case 2: MSMF + MJPG yields solid green; MSMF native yields healthy frame
    opened_caps.clear()

    class _MsmfMjpgGreenCap(_MsmfHealthyCap):
        def read(self):
            if self.released:
                return False, None
            if self.api == cv2.CAP_MSMF and self.hd_requested:
                return True, yuv_zero_green.copy()
            return True, real_frame.copy()

    monkeypatch.setattr(
        "app.core.camera.cv2.VideoCapture",
        lambda index, api=None: _MsmfMjpgGreenCap(index, api),
    )

    stream2 = CameraStream(index=1, preferred_backend="MSMF")
    assert stream2.open() is True
    assert len(opened_caps) == 2
    assert opened_caps[0].api == cv2.CAP_MSMF and opened_caps[0].released is True
    assert opened_caps[1].api == cv2.CAP_MSMF and opened_caps[1].released is False
    assert opened_caps[1].hd_requested is False
    ok2, frame2 = stream2.read()
    assert ok2 is True and frame2 is not None and _is_corrupt_green_frame(frame2) is False
    stream2.release()

    # Case 3: MSMF fails completely -> falls back cleanly to CAP_DSHOW native
    opened_caps.clear()

    class _MsmfUnavailableCap(_MsmfHealthyCap):
        def isOpened(self) -> bool:
            return self.api == cv2.CAP_DSHOW and not self.released

    monkeypatch.setattr(
        "app.core.camera.cv2.VideoCapture",
        lambda index, api=None: _MsmfUnavailableCap(index, api),
    )

    stream3 = CameraStream(index=1, preferred_backend="MSMF")
    assert stream3.open() is True
    assert opened_caps[-1].api == cv2.CAP_DSHOW
    assert opened_caps[-1].hd_requested is False
    assert opened_caps[-1].released is False
    stream3.release()


