"""Non-blocking QThread pipeline for camera capture, pose estimation, and FST tracking."""

from collections import deque
from pathlib import Path
import threading
import time
from typing import Any, Callable

import cv2
import numpy as np
from PySide6.QtCore import QObject, QThread, Signal, Slot
from PySide6.QtGui import QImage

from app.config import AppConfig
from app.core.auto_start import AutoStartTracker
from app.core.camera import CameraStream, transform_frame
from app.core.pose_overlay import draw_pose_overlay
from app.core.precheck import PreTestChecker
from app.core.session_engine import FSTSessionEngine
from app.models.domain import PoseFrame
from app.sensors.aruco_provider import ArucoOrientationProvider
from app.sensors.base import SUPPORTED_LENS_PROFILES, OrientationProvider
from app.sensors.pose_provider import PoseOrientationProvider

_FRAME_EMIT_INTERVAL_S = 0.04  # <= 25 FPS UI preview throttle
_RETRY_SLEEP_MS = 15
_SUPPORTED_ROTATIONS: tuple[int, ...] = (0, 90, 180, 270)
_SUPPORTED_SENSOR_MODES: tuple[str, ...] = ("camera_pose", "camera_aruco")
_SUPPORTED_SENSITIVITIES: tuple[str, ...] = ("standard", "low_lift")


