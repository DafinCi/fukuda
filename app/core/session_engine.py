"""FST session state machine, clinical classification, and metrics aggregation."""

import math
import statistics

from app.config import AppConfig
from app.core.calibration import CalibrationEngine
from app.core.step_counter import StepCounter
from app.models.domain import (
    CalibrationBaseline,
    Landmark2D,
    LiveMetrics,
    OrientationSample,
    PoseFrame,
    TestSummary,
    TimeseriesPoint,
)
from app.sensors.base import wrap_angle_deg

_HIP_MIN_VISIBILITY = 0.45
_SHOULDER_MIN_VISIBILITY = 0.45
_SCALE_FACTOR_MIN = 0.50
_SCALE_FACTOR_MAX = 2.00
_FORWARD_RATIO_MIN = 0.35
_FORWARD_RATIO_MAX = 1.80
_TIMESERIES_INTERVAL_S = 0.2
_LANDING_TIMEOUT_S = 0.80
_TIME_EPSILON_S = 1e-9
_HALFWAY_MIN_TARGET_STEPS = 10

_KNEE_FALLBACK_NOTE = (
    "Pergelangan kaki sempat terpotong/tertutup; penghitungan langkah menggunakan fallback lutut."
)
_ARUCO_FALLBACK_NOTE = (
    "Marker ArUco sempat tertutup; orientasi menggunakan fallback Pose."
)
_KNEE_FALLBACK_WARNING = "Pergelangan kaki terpotong: pelacakan langkah beralih ke lutut."
_ARUCO_FALLBACK_WARNING = "Marker ArUco tertutup: orientasi sementara beralih ke Pose."


def classify_rotation_direction(
    final_yaw_deg: float,
    neutral_deadzone_deg: float = 5.0,
) -> str:
    """Classify anatomical yaw direction into ``Kiri``, ``Kanan``, or ``Netral``."""
    deadzone = float(neutral_deadzone_deg)
    if not math.isfinite(deadzone) or deadzone < 0.0:
        raise ValueError(
            f"neutral_deadzone_deg must be non-negative and finite, got {neutral_deadzone_deg!r}"
        )

    yaw = float(final_yaw_deg)
    if not math.isfinite(yaw) or abs(yaw) < deadzone or yaw == 0.0:
        return "Netral"
    return "Kiri" if yaw < 0.0 else "Kanan"


def classify_clinical_flag(
    final_yaw_deg: float,
    step_count: int,
    target_steps: int,
    threshold_deg: float = 30.0,
) -> str:
    """Classify FST clinical reference status from completion and final yaw angle."""
    threshold = float(threshold_deg)
    if not math.isfinite(threshold) or threshold <= 0.0:
        raise ValueError(
            f"threshold_deg must be positive and finite, got {threshold_deg!r}"
        )

    if int(target_steps) <= 0 or int(step_count) < int(target_steps):
        return "Tidak Lengkap"

    yaw = float(final_yaw_deg)
    if not math.isfinite(yaw):
        return "Tidak Lengkap"

    return "Deviasi Signifikan" if abs(yaw) >= threshold else "Normal"


