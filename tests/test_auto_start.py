import math
from dataclasses import FrozenInstanceError

import pytest

from app.core.auto_start import AutoStartTracker
from app.models.domain import AutoStartStatus, Landmark2D, PoseFrame


def _pose(
    t: float,
    shift_x: float = 0.0,
    shift_y: float = 0.0,
    include_ankles: bool = True,
) -> PoseFrame:
    lm = {
        "nose": Landmark2D(0.5 + shift_x, 0.12 + shift_y, 0.0, 0.95),
        "left_shoulder": Landmark2D(0.58 + shift_x, 0.28 + shift_y, 0.0, 0.95),
        "right_shoulder": Landmark2D(0.42 + shift_x, 0.28 + shift_y, 0.0, 0.95),
        "left_hip": Landmark2D(0.56 + shift_x, 0.52 + shift_y, 0.0, 0.95),
        "right_hip": Landmark2D(0.44 + shift_x, 0.52 + shift_y, 0.0, 0.95),
    }
    if include_ankles:
        lm["left_ankle"] = Landmark2D(0.56 + shift_x, 0.88 + shift_y, 0.0, 0.95)
        lm["right_ankle"] = Landmark2D(0.44 + shift_x, 0.88 + shift_y, 0.0, 0.95)
    return PoseFrame(timestamp_s=t, landmarks=lm, frame_width=640, frame_height=480)


def test_auto_start_defaults_to_disabled_and_validates_thresholds():
    tracker = AutoStartTracker()
    assert tracker.enabled is False
    assert tracker.state == "DISABLED"
    status, beep, fired = tracker.update(True, _pose(0.0), 0.0)
    assert status.mode == "manual"
    assert status.state == "DISABLED"
    assert beep is None and fired is False

    with pytest.raises(ValueError):
        AutoStartTracker(hold_duration_s=0.0)
    with pytest.raises(ValueError):
        AutoStartTracker(step_out_duration_s=-1.0)
    with pytest.raises(ValueError):
        AutoStartTracker(stillness_ratio=math.nan)


def test_auto_start_countdown_beeps_once_per_second_and_triggers_once():
    tracker = AutoStartTracker(
        hold_duration_s=3.0,
        step_out_duration_s=1.0,
        stillness_ratio=0.04,
        settle_duration_s=0.4,
    )
    tracker.set_enabled(True)
    beeps: list[int] = []
    triggers: list[tuple[float, str]] = []
    # Micro-sway (0.004) passes 0.4s settle + 3.0s countdown -> triggers at >= 3.4s
    for i in range(40):
        t = i * 0.1
        sway = 0.004 if i % 2 == 0 else -0.004
        status, beep, fired = tracker.update(True, _pose(t, shift_x=sway), t)
        if beep is not None:
            beeps.append(beep)
        if fired:
            triggers.append((t, status.state))
    assert beeps == [3, 2, 1]
    assert len(triggers) == 1
    assert triggers[0][0] >= 3.4 and triggers[0][1] == "TRIGGERED"


def test_auto_start_settle_guard_prevents_rapid_beep_spam_while_walking_into_stance():
    tracker = AutoStartTracker(
        hold_duration_s=3.0,
        stillness_ratio=0.04,
        settle_duration_s=0.4,
    )
    tracker.set_enabled(True)
    beeps: list[int] = []
    # Walking/turning across 10 frames with precheck_ready=True -> ZERO beep 3 spam!
    for i in range(10):
        t = i * 0.1
        st, beep, fired = tracker.update(True, _pose(t, shift_x=i * 0.05), t)
        if beep is not None:
            beeps.append(beep)
        assert fired is False
        assert st.state == "ARMED"
    assert beeps == []

    # Plant feet at final stance (shift_x=0.50) from t=1.0:
    # t=1.0..1.3 (< 0.4s) remain ARMED with 0 beeps; t=1.4 completes 0.4s settle -> COUNTDOWN + beep 3
    for i in range(4):
        t = 1.0 + i * 0.1
        st, beep, fired = tracker.update(True, _pose(t, shift_x=0.50), t)
        assert st.state == "ARMED" and beep is None and fired is False

    st_cd, beep_cd, fired_cd = tracker.update(True, _pose(1.4, shift_x=0.50), 1.4)
    assert st_cd.state == "COUNTDOWN" and beep_cd == 3 and fired_cd is False