class VisionWorker(QThread):
    """Background worker executing camera capture, CV inference, and FST state tracking."""

    frame_ready = Signal(QImage)
    precheck_updated = Signal(object)
    auto_start_updated = Signal(object)
    auto_start_beep = Signal(int)
    auto_start_triggered = Signal()
    live_metrics_updated = Signal(object)
    session_event = Signal(str)
    summary_ready = Signal(object)
    error_occurred = Signal(str)

    def __init__(
        self,
        config: AppConfig,
        camera_factory: Callable[[int], Any] | None = None,
        pose_detector_factory: Callable[[Path], Any] | None = None,
        max_consecutive_failures: int = 15,
        parent: QObject | None = None,
    ) -> None:
        super().__init__(parent)
        if int(max_consecutive_failures) < 1:
            raise ValueError(
                f"max_consecutive_failures must be >= 1, got {max_consecutive_failures!r}"
            )

        self._config = config
        self._default_camera_factory = self._create_default_camera_stream
        self._camera_factory = (
            camera_factory
            if camera_factory is not None
            else self._default_camera_factory
        )
        self._pose_detector_factory = (
            pose_detector_factory
            if pose_detector_factory is not None
            else _create_default_pose_detector
        )
        self._max_consecutive_failures = int(max_consecutive_failures)

        self._lock = threading.Lock()
        self._stop_event = threading.Event()
        self._commands: deque[tuple[Any, ...]] = deque()

        self._desired_camera_index = 0
        self._desired_camera_backend = ""
        self._desired_rotation_deg = 0
        self._desired_mirror = False
        self._active_sensor_mode = "camera_pose"
        self._lens_profile = _validate_lens_profile(config.lens_profile)
        self._step_sensitivity = _validate_step_sensitivity(config.step_sensitivity)
        self._last_precheck_args: tuple[float, str, int | None, str, str] | None = None

        self._engine = FSTSessionEngine(config)
        self._auto_start = AutoStartTracker(
            hold_duration_s=config.auto_start_hold_s,
            step_out_duration_s=config.auto_start_step_out_s,
            stillness_ratio=config.auto_start_stillness_ratio,
            settle_duration_s=config.auto_start_settle_s,
        )
        self._pose_provider = PoseOrientationProvider()
        self._aruco_provider = ArucoOrientationProvider(
            marker_size_m=config.aruco_marker_size_m,
            lens_profile=self._lens_profile,
        )
        self._prechecker = PreTestChecker(require_aruco=False)

    def set_camera_backend(self, backend: str) -> None:
        """Thread-safely update preferred OpenCV capture backend for camera opening."""
        cleaned = str(backend or "").strip().upper()
        with self._lock:
            self._desired_camera_backend = cleaned

    def configure(
        self,
        camera_index: int,
        rotation_deg: int,
        mirror: bool,
        sensor_mode: str,
        lens_profile: str | None = None,
        camera_backend: str | None = None,
    ) -> None:
        """Thread-safely update camera index, frame orientation, sensor mode, and lens profile."""
        idx = int(camera_index)
        if idx < 0:
            raise ValueError(f"Indeks kamera tidak boleh negatif: {camera_index!r}")

        rot = int(rotation_deg)
        if rot not in _SUPPORTED_ROTATIONS:
            raise ValueError(
                f"Rotasi frame harus salah satu dari {_SUPPORTED_ROTATIONS}, bukan {rotation_deg!r}"
            )

        mode = _validate_sensor_mode(sensor_mode)
        resolved_lens = (
            _validate_lens_profile(lens_profile)
            if lens_profile is not None
            else None
        )
        with self._lock:
            self._desired_camera_index = idx
            if camera_backend is not None:
                self._desired_camera_backend = str(camera_backend).strip().upper()
            self._desired_rotation_deg = rot
            self._desired_mirror = bool(mirror)
            self._commands.append(("configure_mode", mode, resolved_lens))

    def begin_precheck(
        self,
        height_cm: float,
        sensor_mode: str,
        target_steps: int | None = None,
        step_sensitivity: str | None = None,
        lens_profile: str | None = None,
    ) -> None:
        """Thread-safely configure participant session parameters and enter PRECHECK."""
        resolved_height = float(height_cm)
        if not np.isfinite(resolved_height) or resolved_height <= 0.0:
            raise ValueError("Tinggi badan peserta harus berupa angka positif yang valid.")

        mode = _validate_sensor_mode(sensor_mode)
        if target_steps is not None and (
            isinstance(target_steps, bool) or int(target_steps) < 1
        ):
            raise ValueError("Target langkah harus minimal 1 langkah.")
        resolved_target = None if target_steps is None else int(target_steps)
        resolved_sens = (
            _validate_step_sensitivity(step_sensitivity)
            if step_sensitivity is not None
            else None
        )
        resolved_lens = (
            _validate_lens_profile(lens_profile)
            if lens_profile is not None
            else None
        )

        with self._lock:
            self._commands.append(
                ("begin_precheck", resolved_height, mode, resolved_target, resolved_sens, resolved_lens)
            )

    @Slot(str)
    def set_step_sensitivity(self, sensitivity: str) -> None:
        """Thread-safely update step detection sensitivity profile for future sessions."""
        resolved = _validate_step_sensitivity(sensitivity)
        with self._lock:
            self._commands.append(("set_step_sensitivity", resolved))

    @Slot(str)
    def set_lens_profile(self, lens_profile: str) -> None:
        """Thread-safely update camera lens FOV profile."""
        resolved = _validate_lens_profile(lens_profile)
        with self._lock:
            self._commands.append(("set_lens_profile", resolved))

    @Slot()
    def start_calibration(self) -> None:
        """Thread-safely request transition into 3-second calibration."""
        with self._lock:
            self._commands.append(("start_calibration",))

    @Slot()
    def stop_manual(self) -> None:
        """Thread-safely request immediate manual stop and summary emission."""
        with self._lock:
            self._commands.append(("stop_manual",))

    @Slot()
    def cancel_test(self) -> None:
        """Thread-safely cancel any active session and return engine to IDLE."""
        with self._lock:
            self._commands.append(("cancel_test",))

    @Slot(bool)
    def set_auto_start_enabled(self, enabled: bool) -> None:
        """Thread-safely toggle optional hands-free auto-start calibration mode."""
        with self._lock:
            self._commands.append(("auto_start_enabled", bool(enabled)))

    @Slot(str)
    def disarm_auto_start(self, reason: str = "") -> None:
        """Thread-safely pause auto-start until step-out recovery or explicit rearm."""
        with self._lock:
            self._commands.append(("auto_start_disarm", str(reason)))

    @Slot()
    def rearm_auto_start(self) -> None:
        """Thread-safely rearm auto-start calibration when enabled."""
        with self._lock:
            self._commands.append(("auto_start_rearm",))

    @Slot()
    def reset_auto_start_countdown(self) -> None:
        """Thread-safely reset any active auto-start countdown (preserving DISARMED)."""
        with self._lock:
            self._commands.append(("auto_start_reset",))

    @Slot(bool)
    def set_auto_start_paused(self, paused: bool) -> None:
        """Thread-safely pause or resume auto-start without touching DISARMED state."""
        with self._lock:
            self._commands.append(("auto_start_paused", bool(paused)))

    @Slot()
    def stop_worker(self, timeout_ms: int = 3000) -> bool:
        """Signal the capture loop to exit cleanly and wait for thread shutdown."""
        self._stop_event.set()
        self.requestInterruption()
        finished = True
        if self.isRunning():
            finished = bool(self.wait(int(timeout_ms)))
        if finished:
            self._stop_event.clear()
        return finished

    def run(self) -> None:
        """Execute camera capture, transformation, pose/ArUco inference, and tracking."""
        camera: Any | None = None
        pose_detector: Any | None = None
        active_camera_index: int | None = None
        active_camera_backend: str | None = None
        consecutive_failures = 0
        loop_start_s = time.monotonic()
        last_emit_s: float | None = None

        try:
            pose_detector = self._pose_detector_factory(self._config.model_path)

            while not self._should_stop():
                now_s = time.monotonic()
                self._drain_commands(now_s)
                if self._should_stop():
                    break

                cam_idx, cam_backend, rot_deg, mirror = self._snapshot_config()
                pre_infer_sensor_mode = self._active_sensor_mode

                if (
                    camera is None
                    or active_camera_index != cam_idx
                    or active_camera_backend != cam_backend
                ):
                    camera_to_close = camera
                    camera = None
                    _safe_close(camera_to_close, "release")

                    candidate = self._create_camera(cam_idx, cam_backend)
                    camera = candidate
                    if not candidate.open():
                        self.error_occurred.emit(
                            f"Kamera indeks {cam_idx} tidak dapat dibuka. Periksa sambungan kamera."
                        )
                        break
                    active_camera_index = cam_idx
                    active_camera_backend = cam_backend
                    consecutive_failures = 0

                ok, raw_frame = camera.read()
                if not ok or raw_frame is None or raw_frame.size == 0:
                    consecutive_failures += 1
                    if consecutive_failures >= self._max_consecutive_failures:
                        self.error_occurred.emit(
                            "Koneksi kamera terputus. Periksa kabel atau aplikasi kamera lalu coba lagi."
                        )
                        break
                    self.msleep(_RETRY_SLEEP_MS)
                    continue

                consecutive_failures = 0
                frame_bgr = transform_frame(raw_frame, rotation_deg=rot_deg, mirror=mirror)

                detect_now_s = time.monotonic()
                timestamp_ms = max(0, int((detect_now_s - loop_start_s) * 1000.0))
                pose = pose_detector.detect(frame_bgr, timestamp_ms)

                # Apply any commands submitted during inference before advancing session state.
                step_now_s = time.monotonic()
                self._drain_commands(step_now_s)
                if self._should_stop():
                    break
                if self._engine.state == "PRECHECK" and (
                    self._snapshot_config() != (cam_idx, cam_backend, rot_deg, mirror)
                    or self._active_sensor_mode != pre_infer_sensor_mode
                ):
                    continue

                if (
                    last_emit_s is None
                    or (step_now_s - last_emit_s) >= _FRAME_EMIT_INTERVAL_S
                ):
                    annotated = draw_pose_overlay(frame_bgr, pose)
                    self.frame_ready.emit(_bgr_to_qimage(annotated))
                    last_emit_s = step_now_s

                self._process_session_step(frame_bgr, pose, step_now_s, mirror=mirror)

        except Exception as exc:
            self.error_occurred.emit(f"Terjadi kesalahan pemrosesan kamera/pose: {exc}")
        finally:
            _safe_close(camera, "release")
            _safe_close(pose_detector, "close")
            self._stop_event.clear()

    def _create_default_camera_stream(self, index: int) -> Any:
        return CameraStream(index)

    def _create_camera(self, index: int, backend: str) -> Any:
        if self._camera_factory == self._default_camera_factory:
            return CameraStream(index, preferred_backend=backend)
        return self._camera_factory(index)

    def _should_stop(self) -> bool:
        return self._stop_event.is_set() or self.isInterruptionRequested()

    def _snapshot_config(self) -> tuple[int, str, int, bool]:
        with self._lock:
            return (
                self._desired_camera_index,
                self._desired_camera_backend,
                self._desired_rotation_deg,
                self._desired_mirror,
            )

    def _drain_commands(self, now_s: float) -> None:
        with self._lock:
            pending = list(self._commands)
            self._commands.clear()

        for cmd in pending:
            self._execute_command(cmd, now_s)

    def _execute_command(self, cmd: tuple[Any, ...], now_s: float) -> None:
        kind = cmd[0]
        if kind == "configure_mode":
            mode = cmd[1]
            raw_lens = cmd[2] if len(cmd) > 2 else None
            lens_profile = raw_lens if raw_lens is not None else self._lens_profile
            if self._engine.state in ("CALIBRATING", "READY_COUNTDOWN", "RUNNING"):
                return
            self._auto_start.reset_countdown()
            self._active_sensor_mode = mode
            self._lens_profile = lens_profile
            self._aruco_provider.set_lens_profile(lens_profile)
            self._prechecker = PreTestChecker(require_aruco=(mode == "camera_aruco"))
            if (
                self._engine.state == "PRECHECK"
                and self._last_precheck_args is not None
                and (
                    self._last_precheck_args[1] != mode
                    or self._last_precheck_args[4] != lens_profile
                )
            ):
                height_cm, _, target_steps, sens, _ = self._last_precheck_args
                self._last_precheck_args = (height_cm, mode, target_steps, sens, lens_profile)
                self._engine.begin_precheck(
                    height_cm,
                    mode,
                    target_steps,
                    step_sensitivity=sens,
                    lens_profile=lens_profile,
                )
                self._reset_providers()
            return

        if kind == "begin_precheck":
            _, height_cm, mode, target_steps, raw_sens, raw_lens = cmd
            step_sensitivity = raw_sens if raw_sens is not None else self._step_sensitivity
            lens_profile = raw_lens if raw_lens is not None else self._lens_profile
            self._last_precheck_args = (
                height_cm,
                mode,
                target_steps,
                step_sensitivity,
                lens_profile,
            )
            self._active_sensor_mode = mode
            self._step_sensitivity = step_sensitivity
            self._lens_profile = lens_profile
            self._aruco_provider.set_lens_profile(lens_profile)
            self._engine.begin_precheck(
                height_cm,
                mode,
                target_steps,
                step_sensitivity=step_sensitivity,
                lens_profile=lens_profile,
            )
            self._auto_start.reset_countdown()
            self._reset_providers()
            self._prechecker = PreTestChecker(require_aruco=(mode == "camera_aruco"))
            return

        if kind == "set_step_sensitivity":
            self._step_sensitivity = cmd[1]
            if self._engine.state == "PRECHECK" and self._last_precheck_args is not None:
                height_cm, mode, target_steps, _, lens_profile = self._last_precheck_args
                self._last_precheck_args = (
                    height_cm,
                    mode,
                    target_steps,
                    self._step_sensitivity,
                    lens_profile,
                )
                self._engine.begin_precheck(
                    height_cm,
                    mode,
                    target_steps,
                    step_sensitivity=self._step_sensitivity,
                    lens_profile=lens_profile,
                )
            return

        if kind == "set_lens_profile":
            self._lens_profile = cmd[1]
            self._aruco_provider.set_lens_profile(self._lens_profile)
            if self._engine.state == "PRECHECK" and self._last_precheck_args is not None:
                height_cm, mode, target_steps, sens, _ = self._last_precheck_args
                self._last_precheck_args = (
                    height_cm,
                    mode,
                    target_steps,
                    sens,
                    self._lens_profile,
                )
                self._engine.begin_precheck(
                    height_cm,
                    mode,
                    target_steps,
                    step_sensitivity=sens,
                    lens_profile=self._lens_profile,
                )
            return

        if kind == "start_calibration":
            if self._engine.state in ("PRECHECK", "CALIBRATING"):
                self._auto_start.reset_countdown()
                self._reset_providers()
                self._engine.start_calibration(now_s)
            return

        if kind == "stop_manual":
            if self._engine.state == "RUNNING":
                summary = self._engine.stop_manual(now_s)
                live, _ = self._engine.process_frame(None, None, now_s)
                self.live_metrics_updated.emit(live)
                self.summary_ready.emit(summary)
            return

        if kind == "cancel_test":
            self._last_precheck_args = None
            self._active_sensor_mode = "camera_pose"
            self._engine.cancel()
            self._auto_start.disarm("Tes dibatalkan")
            self._reset_providers()
            self._prechecker = PreTestChecker(require_aruco=False)
            idle_live, _ = self._engine.process_frame(None, None, now_s)
            self.live_metrics_updated.emit(idle_live)
            return

        if kind == "auto_start_enabled":
            self._auto_start.set_enabled(bool(cmd[1]))
            if not self._auto_start.enabled:
                disabled_status, _, _ = self._auto_start.update(False, None, now_s)
                self.auto_start_updated.emit(disabled_status)
            return

        if kind == "auto_start_disarm":
            self._auto_start.disarm(str(cmd[1]))
            return

        if kind == "auto_start_rearm":
            self._auto_start.rearm()
            return

        if kind == "auto_start_reset":
            self._auto_start.reset_countdown()
            return

        if kind == "auto_start_paused":
            self._auto_start.set_paused(bool(cmd[1]))

    def _reset_providers(self) -> None:
        self._pose_provider.reset()
        self._aruco_provider.reset()

    def _active_provider(self, sensor_mode: str) -> OrientationProvider:
        if sensor_mode == "camera_aruco":
            return self._aruco_provider
        return self._pose_provider

    def _process_session_step(
        self,
        frame_bgr: np.ndarray,
        pose: PoseFrame | None,
        now_s: float,
        *,
        mirror: bool = False,
    ) -> None:
        state = self._engine.state
        if state not in ("PRECHECK", "CALIBRATING", "READY_COUNTDOWN", "RUNNING"):
            return

        sensor_mode = self._active_sensor_mode
        aruco_mode = sensor_mode == "camera_aruco"
        provider = self._active_provider(sensor_mode)
        if aruco_mode:
            orientation = self._aruco_provider.update(
                frame_bgr,
                pose,
                now_s,
                diagnose_mirror=(state == "PRECHECK"),
            )
        else:
            orientation = provider.update(frame_bgr, pose, now_s)
        aruco_fallback_used = bool(aruco_mode and self._aruco_provider.last_used_fallback)
        aruco_detected: bool | None = (
            (orientation is not None and not aruco_fallback_used)
            if aruco_mode
            else None
        )

        if state == "PRECHECK":
            diag = self._aruco_provider.last_diagnostic if aruco_mode else "not_found"
            aruco_issue = diag if diag in ("mirrored", "wrong_id", "rotated") else None
            aruco_detected_id = (
                self._aruco_provider.last_detected_id
                if aruco_issue is not None or diag == "detected"
                else None
            )
            status = self._prechecker.evaluate(
                frame_bgr,
                pose,
                aruco_detected=aruco_detected,
                aruco_issue=aruco_issue,
                aruco_detected_id=aruco_detected_id,
                expected_aruco_id=self._aruco_provider.marker_id,
                mirror_enabled=mirror,
            )
            self.precheck_updated.emit(status)
            auto_status, beep_sec, should_trigger = self._auto_start.update(
                status.ready,
                pose,
                now_s,
            )
            self.auto_start_updated.emit(auto_status)
            if beep_sec is not None:
                self.auto_start_beep.emit(beep_sec)
            if should_trigger:
                self.auto_start_triggered.emit()
            return

        unoffset_aruco = self._aruco_provider.last_unoffset_aruco if aruco_mode else None
        unoffset_pose = self._aruco_provider.last_unoffset_pose if aruco_mode else None
        live, event = self._engine.process_frame(
            pose,
            orientation,
            now_s,
            aruco_fallback_used=aruco_fallback_used,
            unoffset_aruco=unoffset_aruco,
            unoffset_pose=unoffset_pose,
        )
        if event == "calibration_done":
            baseline = self._engine.get_calibration_baseline()
            if baseline is not None:
                if aruco_mode:
                    self._aruco_provider.set_dual_zero_offset(
                        baseline.baseline_yaw_deg,
                        baseline.baseline_tilt_deg,
                        baseline.baseline_pose_yaw_deg,
                        baseline.baseline_pose_tilt_deg,
                    )
                else:
                    provider.set_zero_offset(
                        baseline.baseline_yaw_deg,
                        baseline.baseline_tilt_deg,
                    )
        elif event == "calibration_failed":
            self._reset_providers()
            self._auto_start.disarm("Kalibrasi gagal")

        self.live_metrics_updated.emit(live)
        if event is not None:
            self.session_event.emit(event)
            if event == "completed":
                summary = self._engine.get_summary()
                if summary is not None:
                    self.summary_ready.emit(summary)


