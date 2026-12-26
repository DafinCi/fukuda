"""Tests for bundled offline assets, AudioCuePlayer, and VisionWorker QThread."""

from dataclasses import replace
from pathlib import Path
import time
import wave

import cv2
import numpy as np
import pytest
from PySide6.QtCore import QSize, Qt
from PySide6.QtGui import QImage, QPainter
from PySide6.QtPdf import QPdfDocument

from app.audio.cue_player import DEFAULT_CUE_NAMES, AudioCuePlayer
from app.config import load_config
from app.core.pose_detector import OfflinePoseDetector
from app.models.domain import Landmark2D, PoseFrame
from app.workers.vision_worker import VisionWorker


def _standing_pose(
    t: float,
    *,
    left_lift: float = 0.0,
    right_lift: float = 0.0,
    yaw_rad: float = 0.0,
    tilt_rad: float = 0.0,
    frame_width: int = 320,
    frame_height: int = 240,
) -> PoseFrame:
    half_w = 0.12
    dx = half_w * float(np.cos(yaw_rad))
    dz = half_w * float(np.sin(yaw_rad))
    dy = half_w * float(np.sin(tilt_rad))
    lm = {
        "nose": Landmark2D(0.5, 0.12, 0.0, 0.95),
        "left_ear": Landmark2D(0.53, 0.12, 0.0, 0.95),
        "right_ear": Landmark2D(0.47, 0.12, 0.0, 0.95),
        "left_shoulder": Landmark2D(0.5 + dx, 0.25 - dy, -dz, 0.95),
        "right_shoulder": Landmark2D(0.5 - dx, 0.25 + dy, +dz, 0.95),
        "left_hip": Landmark2D(0.5 + 0.8 * dx, 0.50 - 0.8 * dy, -0.8 * dz, 0.95),
        "right_hip": Landmark2D(0.5 - 0.8 * dx, 0.50 + 0.8 * dy, +0.8 * dz, 0.95),
        "left_knee": Landmark2D(0.56, 0.68 - left_lift * 0.8, 0.0, 0.95),
        "right_knee": Landmark2D(0.44, 0.68 - right_lift * 0.8, 0.0, 0.95),
        "left_ankle": Landmark2D(0.56, 0.85 - left_lift, 0.0, 0.95),
        "right_ankle": Landmark2D(0.44, 0.85 - right_lift, 0.0, 0.95),
    }
    return PoseFrame(
        timestamp_s=t,
        landmarks=lm,
        frame_width=frame_width,
        frame_height=frame_height,
    )


class _FlakyCamera:
    def __init__(self, frames_before_fail: int = 3):
        self.count = 0
        self.frames_before_fail = frames_before_fail
        self.released = False

    def open(self) -> bool:
        return True

    def read(self):
        self.count += 1
        if self.count <= self.frames_before_fail:
            return True, np.full((240, 320, 3), 120, dtype=np.uint8)
        return False, None

    def release(self) -> None:
        self.released = True


class _UnopenableCamera:
    def __init__(self):
        self.released = False

    def open(self) -> bool:
        return False

    def read(self):
        return False, None

    def release(self) -> None:
        self.released = True


class _NoopPoseDetector:
    def __init__(self):
        self.closed = False

    def detect(self, frame_bgr, timestamp_ms):
        return None

    def close(self):
        self.closed = True


class _ScriptedCamera:
    def __init__(self, frames: list[np.ndarray] | None = None, loop_last: bool = True, delay_s: float = 0.005):
        self._frames = frames if frames is not None else [np.full((240, 320, 3), 140, dtype=np.uint8)]
        self._loop_last = loop_last
        self._delay_s = delay_s
        self.index = 0
        self.opened = False
        self.released = False

    def open(self) -> bool:
        self.opened = True
        return True

    def read(self):
        if self._delay_s > 0.0:
            time.sleep(self._delay_s)
        if self.index < len(self._frames):
            frame = self._frames[self.index]
            self.index += 1
            return True, frame
        if self._loop_last:
            return True, self._frames[-1]
        return False, None

    def release(self) -> None:
        self.released = True


class _RecordingPoseDetector:
    def __init__(self, pose_fn=None):
        self.seen_shapes: list[tuple[int, int, int]] = []
        self.seen_top_left_pixels: list[tuple[int, int, int]] = []
        self.closed = False
        self._pose_fn = pose_fn

    def detect(self, frame_bgr, timestamp_ms):
        self.seen_shapes.append(frame_bgr.shape)
        self.seen_top_left_pixels.append(tuple(int(v) for v in frame_bgr[0, 0]))
        if self._pose_fn is None:
            return None
        return self._pose_fn(frame_bgr, timestamp_ms)

    def close(self):
        self.closed = True