def test_auto_start_resets_when_participant_walks_or_precheck_fails():
    tracker = AutoStartTracker(
        hold_duration_s=3.0,
        stillness_ratio=0.04,
        settle_duration_s=0.4,
    )
    tracker.set_enabled(True)
    tracker.update(True, _pose(0.0), 0.0)
    tracker.update(True, _pose(0.45), 0.45)
    status, _, _ = tracker.update(True, _pose(1.5), 1.5)
    assert status.state == "COUNTDOWN"
    assert status.countdown_sec == 2

    # Walking shift (0.08 >> 0.04 * 0.76) resets countdown cleanly
    moved, beep, fired = tracker.update(True, _pose(1.6, shift_x=0.08), 1.6)
    assert moved.state == "ARMED"
    assert moved.is_still is False
    assert beep is None and fired is False

    # Re-stabilizes for >= 0.4s, then precheck becomes False -> resets back to ARMED
    tracker.update(True, _pose(2.0), 2.0)
    tracker.update(True, _pose(2.45), 2.45)
    st2, _, _ = tracker.update(True, _pose(3.0), 3.0)
    assert st2.state == "COUNTDOWN"
    not_ready, beep2, fired2 = tracker.update(False, _pose(3.1), 3.1)
    assert not_ready.state == "ARMED" and beep2 is None and fired2 is False


def test_disarmed_blocks_infinite_loop_ignores_brief_flicker_and_rearms_after_step_out():
    tracker = AutoStartTracker(hold_duration_s=3.0, step_out_duration_s=1.0)
    tracker.set_enabled(True)
    tracker.disarm("Kalibrasi gagal")

    # Standing still in frame must stay DISARMED indefinitely
    for t in (0.0, 1.0, 5.0):
        st, beep, fired = tracker.update(True, _pose(t), t)
        assert st.state == "DISARMED" and beep is None and fired is False

    # Brief 0.2s flicker must NOT rearm
    tracker.update(False, None, 5.1)
    tracker.update(False, None, 5.3)
    st_still_disarmed, _, _ = tracker.update(True, _pose(5.4), 5.4)
    assert st_still_disarmed.state == "DISARMED"

    # Continuous >= 1.0s step-out rearms automatically
    st_waiting, _, _ = tracker.update(False, None, 6.0)
    assert st_waiting.state == "DISARMED"
    assert st_waiting.step_out_remaining_s > 0.0
    st_rearmed, _, _ = tracker.update(False, None, 7.05)
    assert st_rearmed.state == "ARMED"


def test_disarm_preservation_invariants_and_manual_rearm():
    tracker = AutoStartTracker(hold_duration_s=3.0, step_out_duration_s=1.0)
    tracker.set_enabled(True)
    tracker.disarm("Dibatalkan")

    # reset_countdown() and idempotent set_enabled(True) MUST preserve DISARMED
    tracker.reset_countdown()
    assert tracker.state == "DISARMED"
    tracker.set_enabled(True)
    assert tracker.state == "DISARMED"

    # Explicit rearm() returns cleanly to ARMED
    tracker.rearm()
    assert tracker.state == "ARMED"

    # Disabling then re-enabling explicitly exits DISARMED
    tracker.disarm("Ulangi")
    assert tracker.state == "DISARMED"
    tracker.set_enabled(False)
    assert tracker.state == "DISABLED"
    tracker.set_enabled(True)
    assert tracker.state == "ARMED"


def test_torso_fallback_span_and_non_finite_timestamp_safety():
    tracker = AutoStartTracker(
        hold_duration_s=2.0,
        stillness_ratio=0.04,
        settle_duration_s=0.4,
    )
    tracker.set_enabled(True)

    # Non-finite timestamp does not crash or start countdown
    bad_st, bad_beep, bad_fired = tracker.update(True, _pose(0.0), math.nan)
    assert bad_st.state == "ARMED" and bad_beep is None and bad_fired is False

    # Without ankles, torso span fallback (~0.24 * 3 = 0.72) completes 0.4s settle then 2.0s countdown
    st_settle, b_settle, f_settle = tracker.update(True, _pose(1.0, include_ankles=False), 1.0)
    assert st_settle.state == "ARMED" and b_settle is None and f_settle is False
    st0, b0, f0 = tracker.update(True, _pose(1.45, include_ankles=False), 1.45)
    assert st0.state == "COUNTDOWN" and b0 == 2 and f0 is False
    st1, b1, f1 = tracker.update(True, _pose(2.5, include_ankles=False), 2.5)
    assert st1.state == "COUNTDOWN" and b1 == 1 and f1 is False
    st2, _, f2 = tracker.update(True, _pose(3.5, include_ankles=False), 3.5)
    assert st2.state == "TRIGGERED" and f2 is True