def _validate_sensor_mode(sensor_mode: str) -> str:
    if not isinstance(sensor_mode, str):
        raise ValueError(f"Mode sensor tidak valid: {sensor_mode!r}")
    mode = sensor_mode.strip()
    if mode not in _SUPPORTED_SENSOR_MODES:
        raise ValueError(
            f"Mode sensor harus salah satu dari {_SUPPORTED_SENSOR_MODES}, bukan {sensor_mode!r}"
        )
    return mode


def _validate_lens_profile(lens_profile: str) -> str:
    if not isinstance(lens_profile, str):
        raise ValueError(f"Profil lensa tidak valid: {lens_profile!r}")
    cleaned = lens_profile.strip().lower()
    if cleaned not in SUPPORTED_LENS_PROFILES:
        raise ValueError(
            f"Profil lensa harus salah satu dari {SUPPORTED_LENS_PROFILES}, bukan {lens_profile!r}"
        )
    return cleaned


def _validate_step_sensitivity(sensitivity: str) -> str:
    if not isinstance(sensitivity, str):
        raise ValueError(f"Sensitivitas langkah tidak valid: {sensitivity!r}")
    cleaned = sensitivity.strip().lower()
    if cleaned not in _SUPPORTED_SENSITIVITIES:
        raise ValueError(
            f"Sensitivitas langkah harus salah satu dari {_SUPPORTED_SENSITIVITIES}, bukan {sensitivity!r}"
        )
    return cleaned


def _bgr_to_qimage(frame_bgr: np.ndarray) -> QImage:
    if frame_bgr.ndim == 2:
        rgb = cv2.cvtColor(frame_bgr, cv2.COLOR_GRAY2RGB)
    elif frame_bgr.ndim == 3 and frame_bgr.shape[2] == 4:
        rgb = cv2.cvtColor(frame_bgr, cv2.COLOR_BGRA2RGB)
    else:
        rgb = cv2.cvtColor(frame_bgr, cv2.COLOR_BGR2RGB)
    contiguous = np.ascontiguousarray(rgb)
    height, width, _ = contiguous.shape
    return QImage(
        contiguous.data,
        width,
        height,
        int(contiguous.strides[0]),
        QImage.Format.Format_RGB888,
    ).copy()


def _create_default_pose_detector(model_path: Path) -> Any:
    """Lazily import MediaPipe on the worker thread so startup never blocks."""
    from app.core.pose_detector import OfflinePoseDetector

    return OfflinePoseDetector(model_path)


def _safe_close(resource: Any | None, method_name: str) -> None:
    if resource is None:
        return
    try:
        getattr(resource, method_name)()
    except Exception:
        pass