def test_bundled_offline_assets_exist_and_are_valid_wavs(qtbot):
    cfg = load_config()
    assert cfg.model_path.exists() and cfg.model_path.stat().st_size > 1_000_000

    pdf_path = cfg.assets_dir / "aruco_marker_14cm.pdf"
    assert pdf_path.exists() and pdf_path.stat().st_size > 1000

    doc = QPdfDocument()
    doc.load(str(pdf_path))
    assert doc.pageCount() == 1
    page_pt = doc.pagePointSize(0)
    assert abs(page_pt.width() - 595.28) < 1.0
    assert abs(page_pt.height() - 841.89) < 1.0

    rendered = doc.render(0, QSize(1240, 1754))
    canvas = QImage(rendered.size(), QImage.Format.Format_RGB888)
    canvas.fill(Qt.GlobalColor.white)
    painter = QPainter(canvas)
    painter.drawImage(0, 0, rendered)
    painter.end()
    arr = np.frombuffer(canvas.constBits(), dtype=np.uint8).reshape(
        canvas.height(), canvas.width(), 3
    )
    gray = cv2.cvtColor(arr, cv2.COLOR_RGB2GRAY)
    detector = cv2.aruco.ArucoDetector(
        cv2.aruco.getPredefinedDictionary(cv2.aruco.DICT_4X4_50)
    )
    corners, ids, _ = detector.detectMarkers(gray)
    assert ids is not None and 0 in ids.reshape(-1)
    c = corners[0][0]
    width_mm = float(np.linalg.norm(c[1] - c[0])) * 210.0 / 1240.0
    height_mm = float(np.linalg.norm(c[3] - c[0])) * 297.0 / 1754.0
    assert 139.0 <= width_mm <= 141.0
    assert 139.0 <= height_mm <= 141.0
    pdf_text = doc.getAllText(0).text()
    assert "ATAS" in pdf_text
    doc.close()

    expected_bounds = {
        "kalibrasi": (1.1, 2.65),
        "mulai": (1.5, 6.15),
        "setengah": (1.1, 4.5),
        "selesai": (1.1, 5.5),
        "gagal": (1.1, 3.3),
    }
    for name, (min_dur, max_dur) in expected_bounds.items():
        wav_path = cfg.audio_dir / f"{name}.wav"
        assert wav_path.exists()
        with wave.open(str(wav_path), "rb") as w:
            frames = w.getnframes()
            rate = w.getframerate()
            assert frames > 0
            assert rate in (22050, 24000)
            assert w.getsampwidth() == 2
            assert w.getnchannels() == 1
            dur_s = frames / float(rate)
            assert min_dur <= dur_s <= max_dur, f"{name}.wav duration {dur_s:.2f}s out of [{min_dur}, {max_dur}]"
            pcm = np.frombuffer(w.readframes(frames), dtype="<i2")
            rms = float(np.sqrt(np.mean(pcm.astype(np.float64) ** 2)))
            assert rms > 100.0

    beep_path = cfg.audio_dir / "siap_beep.wav"
    assert beep_path.exists()
    with wave.open(str(beep_path), "rb") as w:
        frames = w.getnframes()
        rate = w.getframerate()
        assert rate == 22050
        assert w.getsampwidth() == 2
        assert w.getnchannels() == 1
        assert 0.08 <= (frames / float(rate)) <= 0.30
        pcm = np.frombuffer(w.readframes(frames), dtype="<i2")
        rms = float(np.sqrt(np.mean(pcm.astype(np.float64) ** 2)))
        assert rms > 100.0


def test_real_offline_pose_detector_smoke_with_bundled_model():
    cfg = load_config()
    detector = OfflinePoseDetector(cfg.model_path)
    try:
        blank_bgr = np.zeros((240, 320, 3), dtype=np.uint8)
        assert detector.detect(blank_bgr, 0) is None
        assert detector.detect(blank_bgr, 33) is None
    finally:
        detector.close()
        detector.close()


def test_audio_cue_player_safe_when_missing_or_muted(qtbot, tmp_path: Path):
    cfg = load_config()
    player = AudioCuePlayer(cfg.audio_dir)
    assert "gagal" in DEFAULT_CUE_NAMES
    assert player.play("nonexistent") is False
    assert player.play("kalibrasi") is True

    player.set_muted(True)
    assert player.play("mulai") is False

    player.set_muted(False)
    assert player.play("selesai") is True
    assert player.play("gagal") is True

    empty_player = AudioCuePlayer(tmp_path / "missing_audio_dir")
    assert empty_player.play("mulai") is False
    assert empty_player.play("siap_beep") is False
    assert player.play("siap_beep") is True


def test_vision_worker_handles_mid_test_camera_disconnect(qtbot):
    cfg = load_config()
    fake_cam = _FlakyCamera(frames_before_fail=2)
    fake_detector = _NoopPoseDetector()
    worker = VisionWorker(
        config=cfg,
        camera_factory=lambda idx: fake_cam,
        pose_detector_factory=lambda path: fake_detector,
        max_consecutive_failures=5,
    )
    errors: list[str] = []
    worker.error_occurred.connect(errors.append)
    worker.configure(camera_index=0, rotation_deg=0, mirror=False, sensor_mode="camera_pose")
    worker.start()
    qtbot.waitUntil(lambda: len(errors) > 0, timeout=4000)
    worker.stop_worker()
    assert fake_cam.released is True
    assert fake_detector.closed is True
    assert "kamera" in errors[0].lower()


def test_vision_worker_handles_mid_test_camera_disconnect_during_running_state(qtbot):
    class _DisconnectOnFlagCamera:
        def __init__(self) -> None:
            self.fail_now = False
            self.released = False
            self._frame = np.full((240, 320, 3), 140, dtype=np.uint8)

        def open(self) -> bool:
            return True

        def read(self):
            time.sleep(0.01)
            if self.fail_now:
                return False, None
            return True, self._frame

        def release(self) -> None:
            self.released = True

    cfg = replace(load_config(), calibration_duration_s=0.10, start_countdown_duration_s=0.0)
    cam = _DisconnectOnFlagCamera()
    detector = _RecordingPoseDetector(
        pose_fn=lambda f, ts: _standing_pose(
            ts / 1000.0, frame_width=f.shape[1], frame_height=f.shape[0]
        )
    )
    worker = VisionWorker(
        config=cfg,
        camera_factory=lambda idx: cam,
        pose_detector_factory=lambda path: detector,
        max_consecutive_failures=4,
    )

    prechecks = []
    metrics = []
    events = []
    errors = []
    worker.precheck_updated.connect(prechecks.append)
    worker.live_metrics_updated.connect(metrics.append)
    worker.session_event.connect(events.append)
    worker.error_occurred.connect(errors.append)

    worker.configure(camera_index=0, rotation_deg=0, mirror=False, sensor_mode="camera_pose")
    worker.begin_precheck(170.0, "camera_pose", target_steps=50)
    worker.start()

    qtbot.waitUntil(lambda: len(prechecks) > 0 and prechecks[-1].ready is True, timeout=4000)
    worker.start_calibration()
    qtbot.waitUntil(
        lambda: "calibration_done" in events and any(m.state == "RUNNING" for m in metrics),
        timeout=4000,
    )

    cam.fail_now = True
    qtbot.waitUntil(lambda: len(errors) > 0, timeout=4000)
    worker.stop_worker()

    assert cam.released is True
    assert detector.closed is True
    assert "kamera" in errors[0].lower()


