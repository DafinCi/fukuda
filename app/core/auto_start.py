"""Pure state machine for optional hands-free Auto-Start Calibration."""

import math

from app.models.domain import AutoStartStatus, Landmark2D, PoseFrame

_LANDMARK_MIN_VISIBILITY = 0.45
_MIN_BODY_SPAN_NORM = 0.25
_TIME_EPSILON_S = 1e-9


def _is_valid(lm: Landmark2D | None, min_vis: float = _LANDMARK_MIN_VISIBILITY) -> bool:
    if lm is None:
        return False
    return (
        math.isfinite(lm.x)
        and math.isfinite(lm.y)
        and math.isfinite(lm.visibility)
        and lm.visibility >= min_vis
    )


def _isotropic_disp(
    cx: float,
    cy: float,
    ref_x: float,
    ref_y: float,
    ref_span: float,
    pose: PoseFrame | None,
) -> float:
    w = float(pose.frame_width) if (pose is not None and pose.frame_width > 0) else 1.0
    h = float(pose.frame_height) if (pose is not None and pose.frame_height > 0) else 1.0
    return math.hypot((cx - ref_x) * w, (cy - ref_y) * h) / max(1.0, ref_span * h)


def _extract_torso_geometry(pose: PoseFrame | None) -> tuple[float, float, float] | None:
    """Return ``(torso_cx, torso_cy, body_span_norm)`` in normalized frame coords."""
    if pose is None:
        return None
    ls = pose.landmarks.get("left_shoulder")
    rs = pose.landmarks.get("right_shoulder")
    lh = pose.landmarks.get("left_hip")
    rh = pose.landmarks.get("right_hip")
    if not (_is_valid(ls) and _is_valid(rs) and _is_valid(lh) and _is_valid(rh)):
        return None
    assert ls is not None and rs is not None and lh is not None and rh is not None

    mid_shoulder_y = 0.5 * (ls.y + rs.y)
    mid_hip_y = 0.5 * (lh.y + rh.y)
    torso_cx = 0.25 * (ls.x + rs.x + lh.x + rh.x)
    torso_cy = 0.5 * (mid_shoulder_y + mid_hip_y)
    torso_span = abs(mid_hip_y - mid_shoulder_y)

    la = pose.landmarks.get("left_ankle")
    ra = pose.landmarks.get("right_ankle")
    top_candidates = [
        lm.y
        for key in ("nose", "left_ear", "right_ear")
        if _is_valid(lm := pose.landmarks.get(key)) and lm is not None
    ]
    top_y = min(top_candidates) if top_candidates else mid_shoulder_y

    if _is_valid(la) and _is_valid(ra):
        assert la is not None and ra is not None
        mid_ankle_y = 0.5 * (la.y + ra.y)
        raw_span = abs(mid_ankle_y - top_y)
    else:
        raw_span = 3.0 * torso_span

    body_span = max(_MIN_BODY_SPAN_NORM, raw_span)
    return torso_cx, torso_cy, body_span