class FSTSessionEngine:
    """Orchestrate FST lifecycle states, step detection, and metric aggregation."""

    def __init__(self, config: AppConfig) -> None:
        self._config = config
        self._state: str = "IDLE"
        self._participant_height_cm: float | None = None
        self._sensor_mode: str = "camera_pose"
        self._target_steps: int = int(config.target_steps)
        self._step_sensitivity: str = str(config.step_sensitivity)
        self._lens_profile: str = str(config.lens_profile)

        self._calibration: CalibrationEngine | None = None
        self._baseline: CalibrationBaseline | None = None
        self._step_counter: StepCounter | None = None
        self._summary: TestSummary | None = None

        self._countdown_start_s: float = 0.0
        self._run_start_s: float = 0.0
        self._last_elapsed_s: float = 0.0
        self._last_yaw_deg: float = 0.0
        self._prev_wrapped_yaw: float | None = None
        self._unwrapped_yaw: float = 0.0
        self._last_tilt_deg: float = 0.0
        self._last_sway_cm: float = 0.0
        self._last_scale_t: float = 1.0
        self._last_timeseries_t: float | None = None
        self._target_reached_s: float | None = None
        self._halfway_emitted: bool = False
        self._used_knee_fallback: bool = False
        self._used_aruco_fallback: bool = False

        self._yaw_samples: list[float] = []
        self._yaw_samples_timed: list[tuple[float, float]] = []
        self._tilt_samples: list[float] = []
        self._sway_samples_timed: list[tuple[float, float]] = []
        self._forward_samples_timed: list[tuple[float, float]] = []
        self._timeseries: list[TimeseriesPoint] = []

    @property
    def state(self) -> str:
        """Current lifecycle state: IDLE, PRECHECK, CALIBRATING, READY_COUNTDOWN, RUNNING, or REVIEW."""
        return self._state

    def begin_precheck(
        self,
        participant_height_cm: float,
        sensor_mode: str,
        target_steps: int | None = None,
        *,
        step_sensitivity: str | None = None,
        lens_profile: str | None = None,
    ) -> None:
        """Configure participant parameters and enter the ``PRECHECK`` state."""
        height_cm = float(participant_height_cm)
        if not math.isfinite(height_cm) or height_cm <= 0.0:
            raise ValueError(
                "Tinggi badan peserta harus berupa angka positif yang valid."
            )

        if not isinstance(sensor_mode, str) or not sensor_mode.strip():
            raise ValueError("Mode sensor tidak boleh kosong.")

        resolved_target = self._config.target_steps if target_steps is None else target_steps
        if isinstance(resolved_target, bool) or int(resolved_target) < 1:
            raise ValueError("Target langkah harus minimal 1 langkah.")

        self._reset_session_buffers()
        self._participant_height_cm = height_cm
        self._sensor_mode = sensor_mode.strip()
        self._target_steps = int(resolved_target)
        self._step_sensitivity = (
            str(step_sensitivity).strip().lower()
            if step_sensitivity is not None
            else str(self._config.step_sensitivity)
        )
        self._lens_profile = (
            str(lens_profile).strip().lower()
            if lens_profile is not None
            else str(self._config.lens_profile)
        )
        self._state = "PRECHECK"

    def start_calibration(self, now_s: float) -> None:
        """Transition from ``PRECHECK`` (or restart ``CALIBRATING``) into 3s calibration."""
        if self._state not in ("PRECHECK", "CALIBRATING") or self._participant_height_cm is None:
            raise RuntimeError(
                "Kalibrasi hanya dapat dimulai setelah tahap precheck dikonfigurasi."
            )

        calibration = CalibrationEngine(
            participant_height_cm=self._participant_height_cm,
            duration_s=self._config.calibration_duration_s,
            require_aruco=(self._sensor_mode == "camera_aruco"),
            lens_profile=self._lens_profile,
        )
        calibration.start(now_s)

        self._reset_session_buffers()
        self._calibration = calibration
        self._state = "CALIBRATING"

    def process_frame(
        self,
        pose: PoseFrame | None,
        orientation: OrientationSample | None,
        now_s: float,
        aruco_fallback_used: bool = False,
        *,
        unoffset_aruco: tuple[float, float] | None = None,
        unoffset_pose: tuple[float, float] | None = None,
    ) -> tuple[LiveMetrics, str | None]:
        """Advance calibration, countdown, or active FST tracking and return metrics + cue event."""
        if self._state == "CALIBRATING":
            return self._process_calibrating_frame(
                pose,
                orientation,
                now_s,
                aruco_fallback_used=bool(aruco_fallback_used),
                unoffset_aruco=unoffset_aruco,
                unoffset_pose=unoffset_pose,
            )

        if self._state == "READY_COUNTDOWN":
            return self._process_ready_countdown_frame(now_s)

        if self._state == "RUNNING":
            return self._process_running_frame(
                pose,
                orientation,
                now_s,
                aruco_fallback_used=bool(aruco_fallback_used),
            )

        if self._state == "REVIEW" and self._summary is not None:
            return self._review_live_metrics(), None

        return self._idle_or_precheck_metrics(), None

    def stop_manual(self, now_s: float) -> TestSummary:
        """Stop an active test early, lock metrics, and transition to ``REVIEW``."""
        if self._state == "REVIEW" and self._summary is not None:
            return self._summary

        if self._state != "RUNNING":
            raise RuntimeError(
                "Stop manual hanya dapat dipanggil saat tes sedang berjalan."
            )

        current_s = float(now_s)
        duration_s = (
            max(self._last_elapsed_s, max(0.0, current_s - self._run_start_s))
            if math.isfinite(current_s)
            else self._last_elapsed_s
        )
        summary = self._build_summary(
            completion_status="manual_stop",
            duration_s=duration_s,
            use_cycle_median=False,
        )
        self._summary = summary
        self._state = "REVIEW"
        return summary

    def cancel(self) -> None:
        """Abort any active or reviewed session and reset back to ``IDLE``."""
        self._reset_session_buffers()
        self._participant_height_cm = None
        self._sensor_mode = "camera_pose"
        self._target_steps = int(self._config.target_steps)
        self._step_sensitivity = str(self._config.step_sensitivity)
        self._lens_profile = str(self._config.lens_profile)
        self._state = "IDLE"

    def get_summary(self) -> TestSummary | None:
        """Return the locked ``TestSummary`` once in ``REVIEW``, or ``None``."""
        return self._summary

    def get_calibration_baseline(self) -> CalibrationBaseline | None:
        """Return the finalized ``CalibrationBaseline`` if calibrated, else ``None``."""
        return self._baseline

    def _reset_session_buffers(self) -> None:
        self._calibration = None
        self._baseline = None
        self._step_counter = None
        self._summary = None
        self._countdown_start_s = 0.0
        self._run_start_s = 0.0
        self._last_elapsed_s = 0.0
        self._last_yaw_deg = 0.0
        self._prev_wrapped_yaw = None
        self._unwrapped_yaw = 0.0
        self._last_tilt_deg = 0.0
        self._last_sway_cm = 0.0
        self._last_scale_t = 1.0
        self._last_timeseries_t = None
        self._target_reached_s = None
        self._halfway_emitted = False
        self._used_knee_fallback = False
        self._used_aruco_fallback = False
        self._yaw_samples.clear()
        self._yaw_samples_timed.clear()
        self._tilt_samples.clear()
        self._sway_samples_timed.clear()
        self._forward_samples_timed.clear()
        self._timeseries.clear()

    def _process_calibrating_frame(
        self,
        pose: PoseFrame | None,
        orientation: OrientationSample | None,
        now_s: float,
        *,
        aruco_fallback_used: bool,
        unoffset_aruco: tuple[float, float] | None,
        unoffset_pose: tuple[float, float] | None,
    ) -> tuple[LiveMetrics, str | None]:
        assert self._calibration is not None
        aruco_valid = (
            self._sensor_mode == "camera_aruco"
            and not aruco_fallback_used
            and (orientation is not None or unoffset_aruco is not None)
        )
        cal_orientation = orientation
        if aruco_valid and unoffset_aruco is not None:
            cal_orientation = OrientationSample(
                timestamp_s=float(now_s),
                yaw_deg=unoffset_aruco[0],
                tilt_deg=unoffset_aruco[1],
                confidence=orientation.confidence if orientation is not None else 1.0,
                source="camera_aruco",
            )

        done, remaining_s = self._calibration.add_sample(
            pose,
            cal_orientation,
            now_s,
            pose_raw_angles=unoffset_pose,
            aruco_valid=aruco_valid,
        )

        if not done:
            yaw_deg, tilt_deg = _extract_finite_orientation(orientation)
            return (
                self._make_live_metrics(
                    state="CALIBRATING",
                    step_count=0,
                    elapsed_s=0.0,
                    calibration_remaining_s=remaining_s,
                    yaw_deg=yaw_deg if yaw_deg is not None else 0.0,
                    tilt_deg=tilt_deg if tilt_deg is not None else 0.0,
                    sway_cm=0.0,
                    fallback_active=False,
                    quality_warnings=(),
                ),
                None,
            )

        try:
            baseline = self._calibration.finalize()
        except ValueError:
            self._calibration = None
            self._baseline = None
            self._step_counter = None
            self._state = "PRECHECK"
            return self._idle_or_precheck_metrics(), "calibration_failed"

        current_s = float(now_s)
        safe_now = current_s if math.isfinite(current_s) else 0.0
        self._baseline = baseline
        self._step_counter = StepCounter(baseline, sensitivity=self._step_sensitivity)
        self._calibration = None

        countdown_dur = float(self._config.start_countdown_duration_s)
        if countdown_dur > _TIME_EPSILON_S:
            self._countdown_start_s = safe_now
            self._last_elapsed_s = 0.0
            self._state = "READY_COUNTDOWN"
            return (
                self._make_live_metrics(
                    state="READY_COUNTDOWN",
                    step_count=0,
                    elapsed_s=0.0,
                    calibration_remaining_s=countdown_dur,
                    yaw_deg=0.0,
                    tilt_deg=0.0,
                    sway_cm=0.0,
                    fallback_active=False,
                    quality_warnings=(),
                ),
                "calibration_done",
            )

        self._run_start_s = safe_now
        self._last_elapsed_s = 0.0
        self._state = "RUNNING"
        return (
            self._make_live_metrics(
                state="RUNNING",
                step_count=0,
                elapsed_s=0.0,
                calibration_remaining_s=0.0,
                yaw_deg=0.0,
                tilt_deg=0.0,
                sway_cm=0.0,
                fallback_active=False,
                quality_warnings=(),
            ),
            "calibration_done",
        )

    def _process_ready_countdown_frame(self, now_s: float) -> tuple[LiveMetrics, str | None]:
        current_s = float(now_s)
        safe_now = current_s if math.isfinite(current_s) else self._countdown_start_s
        elapsed_cd = max(0.0, safe_now - self._countdown_start_s)
        remaining = max(0.0, float(self._config.start_countdown_duration_s) - elapsed_cd)

        if remaining <= _TIME_EPSILON_S:
            self._run_start_s = safe_now
            self._last_elapsed_s = 0.0
            self._state = "RUNNING"
            return (
                self._make_live_metrics(
                    state="RUNNING",
                    step_count=0,
                    elapsed_s=0.0,
                    calibration_remaining_s=0.0,
                    yaw_deg=0.0,
                    tilt_deg=0.0,
                    sway_cm=0.0,
                    fallback_active=False,
                    quality_warnings=(),
                ),
                "running_started",
            )

        return (
            self._make_live_metrics(
                state="READY_COUNTDOWN",
                step_count=0,
                elapsed_s=0.0,
                calibration_remaining_s=remaining,
                yaw_deg=0.0,
                tilt_deg=0.0,
                sway_cm=0.0,
                fallback_active=False,
                quality_warnings=(),
            ),
            None,
        )

    def _process_running_frame(
        self,
        pose: PoseFrame | None,
        orientation: OrientationSample | None,
        now_s: float,
        *,
        aruco_fallback_used: bool,
    ) -> tuple[LiveMetrics, str | None]:
        assert self._baseline is not None and self._step_counter is not None

        current_s = float(now_s)
        if math.isfinite(current_s):
            elapsed_s = max(self._last_elapsed_s, max(0.0, current_s - self._run_start_s))
            self._last_elapsed_s = elapsed_s
        else:
            elapsed_s = self._last_elapsed_s

        step_count = self._step_counter.update(pose, current_s)
        if self._step_counter.used_knee_fallback:
            self._used_knee_fallback = True
        if aruco_fallback_used:
            self._used_aruco_fallback = True

        raw_yaw, tilt_deg = _extract_finite_orientation(orientation)
        if raw_yaw is not None:
            if self._prev_wrapped_yaw is None:
                unwrapped = raw_yaw
            else:
                unwrapped = self._unwrapped_yaw + wrap_angle_deg(raw_yaw - self._prev_wrapped_yaw)
            self._prev_wrapped_yaw = raw_yaw
            self._unwrapped_yaw = unwrapped
            self._yaw_samples.append(unwrapped)
            self._yaw_samples_timed.append((elapsed_s, unwrapped))
            self._last_yaw_deg = unwrapped

        if tilt_deg is not None:
            self._tilt_samples.append(tilt_deg)
            self._last_tilt_deg = tilt_deg

        scale_t = _extract_scale_ratio(pose, self._baseline)
        if scale_t is not None:
            self._last_scale_t = scale_t

        sway_cm = _extract_lateral_sway_cm(pose, self._baseline, self._last_scale_t)
        if sway_cm is not None:
            self._sway_samples_timed.append((elapsed_s, sway_cm))
            self._last_sway_cm = sway_cm

        forward_shift_cm = _extract_forward_shift_cm(pose, self._baseline)
        if forward_shift_cm is not None:
            self._forward_samples_timed.append((elapsed_s, forward_shift_cm))

        if (
            self._last_timeseries_t is None
            or (elapsed_s - self._last_timeseries_t) >= (_TIMESERIES_INTERVAL_S - _TIME_EPSILON_S)
        ):
            self._timeseries.append(
                TimeseriesPoint(
                    t=_clean_zero(elapsed_s),
                    yaw=_clean_zero(self._last_yaw_deg),
                    tilt=_clean_zero(self._last_tilt_deg),
                    sway_cm=_clean_zero(self._last_sway_cm),
                    steps=step_count,
                )
            )
            self._last_timeseries_t = elapsed_s

        warnings = self._build_live_warnings(aruco_fallback_used=aruco_fallback_used)
        fallback_active = self._used_knee_fallback or aruco_fallback_used

        if step_count >= self._target_steps:
            if self._target_reached_s is None:
                self._target_reached_s = elapsed_s
            landed = not self._step_counter.is_any_foot_up
            timed_out = (elapsed_s - self._target_reached_s) >= (_LANDING_TIMEOUT_S - _TIME_EPSILON_S)
            if landed or timed_out:
                summary = self._build_summary(
                    completion_status="completed",
                    duration_s=elapsed_s,
                    use_cycle_median=True,
                )
                end_pt = TimeseriesPoint(
                    t=_clean_zero(elapsed_s),
                    yaw=_clean_zero(summary.final_yaw_deg),
                    tilt=_clean_zero(self._last_tilt_deg),
                    sway_cm=_clean_zero(summary.est_lateral_shift_cm),
                    steps=step_count,
                )
                if (
                    self._timeseries
                    and (elapsed_s - self._timeseries[-1].t) < (_TIMESERIES_INTERVAL_S - _TIME_EPSILON_S)
                ):
                    self._timeseries[-1] = end_pt
                else:
                    self._timeseries.append(end_pt)
                summary = TestSummary(
                    sensor_mode=summary.sensor_mode,
                    completion_status=summary.completion_status,
                    target_steps=summary.target_steps,
                    step_count=summary.step_count,
                    duration_s=summary.duration_s,
                    cadence_spm=summary.cadence_spm,
                    final_yaw_deg=summary.final_yaw_deg,
                    max_abs_yaw_deg=summary.max_abs_yaw_deg,
                    rotation_direction=summary.rotation_direction,
                    clinical_flag=summary.clinical_flag,
                    mean_tilt_deg=summary.mean_tilt_deg,
                    mean_abs_tilt_deg=summary.mean_abs_tilt_deg,
                    max_abs_tilt_deg=summary.max_abs_tilt_deg,
                    sway_range_cm=summary.sway_range_cm,
                    sway_rms_cm=summary.sway_rms_cm,
                    est_lateral_shift_cm=summary.est_lateral_shift_cm,
                    est_forward_shift_cm=summary.est_forward_shift_cm,
                    quality_notes=summary.quality_notes,
                    timeseries=tuple(self._timeseries),
                )
                self._summary = summary
                self._state = "REVIEW"
                return self._review_live_metrics(), "completed"

        event: str | None = None
        if (
            self._target_steps >= _HALFWAY_MIN_TARGET_STEPS
            and not self._halfway_emitted
            and step_count >= (self._target_steps // 2)
        ):
            self._halfway_emitted = True
            event = "halfway"

        return (
            self._make_live_metrics(
                state="RUNNING",
                step_count=step_count,
                elapsed_s=elapsed_s,
                calibration_remaining_s=0.0,
                yaw_deg=self._last_yaw_deg,
                tilt_deg=self._last_tilt_deg,
                sway_cm=self._last_sway_cm,
                fallback_active=fallback_active,
                quality_warnings=warnings,
            ),
            event,
        )

    def _build_summary(
        self,
        *,
        completion_status: str,
        duration_s: float,
        use_cycle_median: bool = False,
    ) -> TestSummary:
        safe_duration = _clean_zero(max(0.0, duration_s))
        step_count = self._step_counter.step_count if self._step_counter is not None else 0
        cadence_spm = (
            (step_count / safe_duration) * 60.0
            if safe_duration > 0.0 and step_count > 0
            else 0.0
        )

        win_start_el = 0.0
        if use_cycle_median and self._step_counter is not None:
            win_abs = self._step_counter.cycle_window_start_s
            if win_abs is not None:
                win_start_el = max(0.0, win_abs - self._run_start_s)

        if use_cycle_median:
            final_yaw_deg = _window_median(self._yaw_samples_timed, win_start_el)
            est_lateral_shift_cm = _window_median(self._sway_samples_timed, win_start_el)
            est_forward_shift_cm = _window_median(self._forward_samples_timed, win_start_el)
        else:
            final_yaw_deg = self._yaw_samples[-1] if self._yaw_samples else 0.0
            est_lateral_shift_cm = (
                self._sway_samples_timed[-1][1] if self._sway_samples_timed else 0.0
            )
            est_forward_shift_cm = (
                self._forward_samples_timed[-1][1] if self._forward_samples_timed else 0.0
            )

        max_abs_yaw_deg = max((abs(v) for v in self._yaw_samples), default=0.0)
        rotation_direction = classify_rotation_direction(
            final_yaw_deg,
            self._config.yaw_neutral_deadzone_deg,
        )
        clinical_flag = classify_clinical_flag(
            final_yaw_deg,
            step_count,
            self._target_steps,
            self._config.yaw_clinical_threshold_deg,
        )

        if self._tilt_samples:
            tilt_count = len(self._tilt_samples)
            mean_tilt_deg = sum(self._tilt_samples) / tilt_count
            mean_abs_tilt_deg = sum(abs(v) for v in self._tilt_samples) / tilt_count
            max_abs_tilt_deg = max(abs(v) for v in self._tilt_samples)
        else:
            mean_tilt_deg = 0.0
            mean_abs_tilt_deg = 0.0
            max_abs_tilt_deg = 0.0

        sway_range_cm, sway_rms_cm = _compute_detrended_sway(self._sway_samples_timed)

        notes: list[str] = []
        if self._used_knee_fallback:
            notes.append(_KNEE_FALLBACK_NOTE)
        if self._used_aruco_fallback:
            notes.append(_ARUCO_FALLBACK_NOTE)

        return TestSummary(
            sensor_mode=self._sensor_mode,
            completion_status=completion_status,
            target_steps=self._target_steps,
            step_count=step_count,
            duration_s=safe_duration,
            cadence_spm=_clean_zero(cadence_spm),
            final_yaw_deg=_clean_zero(final_yaw_deg),
            max_abs_yaw_deg=_clean_zero(max_abs_yaw_deg),
            rotation_direction=rotation_direction,
            clinical_flag=clinical_flag,
            mean_tilt_deg=_clean_zero(mean_tilt_deg),
            mean_abs_tilt_deg=_clean_zero(mean_abs_tilt_deg),
            max_abs_tilt_deg=_clean_zero(max_abs_tilt_deg),
            sway_range_cm=_clean_zero(sway_range_cm),
            sway_rms_cm=_clean_zero(sway_rms_cm),
            est_lateral_shift_cm=_clean_zero(est_lateral_shift_cm),
            est_forward_shift_cm=_clean_zero(est_forward_shift_cm),
            quality_notes="; ".join(notes),
            timeseries=tuple(self._timeseries),
        )

    def _build_live_warnings(self, *, aruco_fallback_used: bool) -> tuple[str, ...]:
        warnings: list[str] = []
        if self._used_knee_fallback:
            warnings.append(_KNEE_FALLBACK_WARNING)
        if aruco_fallback_used:
            warnings.append(_ARUCO_FALLBACK_WARNING)
        return tuple(warnings)

    def _idle_or_precheck_metrics(self) -> LiveMetrics:
        return self._make_live_metrics(
            state=self._state,
            step_count=0,
            elapsed_s=0.0,
            calibration_remaining_s=0.0,
            yaw_deg=0.0,
            tilt_deg=0.0,
            sway_cm=0.0,
            fallback_active=False,
            quality_warnings=(),
        )

    def _review_live_metrics(self) -> LiveMetrics:
        assert self._summary is not None
        warnings = self._build_live_warnings(
            aruco_fallback_used=self._used_aruco_fallback
        )
        return self._make_live_metrics(
            state="REVIEW",
            step_count=self._summary.step_count,
            elapsed_s=self._summary.duration_s,
            calibration_remaining_s=0.0,
            yaw_deg=self._summary.final_yaw_deg,
            tilt_deg=self._last_tilt_deg,
            sway_cm=self._summary.est_lateral_shift_cm,
            fallback_active=self._used_knee_fallback or self._used_aruco_fallback,
            quality_warnings=warnings,
        )

    def _make_live_metrics(
        self,
        *,
        state: str,
        step_count: int,
        elapsed_s: float,
        calibration_remaining_s: float,
        yaw_deg: float,
        tilt_deg: float,
        sway_cm: float,
        fallback_active: bool,
        quality_warnings: tuple[str, ...],
    ) -> LiveMetrics:
        clean_yaw = _clean_zero(yaw_deg)
        return LiveMetrics(
            state=state,
            step_count=step_count,
            target_steps=self._target_steps,
            elapsed_s=_clean_zero(elapsed_s),
            calibration_remaining_s=_clean_zero(calibration_remaining_s),
            yaw_deg=clean_yaw,
            tilt_deg=_clean_zero(tilt_deg),
            sway_cm=_clean_zero(sway_cm),
            rotation_direction=classify_rotation_direction(
                clean_yaw,
                self._config.yaw_neutral_deadzone_deg,
            ),
            fallback_active=fallback_active,
            quality_warnings=quality_warnings,
        )


def _clean_zero(value: float) -> float:
    return 0.0 if value == 0.0 else float(value)


def _window_median(samples: list[tuple[float, float]], start_t: float) -> float:
    if not samples:
        return 0.0
    window_vals = [val for t, val in samples if t >= start_t - _TIME_EPSILON_S]
    if not window_vals:
        return samples[-1][1]
    return float(statistics.median(window_vals))


def _compute_detrended_sway(samples: list[tuple[float, float]]) -> tuple[float, float]:
    n = len(samples)
    if n == 0:
        return 0.0, 0.0
    if n == 1:
        return 0.0, 0.0

    t_mean = sum(t for t, _ in samples) / n
    y_mean = sum(y for _, y in samples) / n
    denom = sum((t - t_mean) ** 2 for t, _ in samples)
    if denom > 1e-12:
        slope = sum((t - t_mean) * (y - y_mean) for t, y in samples) / denom
        intercept = y_mean - slope * t_mean
        residuals = [y - (intercept + slope * t) for t, y in samples]
    else:
        residuals = [y - y_mean for _, y in samples]

    sway_range = max(residuals) - min(residuals)
    sway_rms = math.sqrt(sum(r * r for r in residuals) / n)
    return sway_range, sway_rms


def _extract_finite_orientation(
    orientation: OrientationSample | None,
) -> tuple[float | None, float | None]:
    if orientation is None:
        return None, None
    yaw = float(orientation.yaw_deg)
    tilt = float(orientation.tilt_deg)
    return (
        yaw if math.isfinite(yaw) else None,
        tilt if math.isfinite(tilt) else None,
    )


def _valid_landmark(
    pose: PoseFrame,
    key: str,
    min_visibility: float,
    *,
    require_in_y: bool = False,
) -> Landmark2D | None:
    lm = pose.landmarks.get(key)
    if lm is None:
        return None
    if not (math.isfinite(lm.x) and math.isfinite(lm.y) and math.isfinite(lm.visibility)):
        return None
    if lm.visibility < min_visibility:
        return None
    if not (0.0 <= lm.x <= 1.0):
        return None
    if require_in_y and not (0.0 <= lm.y <= 1.0):
        return None
    return lm


def _extract_scale_ratio(
    pose: PoseFrame | None,
    baseline: CalibrationBaseline,
) -> float | None:
    if pose is None or not math.isfinite(baseline.torso_px) or baseline.torso_px <= 0.0:
        return None
    height = float(pose.frame_height)
    if not math.isfinite(height) or height <= 0.0:
        return None
    ls = _valid_landmark(pose, "left_shoulder", _SHOULDER_MIN_VISIBILITY, require_in_y=True)
    rs = _valid_landmark(pose, "right_shoulder", _SHOULDER_MIN_VISIBILITY, require_in_y=True)
    lh = _valid_landmark(pose, "left_hip", _HIP_MIN_VISIBILITY, require_in_y=True)
    rh = _valid_landmark(pose, "right_hip", _HIP_MIN_VISIBILITY, require_in_y=True)
    if ls is None or rs is None or lh is None or rh is None:
        return None
    current_torso_px = (0.5 * (lh.y + rh.y) - 0.5 * (ls.y + rs.y)) * height
    if not math.isfinite(current_torso_px) or current_torso_px <= 0.0:
        return None
    ratio = current_torso_px / baseline.torso_px
    return max(_SCALE_FACTOR_MIN, min(_SCALE_FACTOR_MAX, ratio))


def _extract_lateral_sway_cm(
    pose: PoseFrame | None,
    baseline: CalibrationBaseline,
    scale_t: float = 1.0,
) -> float | None:
    if pose is None:
        return None
    width = float(pose.frame_width)
    if not math.isfinite(width) or width <= 0.0:
        return None

    left_hip = _valid_landmark(pose, "left_hip", _HIP_MIN_VISIBILITY)
    right_hip = _valid_landmark(pose, "right_hip", _HIP_MIN_VISIBILITY)
    if left_hip is None or right_hip is None:
        return None

    hip_center_x_px = 0.5 * (left_hip.x + right_hip.x) * width
    cx = (
        float(baseline.optical_center_x_px)
        if baseline.optical_center_x_px is not None
        else 0.5 * width
    )
    safe_scale = max(_SCALE_FACTOR_MIN, min(_SCALE_FACTOR_MAX, float(scale_t)))
    x0 = (cx - baseline.baseline_hip_center_x) * baseline.cm_per_px
    xt = (cx - hip_center_x_px) * (baseline.cm_per_px / safe_scale)
    sway_cm = xt - x0
    return sway_cm if math.isfinite(sway_cm) else None


def _extract_forward_shift_cm(
    pose: PoseFrame | None,
    baseline: CalibrationBaseline,
) -> float | None:
    if pose is None:
        return None
    height = float(pose.frame_height)
    if not math.isfinite(height) or height <= 0.0:
        return None

    left_shoulder = _valid_landmark(
        pose, "left_shoulder", _SHOULDER_MIN_VISIBILITY, require_in_y=True
    )
    right_shoulder = _valid_landmark(
        pose, "right_shoulder", _SHOULDER_MIN_VISIBILITY, require_in_y=True
    )
    left_hip = _valid_landmark(pose, "left_hip", _HIP_MIN_VISIBILITY, require_in_y=True)
    right_hip = _valid_landmark(pose, "right_hip", _HIP_MIN_VISIBILITY, require_in_y=True)
    if (
        left_shoulder is None
        or right_shoulder is None
        or left_hip is None
        or right_hip is None
    ):
        return None

    mid_shoulder_y = 0.5 * (left_shoulder.y + right_shoulder.y)
    mid_hip_y = 0.5 * (left_hip.y + right_hip.y)
    current_torso_px = (mid_hip_y - mid_shoulder_y) * height
    if not math.isfinite(current_torso_px) or current_torso_px <= 0.0:
        return None

    ratio = baseline.torso_px / current_torso_px
    clamped_ratio = max(_FORWARD_RATIO_MIN, min(_FORWARD_RATIO_MAX, ratio))
    shift_cm = float(baseline.baseline_distance_cm) * (1.0 - clamped_ratio)
    return shift_cm if math.isfinite(shift_cm) else None