def test_vision_worker_handles_camera_open_failure_and_releases_resources(qtbot):
    cfg = load_config()
    bad_cam = _UnopenableCamera()
    fake_detector = _NoopPoseDetector()
    worker = VisionWorker(
        config=cfg,
        camera_factory=lambda idx: bad_cam,
        pose_detector_factory=lambda path: fake_detector,
    )
    errors: list[str] = []
    worker.error_occurred.connect(errors.append)
    worker.configure(camera_index=2, rotation_deg=0, mirror=False, sensor_mode="camera_pose")
    worker.start()
    qtbot.waitUntil(lambda: len(errors) > 0, timeout=4000)
    worker.stop_worker()
    assert bad_cam.released is True
    assert fake_detector.closed is True
    assert "kamera" in errors[0].lower()


def test_vision_worker_transforms_frame_before_pose_and_throttles_frame_ready(qtbot):
    cfg = load_config()
    # Raw 120x200 landscape image; top-left pixel has unique BGR marker (10, 20, 30).
    # Rotate 90 CW -> (200, 120), marker moves to top-right (0, 119).
    # Then mirror horizontally -> marker moves back to top-left (0, 0).
    raw_frame = np.full((120, 200, 3), 128, dtype=np.uint8)
    raw_frame[0, 0] = (10, 20, 30)

    cam = _ScriptedCamera(frames=[raw_frame] * 12, loop_last=True, delay_s=0.002)
    detector = _RecordingPoseDetector()
    worker = VisionWorker(
        config=cfg,
        camera_factory=lambda idx: cam,
        pose_detector_factory=lambda path: detector,
    )
    emitted_images: list[QImage] = []
    worker.frame_ready.connect(emitted_images.append)
    worker.configure(camera_index=0, rotation_deg=90, mirror=True, sensor_mode="camera_pose")
    worker.start()
    qtbot.waitUntil(lambda: len(detector.seen_shapes) >= 10, timeout=4000)
    worker.stop_worker()

    assert all(shape == (200, 120, 3) for shape in detector.seen_shapes)
    assert detector.seen_top_left_pixels[0] == (10, 20, 30)
    assert len(emitted_images) >= 1
    assert len(emitted_images) < len(detector.seen_shapes)
    assert emitted_images[0].width() == 120
    assert emitted_images[0].height() == 200
    assert emitted_images[0].format() == QImage.Format.Format_RGB888
    assert cam.released is True
    assert detector.closed is True


def test_vision_worker_precheck_calibration_zero_offset_completion_and_rerun_reset(qtbot):
    cfg = replace(load_config(), calibration_duration_s=0.12, start_countdown_duration_s=0.0)

    state = {"phase": "trial1_cal", "step_tick": 0}

    def pose_fn(frame_bgr, timestamp_ms):
        h, w = frame_bgr.shape[:2]
        t = timestamp_ms / 1000.0
        phase = state["phase"]
        if phase == "trial1_cal":
            # Standing rotated +18 deg yaw, -6 deg tilt during calibration
            return _standing_pose(
                t,
                yaw_rad=np.deg2rad(18.0),
                tilt_rad=np.deg2rad(-6.0),
                frame_width=w,
                frame_height=h,
            )
        if phase == "trial1_hold_zero":
            # Same standing posture right after calibration -> must read ~0 deg!
            return _standing_pose(
                t,
                yaw_rad=np.deg2rad(18.0),
                tilt_rad=np.deg2rad(-6.0),
                frame_width=w,
                frame_height=h,
            )
        if phase == "trial1_steps":
            idx = state["step_tick"]
            state["step_tick"] += 1
            step_num = idx // 3
            lift = 0.08 if (idx % 3 == 1) else 0.0
            is_left = step_num % 2 == 0
            return _standing_pose(
                t,
                left_lift=lift if is_left else 0.0,
                right_lift=0.0 if is_left else lift,
                yaw_rad=np.deg2rad(18.0),
                tilt_rad=np.deg2rad(-6.0),
                frame_width=w,
                frame_height=h,
            )
        # Trial 2: neutral 0 deg posture
        return _standing_pose(t, yaw_rad=0.0, tilt_rad=0.0, frame_width=w, frame_height=h)

    cam = _ScriptedCamera(delay_s=0.015)
    detector = _RecordingPoseDetector(pose_fn=pose_fn)
    worker = VisionWorker(
        config=cfg,
        camera_factory=lambda idx: cam,
        pose_detector_factory=lambda path: detector,
    )

    prechecks = []
    metrics = []
    events = []
    summaries = []
    worker.precheck_updated.connect(prechecks.append)
    worker.live_metrics_updated.connect(metrics.append)
    worker.session_event.connect(events.append)
    worker.summary_ready.connect(summaries.append)

    worker.configure(camera_index=0, rotation_deg=0, mirror=False, sensor_mode="camera_pose")
    worker.begin_precheck(170.0, "camera_pose", target_steps=4)
    worker.start()

    qtbot.waitUntil(lambda: len(prechecks) > 0 and prechecks[-1].ready is True, timeout=4000)

    worker.start_calibration()
    qtbot.waitUntil(lambda: "calibration_done" in events, timeout=4000)

    # Hold same +18 deg / -6 deg posture during RUNNING; zero-offset must yield ~0 deg
    state["phase"] = "trial1_hold_zero"
    hold_start = len(metrics)
    qtbot.waitUntil(lambda: len(metrics) >= hold_start + 3, timeout=4000)
    running_hold = [m for m in metrics[hold_start:] if m.state == "RUNNING"]
    assert len(running_hold) >= 2
    assert abs(running_hold[-1].yaw_deg) < 2.0
    assert abs(running_hold[-1].tilt_deg) < 1.5

    # Now drive 4 steps to trigger auto-completion (use >= 0.25s step cadence)
    cam._delay_s = 0.09
    state["phase"] = "trial1_steps"
    qtbot.waitUntil(lambda: "completed" in events and len(summaries) == 1, timeout=6000)
    assert summaries[0].completion_status == "completed"
    assert summaries[0].step_count == 4

    # Trial 2: start new trial at 0 deg; provider.reset() must clear prior +18 deg offset!
    cam._delay_s = 0.015
    state["phase"] = "trial2_neutral"
    events.clear()
    worker.begin_precheck(170.0, "camera_pose", target_steps=4)
    worker.start_calibration()
    qtbot.waitUntil(lambda: "calibration_done" in events, timeout=4000)
    t2_start = len(metrics)
    qtbot.waitUntil(lambda: len(metrics) >= t2_start + 3, timeout=4000)
    trial2_running = [m for m in metrics[t2_start:] if m.state == "RUNNING"]
    assert len(trial2_running) >= 2
    assert abs(trial2_running[-1].yaw_deg) < 1.5
    assert abs(trial2_running[-1].tilt_deg) < 1.5

    worker.stop_worker()