class AutoStartTracker:
    """Evaluate readiness dwell + torso stillness to trigger calibration automatically."""

    def __init__(
        self,
        hold_duration_s: float = 3.0,
        step_out_duration_s: float = 1.0,
        stillness_ratio: float = 0.04,
        settle_duration_s: float = 0.4,
    ) -> None:
        hold = float(hold_duration_s)
        step_out = float(step_out_duration_s)
        ratio = float(stillness_ratio)
        settle = float(settle_duration_s)
        if not math.isfinite(hold) or hold <= 0.0:
            raise ValueError(
                f"hold_duration_s must be positive and finite, got {hold_duration_s!r}"
            )
        if not math.isfinite(step_out) or step_out <= 0.0:
            raise ValueError(
                f"step_out_duration_s must be positive and finite, got {step_out_duration_s!r}"
            )
        if not math.isfinite(ratio) or ratio <= 0.0:
            raise ValueError(
                f"stillness_ratio must be positive and finite, got {stillness_ratio!r}"
            )
        if not math.isfinite(settle) or settle < 0.0:
            raise ValueError(
                f"settle_duration_s must be non-negative and finite, got {settle_duration_s!r}"
            )

        self.hold_duration_s = hold
        self.step_out_duration_s = step_out
        self.stillness_ratio = ratio
        self.settle_duration_s = settle

        self._enabled = False
        self._paused = False
        self._state = "DISABLED"
        self._disarm_reason = ""
        self._settle_start_s: float | None = None
        self._settle_x: float | None = None
        self._settle_y: float | None = None
        self._settle_span: float | None = None
        self._countdown_start_s: float | None = None
        self._anchor_x: float | None = None
        self._anchor_y: float | None = None
        self._anchor_span: float | None = None
        self._last_beep_sec: int | None = None
        self._step_out_start_s: float | None = None

    @property
    def enabled(self) -> bool:
        """Whether automatic start mode is active."""
        return self._enabled

    @property
    def state(self) -> str:
        """Current tracker state: DISABLED, ARMED, COUNTDOWN, DISARMED, or TRIGGERED."""
        return self._state

    def _clear_countdown(self) -> None:
        self._settle_start_s = None
        self._settle_x = None
        self._settle_y = None
        self._settle_span = None
        self._countdown_start_s = None
        self._anchor_x = None
        self._anchor_y = None
        self._anchor_span = None
        self._last_beep_sec = None

    def set_paused(self, paused: bool) -> None:
        """Pause or resume auto-start evaluation without erasing DISARMED state/reason."""
        target = bool(paused)
        self._paused = target
        if target:
            self._clear_countdown()
            self._step_out_start_s = None
            if self._enabled and self._state in ("COUNTDOWN", "TRIGGERED"):
                self._state = "ARMED"

    def set_enabled(self, enabled: bool) -> None:
        """Enable or disable auto-start mode while preserving an existing disarm when re-sent."""
        target = bool(enabled)
        if not target:
            self._enabled = False
            self._state = "DISABLED"
            self._disarm_reason = ""
            self._step_out_start_s = None
            self._clear_countdown()
            return

        if self._enabled:
            return

        self._enabled = True
        self._state = "ARMED"
        self._disarm_reason = ""
        self._step_out_start_s = None
        self._clear_countdown()

    def disarm(self, reason: str = "") -> None:
        """Pause automatic triggering until explicit rearm or step-out recovery."""
        self._clear_countdown()
        self._step_out_start_s = None
        self._disarm_reason = reason.strip()
        if self._enabled:
            self._state = "DISARMED"

    def rearm(self) -> None:
        """Explicitly re-arm automatic triggering if auto-start mode is enabled."""
        self._clear_countdown()
        self._step_out_start_s = None
        self._disarm_reason = ""
        if self._enabled:
            self._state = "ARMED"

    def reset_countdown(self) -> None:
        """Reset countdown/triggered state back to ARMED while strictly preserving DISARMED."""
        self._clear_countdown()
        if self._enabled and self._state in ("COUNTDOWN", "TRIGGERED"):
            self._state = "ARMED"

    def _mode_label(self) -> str:
        return "auto" if self._enabled else "manual"

    def update(
        self,
        precheck_ready: bool,
        pose: PoseFrame | None,
        now_s: float,
    ) -> tuple[AutoStartStatus, int | None, bool]:
        """Advance auto-start tracker for one frame and emit status, beep sec, and trigger."""
        if not self._enabled:
            return (
                AutoStartStatus(
                    mode="manual",
                    state="DISABLED",
                    remaining_s=0.0,
                    countdown_sec=None,
                    is_still=True,
                    step_out_remaining_s=0.0,
                    message="Mode mulai manual aktif.",
                ),
                None,
                False,
            )

        now = float(now_s)
        if not math.isfinite(now):
            return (
                AutoStartStatus(
                    mode="auto",
                    state=self._state,
                    remaining_s=self.hold_duration_s if self._state == "ARMED" else 0.0,
                    countdown_sec=None,
                    is_still=True,
                    step_out_remaining_s=0.0,
                    message="Menunggu stempel waktu frame yang valid.",
                ),
                None,
                False,
            )

        if self._state == "TRIGGERED":
            return (
                AutoStartStatus(
                    mode="auto",
                    state="TRIGGERED",
                    remaining_s=0.0,
                    countdown_sec=None,
                    is_still=True,
                    step_out_remaining_s=0.0,
                    message="Memulai kalibrasi otomatis...",
                ),
                None,
                False,
            )

        if self._paused:
            if self._state == "DISARMED":
                reason_prefix = f"{self._disarm_reason}. " if self._disarm_reason else ""
                return (
                    AutoStartStatus(
                        mode="auto",
                        state="DISARMED",
                        remaining_s=0.0,
                        countdown_sec=None,
                        is_still=True,
                        step_out_remaining_s=self.step_out_duration_s,
                        message=(
                            f"{reason_prefix}Auto-start dijeda. Melangkah keluar frame ≥1 detik "
                            "atau klik 'Aktifkan Auto-Start Lagi'."
                        ),
                    ),
                    None,
                    False,
                )
            return (
                AutoStartStatus(
                    mode="auto",
                    state="ARMED",
                    remaining_s=self.hold_duration_s,
                    countdown_sec=None,
                    is_still=True,
                    step_out_remaining_s=0.0,
                    message="Auto-start dijeda sementara.",
                ),
                None,
                False,
            )

        if self._state == "DISARMED":
            geometry = _extract_torso_geometry(pose)
            stepped_out = (not precheck_ready) and (
                (geometry is None) or not (0.15 <= geometry[0] <= 0.85)
            )
            if stepped_out:
                if self._step_out_start_s is None:
                    self._step_out_start_s = now
                absent_s = max(0.0, now - self._step_out_start_s)
                if absent_s >= self.step_out_duration_s - _TIME_EPSILON_S:
                    self.rearm()
                    return (
                        AutoStartStatus(
                            mode="auto",
                            state="ARMED",
                            remaining_s=self.hold_duration_s,
                            countdown_sec=None,
                            is_still=True,
                            step_out_remaining_s=0.0,
                            message="Auto-start aktif kembali. Silakan berdiri tegak di depan kamera.",
                        ),
                        None,
                        False,
                    )
                step_out_rem = max(0.0, self.step_out_duration_s - absent_s)
                return (
                    AutoStartStatus(
                        mode="auto",
                        state="DISARMED",
                        remaining_s=0.0,
                        countdown_sec=None,
                        is_still=True,
                        step_out_remaining_s=step_out_rem,
                        message=(
                            f"Tetap di luar frame {step_out_rem:.1f} dtk lagi "
                            "untuk mengaktifkan ulang auto-start..."
                        ),
                    ),
                    None,
                    False,
                )

            self._step_out_start_s = None
            reason_prefix = f"{self._disarm_reason}. " if self._disarm_reason else ""
            return (
                AutoStartStatus(
                    mode="auto",
                    state="DISARMED",
                    remaining_s=0.0,
                    countdown_sec=None,
                    is_still=True,
                    step_out_remaining_s=self.step_out_duration_s,
                    message=(
                        f"{reason_prefix}Auto-start dijeda. Melangkah keluar frame ≥1 detik "
                        "atau klik 'Aktifkan Auto-Start Lagi'."
                    ),
                ),
                None,
                False,
            )

        geometry = _extract_torso_geometry(pose)
        if not precheck_ready or geometry is None:
            self._clear_countdown()
            self._state = "ARMED"
            return (
                AutoStartStatus(
                    mode="auto",
                    state="ARMED",
                    remaining_s=self.hold_duration_s,
                    countdown_sec=None,
                    is_still=True,
                    step_out_remaining_s=0.0,
                    message="Menunggu seluruh indikator pra-tes hijau dan stabil.",
                ),
                None,
                False,
            )

        cx, cy, body_span = geometry
        if self._state == "ARMED" or self._countdown_start_s is None:
            if self.settle_duration_s > _TIME_EPSILON_S:
                if self._settle_start_s is None:
                    self._settle_start_s = now
                    self._settle_x = cx
                    self._settle_y = cy
                    self._settle_span = body_span
                    return (
                        AutoStartStatus(
                            mode="auto",
                            state="ARMED",
                            remaining_s=self.hold_duration_s,
                            countdown_sec=None,
                            is_still=True,
                            step_out_remaining_s=0.0,
                            message="Posisi terdeteksi. Berdiri diam sebentar untuk mulai hitung mundur...",
                        ),
                        None,
                        False,
                    )

                assert self._settle_x is not None and self._settle_y is not None
                settle_ref_span = max(_MIN_BODY_SPAN_NORM, self._settle_span or body_span)
                settle_disp = _isotropic_disp(
                    cx, cy, self._settle_x, self._settle_y, settle_ref_span, pose
                )
                if settle_disp > self.stillness_ratio:
                    self._settle_start_s = now
                    self._settle_x = cx
                    self._settle_y = cy
                    self._settle_span = body_span
                    return (
                        AutoStartStatus(
                            mode="auto",
                            state="ARMED",
                            remaining_s=self.hold_duration_s,
                            countdown_sec=None,
                            is_still=False,
                            step_out_remaining_s=0.0,
                            message="Terdeteksi gerakan. Berdiri diam stabil untuk mulai otomatis.",
                        ),
                        None,
                        False,
                    )

                if (now - self._settle_start_s) < self.settle_duration_s - _TIME_EPSILON_S:
                    return (
                        AutoStartStatus(
                            mode="auto",
                            state="ARMED",
                            remaining_s=self.hold_duration_s,
                            countdown_sec=None,
                            is_still=True,
                            step_out_remaining_s=0.0,
                            message="Posisi terdeteksi. Berdiri diam sebentar untuk mulai hitung mundur...",
                        ),
                        None,
                        False,
                    )

            self._state = "COUNTDOWN"
            self._countdown_start_s = now
            self._anchor_x = cx
            self._anchor_y = cy
            self._anchor_span = body_span
            self._last_beep_sec = None

        assert self._anchor_x is not None and self._anchor_y is not None
        ref_span = max(_MIN_BODY_SPAN_NORM, self._anchor_span or body_span)
        norm_disp = _isotropic_disp(cx, cy, self._anchor_x, self._anchor_y, ref_span, pose)
        if norm_disp > self.stillness_ratio:
            self._clear_countdown()
            self._state = "ARMED"
            return (
                AutoStartStatus(
                    mode="auto",
                    state="ARMED",
                    remaining_s=self.hold_duration_s,
                    countdown_sec=None,
                    is_still=False,
                    step_out_remaining_s=0.0,
                    message="Terdeteksi gerakan. Berdiri diam stabil untuk mulai otomatis.",
                ),
                None,
                False,
            )

        elapsed = max(0.0, now - self._countdown_start_s)
        remaining = max(0.0, self.hold_duration_s - elapsed)
        if remaining <= _TIME_EPSILON_S:
            self._clear_countdown()
            self._state = "TRIGGERED"
            return (
                AutoStartStatus(
                    mode="auto",
                    state="TRIGGERED",
                    remaining_s=0.0,
                    countdown_sec=None,
                    is_still=True,
                    step_out_remaining_s=0.0,
                    message="Memulai kalibrasi otomatis...",
                ),
                None,
                True,
            )

        countdown_sec = max(1, math.ceil(max(0.0, remaining - _TIME_EPSILON_S)))
        beep_tick: int | None = None
        if countdown_sec != self._last_beep_sec:
            self._last_beep_sec = countdown_sec
            beep_tick = countdown_sec

        return (
            AutoStartStatus(
                mode="auto",
                state="COUNTDOWN",
                remaining_s=remaining,
                countdown_sec=countdown_sec,
                is_still=True,
                step_out_remaining_s=0.0,
                message=f"Posisi siap & diam! Kalibrasi otomatis dalam {countdown_sec}...",
            ),
            beep_tick,
            False,
        )