def test_auto_start_pause_preserves_disarmed_reason_and_blocks_countdown():
    tracker = AutoStartTracker(
        hold_duration_s=3.0,
        step_out_duration_s=1.0,
        settle_duration_s=0.4,
    )
    tracker.set_enabled(True)
    tracker.disarm("Kalibrasi gagal")
    st_before, _, _ = tracker.update(True, _pose(0.0), 0.0)
    expected_msg = st_before.message

    # Pausing while DISARMED freezes step-out and keeps DISARMED + exact reason untouched
    tracker.set_paused(True)
    st_paused1, _, _ = tracker.update(False, None, 0.5)
    st_paused2, _, _ = tracker.update(False, None, 3.0)
    assert st_paused1.state == "DISARMED" and st_paused2.state == "DISARMED"

    tracker.set_paused(False)
    st_after, _, _ = tracker.update(True, _pose(3.5), 3.5)
    assert st_after.state == "DISARMED"
    assert st_after.message == expected_msg
    assert st_after.message.count("Auto-start dijeda") == 1


def test_auto_start_status_is_frozen():
    status = AutoStartStatus(
        mode="auto",
        state="ARMED",
        remaining_s=3.0,
        countdown_sec=None,
        is_still=True,
        step_out_remaining_s=0.0,
        message="Menunggu posisi siap.",
    )
    with pytest.raises(FrozenInstanceError):
        status.state = "DISABLED"  # type: ignore[misc]


def test_auto_start_stillness_is_isotropic_across_16_9_and_9_16_and_disarm_ignores_in_place_aruco_cover():
    def _pose_dims(w: int, h: int, shift_px_x: float) -> PoseFrame:
        # Body height in pixels = 0.70 * h -> 500 px on both frames; shift_x in normalized coords = shift_px_x / w
        body_norm = 500.0 / float(h)
        head_y = 0.50 - 0.5 * body_norm
        ankle_y = 0.50 + 0.5 * body_norm
        sx = shift_px_x / float(w)
        lm = {
            "nose": Landmark2D(0.5 + sx, head_y, 0.0, 0.95),
            "left_shoulder": Landmark2D(0.58 + sx, head_y + 0.15 * body_norm, 0.0, 0.95),
            "right_shoulder": Landmark2D(0.42 + sx, head_y + 0.15 * body_norm, 0.0, 0.95),
            "left_hip": Landmark2D(0.56 + sx, head_y + 0.50 * body_norm, 0.0, 0.95),
            "right_hip": Landmark2D(0.44 + sx, head_y + 0.50 * body_norm, 0.0, 0.95),
            "left_ankle": Landmark2D(0.56 + sx, ankle_y, 0.0, 0.95),
            "right_ankle": Landmark2D(0.44 + sx, ankle_y, 0.0, 0.95),
        }
        return PoseFrame(timestamp_s=0.0, landmarks=lm, frame_width=w, frame_height=h)

    still_results = []
    for w, h in ((1280, 720), (720, 1280)):
        tr = AutoStartTracker(
            hold_duration_s=3.0,
            step_out_duration_s=1.0,
            stillness_ratio=0.04,
            settle_duration_s=0.0,
        )
        tr.set_enabled(True)
        tr.update(True, _pose_dims(w, h, 0.0), 0.0)
        # 28 px shift / 500 px body height = 0.056 > 0.04 -> MUST reset identically on 16:9 and 9:16!
        st, _, _ = tr.update(True, _pose_dims(w, h, 28.0), 0.2)
        still_results.append(st.is_still)
    assert still_results == [False, False]

    # When DISARMED, covering ArUco marker in place (precheck_ready=False, centered pose) MUST NOT rearm
    tracker = AutoStartTracker(hold_duration_s=3.0, step_out_duration_s=1.0)
    tracker.set_enabled(True)
    tracker.disarm("Kalibrasi gagal")
    for t in (0.0, 0.6, 1.2, 2.0):
        st, _, _ = tracker.update(False, _pose(t, shift_x=0.0), t)
        assert st.state == "DISARMED"

    # Stepping out laterally (torso_cx outside [0.15, 0.85]) for >= 1.0 s rearms cleanly
    st_wait, _, _ = tracker.update(False, _pose(3.0, shift_x=0.40), 3.0)
    assert st_wait.state == "DISARMED"
    st_rearmed, _, _ = tracker.update(False, _pose(4.1, shift_x=0.40), 4.1)
    assert st_rearmed.state == "ARMED"