def test_vision_worker_manual_stop_cancel_reconfigure_and_aruco_precheck(qtbot):
    cfg = replace(load_config(), calibration_duration_s=0.10, start_countdown_duration_s=0.0)

    aruco_dict = cv2.aruco.getPredefinedDictionary(cv2.aruco.DICT_4X4_50)
    marker = cv2.aruco.generateImageMarker(aruco_dict, 0, 120)
    marker_frame = np.full((240, 320, 3), 240, dtype=np.uint8)
    marker_frame[60:180, 100:220] = cv2.cvtColor(marker, cv2.COLOR_GRAY2BGR)
    blank_frame = np.full((240, 320, 3), 240, dtype=np.uint8)

    cam0 = _ScriptedCamera(frames=[marker_frame], loop_last=True, delay_s=0.01)
    cam1 = _ScriptedCamera(frames=[blank_frame], loop_last=True, delay_s=0.01)
    cameras = {0: cam0, 1: cam1}

    detector = _RecordingPoseDetector(
        pose_fn=lambda f, ts: _standing_pose(ts / 1000.0, frame_width=f.shape[1], frame_height=f.shape[0])
    )
    worker = VisionWorker(
        config=cfg,
        camera_factory=lambda idx: cameras[idx],
        pose_detector_factory=lambda path: detector,
    )

    prechecks = []
    metrics = []
    events = []
    summaries = []
    worker.precheck_updated.connect(prechecks.append)
    worker.live_metrics_updated.connect(metrics.append)
    worker.session_event.connect(events.append)
    worker.summary_ready.connect(summaries.append)

    worker.configure(camera_index=0, rotation_deg=0, mirror=False, sensor_mode="camera_aruco")
    worker.begin_precheck(170.0, "camera_aruco", target_steps=50)
    worker.start()

    qtbot.waitUntil(
        lambda: len(prechecks) > 0 and prechecks[-1].ready is True and prechecks[-1].aruco_visible is True,
        timeout=4000,
    )

    worker.start_calibration()
    qtbot.waitUntil(lambda: "calibration_done" in events, timeout=4000)

    # Switch camera index mid-session to cam1 (no ArUco marker -> triggers fallback_active)
    worker.configure(camera_index=1, rotation_deg=0, mirror=False, sensor_mode="camera_aruco")
    qtbot.waitUntil(lambda: cam0.released is True and cam1.opened is True, timeout=4000)
    qtbot.waitUntil(lambda: any(m.state == "RUNNING" and m.fallback_active for m in metrics), timeout=4000)

    worker.stop_manual()
    qtbot.waitUntil(lambda: len(summaries) == 1, timeout=4000)
    assert summaries[0].completion_status == "manual_stop"
    assert summaries[0].clinical_flag == "Tidak Lengkap"

    worker.cancel_test()
    qtbot.waitUntil(lambda: len(metrics) > 0 and metrics[-1].state == "IDLE", timeout=4000)

    worker.stop_worker()
    assert cam1.released is True
    assert detector.closed is True


def test_vision_worker_calibration_failure_reverts_to_precheck_and_validates_inputs(qtbot):
    cfg = replace(load_config(), calibration_duration_s=0.10, start_countdown_duration_s=0.0)
    cam = _ScriptedCamera(delay_s=0.01)
    detector = _NoopPoseDetector()
    worker = VisionWorker(
        config=cfg,
        camera_factory=lambda idx: cam,
        pose_detector_factory=lambda path: detector,
    )

    with pytest.raises(ValueError):
        worker.configure(0, 45, False, "camera_pose")
    with pytest.raises(ValueError):
        worker.configure(0, 0, False, "invalid_mode")
    with pytest.raises(ValueError):
        worker.begin_precheck(-10.0, "camera_pose")
    with pytest.raises(ValueError):
        worker.begin_precheck(170.0, "camera_pose", target_steps=0)

    events = []
    prechecks = []
    worker.session_event.connect(events.append)
    worker.precheck_updated.connect(prechecks.append)

    worker.configure(0, 0, False, "camera_pose")
    worker.begin_precheck(170.0, "camera_pose", target_steps=10)
    worker.start()
    qtbot.waitUntil(lambda: len(prechecks) > 0, timeout=4000)

    # Noop pose detector returns None -> calibration fails and reverts to PRECHECK
    worker.start_calibration()
    qtbot.waitUntil(lambda: "calibration_failed" in events, timeout=4000)

    # Switch sensor mode while in PRECHECK -> require_aruco becomes True
    precheck_count = len(prechecks)
    worker.configure(0, 0, False, "camera_aruco")
    qtbot.waitUntil(
        lambda: len(prechecks) > precheck_count and prechecks[-1].aruco_visible is False,
        timeout=4000,
    )

    worker.stop_worker()
    assert cam.released is True
    assert detector.closed is True

    # Worker can be cleanly restarted after stop_worker()
    cam2 = _ScriptedCamera(delay_s=0.01)
    detector2 = _NoopPoseDetector()
    worker._camera_factory = lambda idx: cam2
    worker._pose_detector_factory = lambda path: detector2
    worker.start()
    qtbot.waitUntil(lambda: cam2.opened is True, timeout=4000)
    worker.stop_worker()
    assert cam2.released is True
    assert detector2.closed is True


def test_vision_worker_ignores_sensor_mode_change_during_calibrating_and_running(qtbot):
    cfg = replace(load_config(), calibration_duration_s=0.12, start_countdown_duration_s=0.0)
    blank_frame = np.full((240, 320, 3), 180, dtype=np.uint8)
    cam = _ScriptedCamera(frames=[blank_frame], loop_last=True, delay_s=0.015)

    # Participant stands rotated +18 deg yaw in camera_pose mode; blank frame has no ArUco marker.
    detector = _RecordingPoseDetector(
        pose_fn=lambda f, ts: _standing_pose(
            ts / 1000.0,
            yaw_rad=np.deg2rad(18.0),
            tilt_rad=np.deg2rad(-5.0),
            frame_width=f.shape[1],
            frame_height=f.shape[0],
        )
    )
    worker = VisionWorker(
        config=cfg,
        camera_factory=lambda idx: cam,
        pose_detector_factory=lambda path: detector,
    )

    prechecks = []
    metrics = []
    events = []
    summaries = []
    worker.precheck_updated.connect(prechecks.append)
    worker.live_metrics_updated.connect(metrics.append)
    worker.session_event.connect(events.append)
    worker.summary_ready.connect(summaries.append)

    worker.configure(0, 0, False, "camera_pose")
    worker.begin_precheck(170.0, "camera_pose", target_steps=50)
    worker.start()

    qtbot.waitUntil(lambda: len(prechecks) > 0 and prechecks[-1].ready is True, timeout=4000)

    # Start calibration in camera_pose, then attempt to switch sensor_mode to camera_aruco mid-CALIBRATING
    worker.start_calibration()
    qtbot.waitUntil(lambda: any(m.state == "CALIBRATING" for m in metrics), timeout=4000)
    worker.configure(0, 0, False, "camera_aruco")

    qtbot.waitUntil(lambda: "calibration_done" in events, timeout=4000)

    # Also attempt to switch sensor_mode to camera_aruco mid-RUNNING
    running_start = len(metrics)
    worker.configure(0, 0, False, "camera_aruco")
    qtbot.waitUntil(lambda: len(metrics) >= running_start + 5, timeout=4000)

    running_samples = [m for m in metrics[running_start:] if m.state == "RUNNING"]
    assert len(running_samples) >= 3
    # Must remain in calibrated camera_pose (~0 deg yaw, no ArUco fallback taint)
    assert all(m.fallback_active is False for m in running_samples)
    assert abs(running_samples[-1].yaw_deg) < 2.0
    assert abs(running_samples[-1].tilt_deg) < 1.5

    worker.stop_manual()
    qtbot.waitUntil(lambda: len(summaries) == 1, timeout=4000)
    assert summaries[0].sensor_mode == "camera_pose"
    assert summaries[0].quality_notes == ""

    # After REVIEW, a new begin_precheck atomically switches active mode & prechecker
    precheck_count = len(prechecks)
    worker.begin_precheck(170.0, "camera_aruco", target_steps=50)
    qtbot.waitUntil(
        lambda: len(prechecks) > precheck_count and prechecks[-1].aruco_visible is False,
        timeout=4000,
    )

    worker.stop_worker()
    assert cam.released is True
    assert detector.closed is True


def test_vision_worker_auto_start_countdown_beeps_triggers_and_resets_on_reconfigure(qtbot):
    cfg = replace(
        load_config(),
        auto_start_hold_s=2.08,
        auto_start_step_out_s=0.15,
        auto_start_stillness_ratio=0.05,
    )
    blank_frame = np.full((240, 320, 3), 180, dtype=np.uint8)
    cam = _ScriptedCamera(frames=[blank_frame], loop_last=True, delay_s=0.015)
    detector = _RecordingPoseDetector(
        pose_fn=lambda f, ts: _standing_pose(
            ts / 1000.0, frame_width=f.shape[1], frame_height=f.shape[0]
        )
    )
    worker = VisionWorker(
        config=cfg,
        camera_factory=lambda idx: cam,
        pose_detector_factory=lambda path: detector,
    )

    statuses = []
    beeps: list[int] = []
    triggers: list[int] = []
    worker.auto_start_updated.connect(statuses.append)
    worker.auto_start_beep.connect(beeps.append)
    worker.auto_start_triggered.connect(lambda: triggers.append(1))

    worker.configure(0, 0, False, "camera_pose")
    worker.begin_precheck(170.0, "camera_pose", target_steps=50)
    worker.set_auto_start_enabled(True)
    worker.start()

    # Wait for initial countdown tick, then configure() mid-countdown -> resets cleanly
    qtbot.waitUntil(lambda: any(s.state == "COUNTDOWN" for s in statuses), timeout=4000)
    beep_mark = len(beeps)
    worker.configure(0, 90, False, "camera_pose")
    assert len(triggers) == 0

    # Steady posture completes full countdown and emits [3, 2, 1] + triggers once
    qtbot.waitUntil(lambda: len(triggers) == 1, timeout=6000)
    assert beeps[beep_mark:] == [3, 2, 1]
    assert statuses[-1].state == "TRIGGERED"

    worker.stop_worker()
    assert cam.released is True
    assert detector.closed is True


def test_vision_worker_disarms_auto_start_on_calibration_fail_and_cancel_until_rearm_or_step_out(qtbot):
    cfg = replace(
        load_config(),
        calibration_duration_s=0.12,
        auto_start_hold_s=0.18,
        auto_start_step_out_s=0.15,
        auto_start_stillness_ratio=0.05,
    )
    blank_frame = np.full((240, 320, 3), 180, dtype=np.uint8)
    cam = _ScriptedCamera(frames=[blank_frame], loop_last=True, delay_s=0.015)
    pose_visible = {"flag": True}

    def _pose_fn(f, ts):
        if not pose_visible["flag"]:
            return None
        return _standing_pose(ts / 1000.0, frame_width=f.shape[1], frame_height=f.shape[0])

    detector = _RecordingPoseDetector(pose_fn=_pose_fn)
    worker = VisionWorker(
        config=cfg,
        camera_factory=lambda idx: cam,
        pose_detector_factory=lambda path: detector,
    )

    statuses = []
    events = []
    triggers: list[int] = []
    worker.auto_start_updated.connect(statuses.append)
    worker.session_event.connect(events.append)
    worker.auto_start_triggered.connect(lambda: triggers.append(1))

    worker.configure(0, 0, False, "camera_pose")
    worker.begin_precheck(170.0, "camera_pose", target_steps=50)
    worker.set_auto_start_enabled(True)
    worker.start()

    # Wait for first auto-trigger, then simulate failed calibration (pose disappears)
    qtbot.waitUntil(lambda: len(triggers) == 1, timeout=4000)
    pose_visible["flag"] = False
    worker.start_calibration()
    qtbot.waitUntil(lambda: "calibration_failed" in events, timeout=4000)

    # Pose returns to frame while in PRECHECK -> must remain DISARMED (no infinite retry)
    pose_visible["flag"] = True
    qtbot.waitUntil(lambda: any(s.state == "DISARMED" for s in statuses), timeout=4000)
    disarm_idx = len(statuses)
    qtbot.waitUntil(lambda: len(statuses) >= disarm_idx + 8, timeout=4000)
    assert all(s.state == "DISARMED" for s in statuses[disarm_idx:])
    assert len(triggers) == 1

    # Step-out >= 0.15s rearms hands-free -> re-entering triggers once more
    pose_visible["flag"] = False
    qtbot.waitUntil(lambda: statuses[-1].state == "ARMED", timeout=4000)
    pose_visible["flag"] = True
    qtbot.waitUntil(lambda: len(triggers) == 2, timeout=4000)

    # cancel_test disarms automatically and survives begin_precheck until explicit rearm_auto_start()
    worker.cancel_test()
    worker.begin_precheck(170.0, "camera_pose", target_steps=50)
    qtbot.waitUntil(lambda: statuses[-1].state == "DISARMED", timeout=4000)
    cancel_idx = len(statuses)
    qtbot.waitUntil(lambda: len(statuses) >= cancel_idx + 6, timeout=4000)
    assert all(s.state == "DISARMED" for s in statuses[cancel_idx:])
    worker.rearm_auto_start()
    qtbot.waitUntil(lambda: len(triggers) == 3, timeout=4000)

    worker.stop_worker()
    assert cam.released is True
    assert detector.closed is True


def test_vision_worker_set_auto_start_paused_preserves_disarm_and_freezes_step_out(qtbot):
    cfg = replace(
        load_config(),
        auto_start_hold_s=0.18,
        auto_start_step_out_s=0.12,
        auto_start_stillness_ratio=0.05,
    )
    blank_frame = np.full((240, 320, 3), 180, dtype=np.uint8)
    cam = _ScriptedCamera(frames=[blank_frame], loop_last=True, delay_s=0.015)
    pose_visible = {"flag": False}

    def _pose_fn(f, ts):
        if not pose_visible["flag"]:
            return None
        return _standing_pose(ts / 1000.0, frame_width=f.shape[1], frame_height=f.shape[0])

    detector = _RecordingPoseDetector(pose_fn=_pose_fn)
    worker = VisionWorker(
        config=cfg,
        camera_factory=lambda idx: cam,
        pose_detector_factory=lambda path: detector,
    )

    statuses = []
    triggers: list[int] = []
    worker.auto_start_updated.connect(statuses.append)
    worker.auto_start_triggered.connect(lambda: triggers.append(1))

    worker.configure(0, 0, False, "camera_pose")
    worker.begin_precheck(170.0, "camera_pose", target_steps=50)
    worker.set_auto_start_enabled(True)
    worker.disarm_auto_start("Tes dibatalkan")
    worker.set_auto_start_paused(True)
    worker.start()

    qtbot.waitUntil(lambda: len(statuses) >= 12, timeout=4000)
    assert all(s.state == "DISARMED" for s in statuses)
    assert len(triggers) == 0

    worker.set_auto_start_paused(False)
    pose_visible["flag"] = True
    qtbot.waitUntil(lambda: len(statuses) >= 18, timeout=4000)
    assert statuses[-1].state == "DISARMED"
    assert len(triggers) == 0

    worker.stop_worker()
    assert cam.released is True
    assert detector.closed is True


def test_vision_worker_emits_mirrored_and_wrong_id_precheck_and_skips_mirror_diag_when_running(
    qtbot, monkeypatch
):
    cfg = replace(load_config(), calibration_duration_s=0.10, start_countdown_duration_s=0.0)
    aruco_dict = cv2.aruco.getPredefinedDictionary(cv2.aruco.DICT_4X4_50)

    def _frame_with_marker(marker_id: int, flipped: bool = False) -> np.ndarray:
        marker = cv2.aruco.generateImageMarker(aruco_dict, marker_id, 120)
        if flipped:
            marker = cv2.flip(marker, 1)
        frame = np.full((240, 320, 3), 240, dtype=np.uint8)
        frame[60:180, 100:220] = cv2.cvtColor(marker, cv2.COLOR_GRAY2BGR)
        return frame

    cam_mirrored = _ScriptedCamera(
        frames=[_frame_with_marker(0, flipped=True)], loop_last=True, delay_s=0.01
    )
    cam_wrong_id = _ScriptedCamera(
        frames=[_frame_with_marker(5, flipped=False)], loop_last=True, delay_s=0.01
    )
    cameras = {0: cam_mirrored, 1: cam_wrong_id}
    detector = _RecordingPoseDetector(
        pose_fn=lambda f, ts: _standing_pose(
            ts / 1000.0, frame_width=f.shape[1], frame_height=f.shape[0]
        )
    )
    worker = VisionWorker(
        config=cfg,
        camera_factory=lambda idx: cameras[idx],
        pose_detector_factory=lambda path: detector,
    )
    prechecks = []
    events = []
    worker.precheck_updated.connect(prechecks.append)
    worker.session_event.connect(events.append)

    observed_diag_flags: list[tuple[str, bool]] = []
    orig_update = worker._aruco_provider.update

    def _spy_update(frame_bgr, pose, timestamp_s, *, diagnose_mirror=False):
        observed_diag_flags.append((worker._engine.state, bool(diagnose_mirror)))
        return orig_update(
            frame_bgr, pose, timestamp_s, diagnose_mirror=diagnose_mirror
        )

    monkeypatch.setattr(worker._aruco_provider, "update", _spy_update)

    # 1. Mirrored marker with mirror=False -> aruco_issue == "mirrored", ready == False
    worker.configure(camera_index=0, rotation_deg=0, mirror=False, sensor_mode="camera_aruco")
    worker.begin_precheck(170.0, "camera_aruco", target_steps=50)
    worker.start()
    qtbot.waitUntil(
        lambda: any(p.aruco_issue == "mirrored" and p.ready is False for p in prechecks),
        timeout=4000,
    )

    # 2. Toggling mirror=True fixes mirrored feed -> ready == True, aruco_issue is None
    worker.configure(camera_index=0, rotation_deg=0, mirror=True, sensor_mode="camera_aruco")
    qtbot.waitUntil(
        lambda: len(prechecks) > 0
        and prechecks[-1].ready is True
        and prechecks[-1].aruco_issue is None,
        timeout=4000,
    )

    # 3. Switch to cam1 (ID 5) -> aruco_issue == "wrong_id", aruco_detected_id == 5
    worker.configure(camera_index=1, rotation_deg=0, mirror=False, sensor_mode="camera_aruco")
    qtbot.waitUntil(
        lambda: any(
            p.aruco_issue == "wrong_id" and p.aruco_detected_id == 5 for p in prechecks
        ),
        timeout=4000,
    )

    # 4. Switch back to cam0 with mirror=True, start calibration -> diagnose_mirror False in CALIBRATING/RUNNING
    worker.configure(camera_index=0, rotation_deg=0, mirror=True, sensor_mode="camera_aruco")
    qtbot.waitUntil(
        lambda: len(prechecks) > 0
        and prechecks[-1].ready is True
        and prechecks[-1].aruco_visible is True,
        timeout=4000,
    )
    worker.start_calibration()
    qtbot.waitUntil(lambda: "calibration_done" in events, timeout=4000)
    qtbot.waitUntil(
        lambda: any(st == "RUNNING" for st, _ in observed_diag_flags),
        timeout=4000,
    )

    assert any(st == "PRECHECK" and flag is True for st, flag in observed_diag_flags)
    assert all(
        flag is False
        for st, flag in observed_diag_flags
        if st in ("CALIBRATING", "RUNNING")
    )

    worker.stop_worker()
    assert cam_mirrored.released is True
    assert cam_wrong_id.released is True
    assert detector.closed is True


def test_vision_worker_drops_superseded_precheck_frames_after_configure(qtbot):
    cfg = replace(load_config(), calibration_duration_s=0.10, start_countdown_duration_s=0.0)
    aruco_dict = cv2.aruco.getPredefinedDictionary(cv2.aruco.DICT_4X4_50)
    mirrored_marker = cv2.flip(cv2.aruco.generateImageMarker(aruco_dict, 0, 120), 1)
    cam_frame = np.full((240, 320, 3), 240, dtype=np.uint8)
    cam_frame[60:180, 100:220] = cv2.cvtColor(mirrored_marker, cv2.COLOR_GRAY2BGR)

    cam = _ScriptedCamera(frames=[cam_frame], loop_last=True, delay_s=0.01)
    inference_calls = 0

    def _pose_trigger_reconfigure(f, ts):
        nonlocal inference_calls
        inference_calls += 1
        if inference_calls == 1:
            # Flip mirror=True mid-inference on the very first mirror=False frame
            worker.configure(
                camera_index=0, rotation_deg=0, mirror=True, sensor_mode="camera_aruco"
            )
        return _standing_pose(
            ts / 1000.0, frame_width=f.shape[1], frame_height=f.shape[0]
        )

    detector = _RecordingPoseDetector(pose_fn=_pose_trigger_reconfigure)
    worker = VisionWorker(
        config=cfg,
        camera_factory=lambda _idx: cam,
        pose_detector_factory=lambda _path: detector,
    )
    prechecks = []
    worker.precheck_updated.connect(prechecks.append)

    worker.configure(camera_index=0, rotation_deg=0, mirror=False, sensor_mode="camera_aruco")
    worker.begin_precheck(170.0, "camera_aruco", target_steps=50)
    worker.start()

    qtbot.waitUntil(
        lambda: len(prechecks) > 0 and prechecks[-1].ready is True and prechecks[-1].aruco_visible is True,
        timeout=4000,
    )
    assert not any(p.aruco_issue == "mirrored" for p in prechecks)

    worker.stop_worker()
    assert cam.released is True
    assert detector.closed is True


def test_vision_worker_ready_countdown_dual_aruco_offsets_rotated_diag_and_stop_bool(qtbot):
    cfg = replace(load_config(), calibration_duration_s=0.12, start_countdown_duration_s=0.18)
    aruco_dict = cv2.aruco.getPredefinedDictionary(cv2.aruco.DICT_4X4_50)

    def _marker_frame(rotated_90: bool = False) -> np.ndarray:
        marker = cv2.aruco.generateImageMarker(aruco_dict, 0, 120)
        if rotated_90:
            marker = cv2.rotate(marker, cv2.ROTATE_90_CLOCKWISE)
        frame = np.full((240, 320, 3), 240, dtype=np.uint8)
        frame[60:180, 100:220] = cv2.cvtColor(marker, cv2.COLOR_GRAY2BGR)
        return frame

    cam_rot = _ScriptedCamera(frames=[_marker_frame(rotated_90=True)], loop_last=True, delay_s=0.01)
    cam_ok = _ScriptedCamera(frames=[_marker_frame(rotated_90=False)], loop_last=True, delay_s=0.01)
    cam_occ = _ScriptedCamera(frames=[np.full((240, 320, 3), 240, dtype=np.uint8)], loop_last=True, delay_s=0.01)
    cameras = {0: cam_rot, 1: cam_ok, 2: cam_occ}
    detector = _RecordingPoseDetector(
        pose_fn=lambda f, ts: _standing_pose(
            ts / 1000.0,
            yaw_rad=np.deg2rad(-15.0),
            frame_width=f.shape[1],
            frame_height=f.shape[0],
        )
    )
    worker = VisionWorker(
        config=cfg,
        camera_factory=lambda idx: cameras[idx],
        pose_detector_factory=lambda path: detector,
    )
    prechecks = []
    metrics = []
    events = []
    worker.precheck_updated.connect(prechecks.append)
    worker.live_metrics_updated.connect(metrics.append)
    worker.session_event.connect(events.append)

    worker.configure(camera_index=0, rotation_deg=0, mirror=False, sensor_mode="camera_aruco", lens_profile="webcam")
    worker.begin_precheck(170.0, "camera_aruco", target_steps=50, step_sensitivity="standard", lens_profile="webcam")
    worker.start()

    # Rotated 90 deg marker on cam 0 reports aruco_issue == "rotated"
    qtbot.waitUntil(lambda: any(p.aruco_issue == "rotated" for p in prechecks), timeout=4000)

    # Switch to upright marker on cam 1 -> READY -> calibrate -> READY_COUNTDOWN -> running_started -> RUNNING
    worker.configure(camera_index=1, rotation_deg=0, mirror=False, sensor_mode="camera_aruco", lens_profile="webcam")
    qtbot.waitUntil(lambda: len(prechecks) > 0 and prechecks[-1].ready is True, timeout=4000)

    worker.start_calibration()
    qtbot.waitUntil(lambda: "calibration_done" in events, timeout=4000)
    assert any(m.state == "READY_COUNTDOWN" and m.step_count == 0 for m in metrics)

    qtbot.waitUntil(lambda: "running_started" in events, timeout=4000)
    qtbot.waitUntil(lambda: any(m.state == "RUNNING" for m in metrics), timeout=4000)
    running_m = [m for m in metrics if m.state == "RUNNING"]
    assert abs(running_m[-1].yaw_deg) < 2.5

    # Occlude ArUco marker mid-RUNNING (cam 2): dual Pose offset (-15 deg) stays calibrated at ~0 deg!
    occ_mark = len(metrics)
    worker.configure(camera_index=2, rotation_deg=0, mirror=False, sensor_mode="camera_aruco", lens_profile="webcam")
    qtbot.waitUntil(
        lambda: any(m.state == "RUNNING" and m.fallback_active for m in metrics[occ_mark:]),
        timeout=4000,
    )
    occ_m = [m for m in metrics[occ_mark:] if m.state == "RUNNING" and m.fallback_active]
    assert abs(occ_m[-1].yaw_deg) < 2.5

    assert worker.stop_worker() is True
    assert cam_rot.released is True
    assert cam_ok.released is True
    assert cam_occ.released is True
    assert detector.closed is True


def test_vision_worker_preserves_queued_lens_and_sensitivity_across_sync_calls(qtbot):
    cfg = load_config()
    blank_frame = np.full((240, 320, 3), 180, dtype=np.uint8)
    cam = _ScriptedCamera(frames=[blank_frame], loop_last=True, delay_s=0.015)
    detector = _RecordingPoseDetector(
        pose_fn=lambda f, ts: _standing_pose(
            ts / 1000.0, frame_width=f.shape[1], frame_height=f.shape[0]
        )
    )
    worker = VisionWorker(
        config=cfg,
        camera_factory=lambda idx: cam,
        pose_detector_factory=lambda path: detector,
    )

    worker.set_lens_profile("phone")
    worker.set_step_sensitivity("low_lift")
    # Simulate _sync_worker_precheck calling configure/begin_precheck with omitted optionals
    worker.configure(0, 0, False, "camera_pose")
    worker.begin_precheck(170.0, "camera_pose", target_steps=50)
    worker.start()

    qtbot.waitUntil(
        lambda: worker._last_precheck_args is not None and worker._lens_profile == "phone",
        timeout=4000,
    )
    assert worker._step_sensitivity == "low_lift"
    assert worker._last_precheck_args[3] == "low_lift"
    assert worker._last_precheck_args[4] == "phone"
    assert worker.stop_worker() is True


def test_vision_worker_forwards_camera_backend_to_default_camera_stream(qtbot, monkeypatch):
    cfg = load_config()
    blank_frame = np.full((240, 320, 3), 180, dtype=np.uint8)
    created: list[tuple[int, str]] = []

    class _FakeStream:
        def __init__(self, index: int = 0, preferred_backend: str = "") -> None:
            self.index = index
            self.preferred_backend = preferred_backend
            self.released = False
            created.append((index, preferred_backend))

        def open(self) -> bool:
            return True

        def read(self):
            time.sleep(0.01)
            return True, blank_frame.copy()

        def release(self) -> None:
            self.released = True

    monkeypatch.setattr("app.workers.vision_worker.CameraStream", _FakeStream)
    detector = _RecordingPoseDetector(
        pose_fn=lambda f, ts: _standing_pose(
            ts / 1000.0, frame_width=f.shape[1], frame_height=f.shape[0]
        )
    )
    worker = VisionWorker(
        config=cfg,
        pose_detector_factory=lambda path: detector,
    )

    worker.set_camera_backend("MSMF")
    worker.configure(1, 0, False, "camera_pose")
    worker.begin_precheck(170.0, "camera_pose", target_steps=50)
    worker.start()

    qtbot.waitUntil(lambda: len(created) >= 1, timeout=4000)
    assert created[0] == (1, "MSMF")

    worker.set_camera_backend("DSHOW")
    qtbot.waitUntil(lambda: len(created) >= 2, timeout=4000)
    assert created[1] == (1, "DSHOW")
    assert worker.stop_worker() is True



