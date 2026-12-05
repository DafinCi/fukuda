# Optional Auto-Start Calibration Mode Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Add an optional hands-free **Auto-Start Calibration** mode (`Manual` default vs `Otomatis` on Screen 2) that triggers the 3-second FST calibration automatically after 3 seconds of stable green pre-test readiness + participant stillness, with a large video countdown overlay, per-second beep cues, and step-out-to-rearm anti-loop protection.

**Architecture:** Introduce a pure, Qt-free `AutoStartTracker` state machine (`DISABLED | ARMED | COUNTDOWN | DISARMED | TRIGGERED`) in `app/core/auto_start.py`, evaluated frame-by-frame inside `VisionWorker` where `PoseFrame` landmarks are available for real stillness verification. `VisionWorker` emits `auto_start_updated`, `auto_start_beep`, and `auto_start_triggered` signals to `MainWindow`, which enforces UI-thread guardrails (Mode Darurat, SettingsDialog, active screen, camera edits) and updates `PrepScreen`'s `#CountdownOverlay` and disarmed banner.

**Tech Stack:** Python 3.12 (`uv`), PySide6 (`QThread`, `QSoundEffect`, `QGridLayout`), NumPy, `wave`, `pytest`, `pytest-qt`.

**Spec:** [2026-12-05-auto-calibration-design.md](file:///c:/projects/fukuda/docs/superpowers/specs/2026-12-05-auto-calibration-design.md)

## Global Constraints

- **Default Mode:** Must default to **`Manual`** when the application launches; `Otomatis` is explicitly opt-in on `PrepScreen`.
- **Dwell & Stillness Contract:** Auto-start requires `precheck_ready == True` AND torso stillness (`displacement / body_span <= 0.04`) continuously for **`3.0 s`** (`AppConfig.auto_start_hold_s = 3.0`), resetting immediately to `ARMED` on any movement or non-ready frame.
- **Visual & Audio Feedback:** Displays large `#CountdownOverlay` on `PrepScreen`'s video feed (`3... 2... 1...`) and plays offline `app/assets/audio/siap_beep.wav` once per second (`3`, `2`, `1`), respecting the app's Mute toggle and degrading safely if the `.wav` is absent.
- **Anti-Infinite-Loop (`DISARMED`):** `calibration_failed`, `Batalkan / Ulangi`, and `Buang & Ulangi Tes` MUST disarm auto-start; re-arming requires EITHER stepping out (`not precheck_ready` continuously for `>= 1.0 s`) OR clicking `Aktifkan Auto-Start Lagi`.
- **UI Safety Guardrails:** `override_checkbox` (`Mode Darurat`) MUST NEVER auto-trigger calibration; manual `Mulai Kalibrasi` click works anytime (cancelling countdown without double-triggering); camera/rotation/mirror/sensor changes and open `SettingsDialog` MUST reset/pause countdown.
- **Offline & Patch Compatibility:** Zero internet runtime dependency; `FukudaFST-Patch.zip` code-only archive MUST remain `< 100 KB`.

## Review Focus

- **Stale `auto_start_triggered` signal arriving after user leaves `PrepScreen`, checks `Mode Darurat`, opens `Pengaturan`, or clicks `Mulai Kalibrasi` manually:** `MainWindow._on_auto_start_triggered()` double-checks screen, lock, mode, override, and settings-dialog state so calibration can never double-fire or fire out of context (`Task 3`).
- **Natural breathing micro-sway vs walking into frame during 3-second countdown:** Stillness check normalized by body span (`0.04`) allows subtle standing sway (`~0.01`) to finish countdown while walking/shifting (`> 0.06`) reliably resets it (`Task 1`).
- **Standing in place after `calibration_failed` or `Batalkan`:** `AutoStartTracker` remains `DISARMED` indefinitely while `precheck_ready` stays True (preventing infinite retry loops) and re-arms via `>= 1.0 s` step-out or manual button click (`Task 1`, `Task 2`, `Task 3`).
- **Brief 1–2 frame camera flicker (`ready == False` for `0.1 s`) while `DISARMED`:** Must NOT accidentally re-arm `AutoStartTracker`; continuous absence `< 1.0 s` resets the step-out timer (`Task 1`).
- **Missing `siap_beep.wav` on a code-only patch install:** `AudioCuePlayer.play("siap_beep")` returns `False` without crashing so visual countdown and auto-start still work (`Task 2`).

---

## File Structure Overview

- `app/config.py` — Add `auto_start_hold_s`, `auto_start_step_out_s`, `auto_start_stillness_ratio` defaults to `AppConfig`.
- `app/models/domain.py`, `app/models/__init__.py` — Add frozen dataclass `AutoStartStatus`.
- `app/core/auto_start.py`, `app/core/__init__.py` — Pure `AutoStartTracker` state machine with stillness check, 3-2-1 beep tick emitter, and step-out-to-rearm logic.
- `scripts/generate_assets.py`, `app/assets/audio/siap_beep.wav`, `app/audio/cue_player.py` — Offline 120 ms PCM beep cue generation and preloading.
- `app/workers/vision_worker.py` — Integrate `AutoStartTracker` into `PRECHECK` loop with thread-safe commands and signals (`auto_start_updated`, `auto_start_beep`, `auto_start_triggered`).
- `app/ui/screens/prep_screen.py`, `app/ui/main_window.py` — Manual/Auto mode radios, `#CountdownOverlay` on video card, disarmed banner + `Aktifkan Auto-Start Lagi` button, and UI-thread safety guards.
- `scripts/templates/PANDUAN_PENGGUNA.txt`, `README.md`, `docs/DOKUMENTASI_PROYEK.md` — Document optional Auto-Start Calibration mode and step-out-to-rearm workflow.
- `tests/test_auto_start.py`, `tests/test_audio_and_worker.py`, `tests/test_ui_screens.py` — Full TDD coverage for domain logic, worker concurrency, and UI guardrails.

---

### Task 1: Pure `AutoStartTracker` State Machine, Config & Domain Model

**Files:**
- Modify: `app/config.py`
- Modify: `app/models/domain.py`
- Modify: `app/models/__init__.py`
- Create: `app/core/auto_start.py`
- Modify: `app/core/__init__.py`
- Test: `tests/test_auto_start.py`
- Modify: `tests/test_config_and_domain.py`

**Interfaces:**
- Consumes: `Landmark2D`, `PoseFrame` from `app.models.domain`
- Produces:
  - `app/config.py`: `AppConfig` fields `auto_start_hold_s: float = 3.0`, `auto_start_step_out_s: float = 1.0`, `auto_start_stillness_ratio: float = 0.04`
  - `app/models/domain.py`: `AutoStartStatus(mode: str, state: str, remaining_s: float, countdown_sec: int | None, is_still: bool, step_out_remaining_s: float, message: str)`
  - `app/core/auto_start.py`: `AutoStartTracker(hold_duration_s: float = 3.0, step_out_duration_s: float = 1.0, stillness_ratio: float = 0.04)` with properties `enabled: bool`, `state: str`, and methods `set_enabled(enabled: bool) -> None`, `disarm(reason: str = "") -> None`, `rearm() -> None`, `reset_countdown() -> None`, `update(precheck_ready: bool, pose: PoseFrame | None, now_s: float) -> tuple[AutoStartStatus, int | None, bool]`

- [ ] **Step 1: Write failing tests in `tests/test_auto_start.py` and extend `tests/test_config_and_domain.py`**

```python
from app.config import load_config
from app.core.auto_start import AutoStartTracker
from app.models.domain import AutoStartStatus, Landmark2D, PoseFrame

def _pose(t: float, shift_x: float = 0.0, shift_y: float = 0.0) -> PoseFrame:
    lm = {
        "nose": Landmark2D(0.5 + shift_x, 0.12 + shift_y, 0.0, 0.95),
        "left_shoulder": Landmark2D(0.58 + shift_x, 0.28 + shift_y, 0.0, 0.95),
        "right_shoulder": Landmark2D(0.42 + shift_x, 0.28 + shift_y, 0.0, 0.95),
        "left_hip": Landmark2D(0.56 + shift_x, 0.52 + shift_y, 0.0, 0.95),
        "right_hip": Landmark2D(0.44 + shift_x, 0.52 + shift_y, 0.0, 0.95),
        "left_ankle": Landmark2D(0.56 + shift_x, 0.88 + shift_y, 0.0, 0.95),
        "right_ankle": Landmark2D(0.44 + shift_x, 0.88 + shift_y, 0.0, 0.95),
    }
    return PoseFrame(timestamp_s=t, landmarks=lm, frame_width=640, frame_height=480)

def test_auto_start_countdown_beeps_once_per_second_and_triggers_once():
    tracker = AutoStartTracker(hold_duration_s=3.0, step_out_duration_s=1.0, stillness_ratio=0.04)
    tracker.set_enabled(True)
    beeps, triggers = [], []
    # Micro-sway (0.005) must NOT reset countdown
    for i in range(36):
        t = i * 0.1
        sway = 0.004 if i % 2 == 0 else -0.004
        status, beep, fired = tracker.update(True, _pose(t, shift_x=sway), t)
        if beep is not None:
            beeps.append(beep)
        if fired:
            triggers.append((t, status.state))
    assert beeps == [3, 2, 1]
    assert len(triggers) == 1
    assert triggers[0][0] >= 3.0 and triggers[0][1] == "TRIGGERED"

def test_auto_start_resets_when_participant_walks_or_precheck_fails():
    tracker = AutoStartTracker(hold_duration_s=3.0, stillness_ratio=0.04)
    tracker.set_enabled(True)
    tracker.update(True, _pose(0.0), 0.0)
    status, _, _ = tracker.update(True, _pose(1.5), 1.5)
    assert status.state == "COUNTDOWN"
    # Walking shift (0.08 >> 0.04 * 0.76) resets countdown cleanly
    moved, beep, fired = tracker.update(True, _pose(1.6, shift_x=0.08), 1.6)
    assert moved.state == "ARMED" and moved.is_still is False and beep is None and fired is False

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
    tracker.update(False, None, 6.0)
    st_rearmed, _, _ = tracker.update(False, None, 7.05)
    assert st_rearmed.state == "ARMED"
```

- [ ] **Step 2: Run test to verify it fails**

Run: `uv run --no-sync pytest tests/test_auto_start.py -v`
Expected: FAIL with `ModuleNotFoundError: No module named 'app.core.auto_start'`

- [ ] **Step 3: Implement `AppConfig` fields, `AutoStartStatus`, and `AutoStartTracker`**

- Add `auto_start_hold_s: float = 3.0`, `auto_start_step_out_s: float = 1.0`, `auto_start_stillness_ratio: float = 0.04` to `AppConfig` in `app/config.py`.
- Add frozen `AutoStartStatus` dataclass to `app/models/domain.py` and re-export in `app/models/__init__.py`.
- Implement `AutoStartTracker` in `app/core/auto_start.py` (re-export in `app/core/__init__.py`):
  - Validate constructor arguments (`hold_duration_s > 0`, `step_out_duration_s > 0`, `stillness_ratio > 0`, finite).
  - Track torso anchor (`mid_shoulder`, `mid_hip`) in normalized coordinates when entering `COUNTDOWN`; normalize Euclidean displacement by vertical body span (`mid_ankle_y - top_y`, falling back to `3.0 * torso_span` if ankles missing, clamped `>= 0.25`).
  - Guard non-finite timestamps and clock skew cleanly (`elapsed = max(0.0, now_s - start_s)`).
  - Compute `countdown_sec = max(1, math.ceil(remaining_s))` during `COUNTDOWN`, emitting `beep_second_tick` only when `countdown_sec != _last_beep_sec` (producing exact sequence `[3, 2, 1]`).
  - Emit `should_trigger = True` once upon reaching `remaining_s <= 0.0`, holding `"TRIGGERED"` until `reset_countdown()`, `disarm()`, `rearm()`, or `set_enabled(...)` is called.
  - **Disarm preservation invariant (CRITICAL):** `reset_countdown()` only resets `"COUNTDOWN"`/`"TRIGGERED"` back to `"ARMED"` and MUST preserve `"DISARMED"` (never lifts a disarm); `set_enabled(True)` when already enabled MUST be an idempotent no-op preserving `"DISARMED"`. Only `rearm()`, `>= step_out_duration_s` step-out, or toggling `set_enabled(False)` then `set_enabled(True)` clears `"DISARMED"`.
  - Provide clear Indonesian `AutoStartStatus.message` strings for every state.

- [ ] **Step 4: Run tests and verify they pass**

Run: `uv run --no-sync pytest tests/test_auto_start.py tests/test_config_and_domain.py -W error -v`
Expected: PASS (all green, 0 warnings)

- [ ] **Step 5: Commit**

```powershell
git add app/config.py app/models/domain.py app/models/__init__.py app/core/auto_start.py app/core/__init__.py tests/test_auto_start.py tests/test_config_and_domain.py
git commit -m "feat(core): add AutoStartTracker stillness state machine and AutoStartStatus model"
```

---

### Task 2: Offline `siap_beep.wav` Asset & `VisionWorker` Auto-Start Integration

**Files:**
- Modify: `scripts/generate_assets.py`
- Create (generated): `app/assets/audio/siap_beep.wav`
- Modify: `app/audio/cue_player.py`
- Modify: `app/workers/vision_worker.py`
- Test: `tests/test_audio_and_worker.py`

**Interfaces:**
- Consumes: `AutoStartTracker` (`app.core.auto_start`), `AutoStartStatus` (`app.models.domain`), `AppConfig` (`app.config`)
- Produces:
  - `app/assets/audio/siap_beep.wav` (22050 Hz mono 16-bit PCM, ~120 ms gentle 880 Hz chime, `< 10 KB`)
  - `app/audio/cue_player.py`: `DEFAULT_CUE_NAMES` includes `"siap_beep"`
  - `app/workers/vision_worker.py`:
    - Signals: `auto_start_updated = Signal(object)`, `auto_start_beep = Signal(int)`, `auto_start_triggered = Signal()`
    - Thread-safe slots/methods: `set_auto_start_enabled(enabled: bool) -> None`, `disarm_auto_start(reason: str = "") -> None`, `rearm_auto_start() -> None`, `reset_auto_start_countdown() -> None`

- [ ] **Step 1: Add `generate_beep_cue()` to `scripts/generate_assets.py` and generate `app/assets/audio/siap_beep.wav`**

Add `generate_beep_cue(audio_dir: Path, force: bool = False) -> Path` in `scripts/generate_assets.py` synthesizing a crisp ~120 ms 880 Hz sine wave with 10 ms fade-in/fade-out envelope (22050 Hz mono 16-bit PCM, atomic `.tmp` write) into `app/assets/audio/siap_beep.wav`, invoked inside `main()`.
Run: `uv run --no-sync python scripts/generate_assets.py`
Expected: `app/assets/audio/siap_beep.wav` created (~5.3 KB), existing 4 spoken Indonesian `.wav` cues untouched.

- [ ] **Step 2: Write failing tests in `tests/test_audio_and_worker.py`**

Add tests verifying:
1. `app/assets/audio/siap_beep.wav` exists as valid 22050 Hz mono 16-bit PCM (`0.08 s <= dur <= 0.30 s`, `rms > 100.0`), while the 4 spoken cues remain `> 1.5 s`, AND `AudioCuePlayer(tmp_path).play("siap_beep")` safely returns `False` when `siap_beep.wav` is missing.
2. `VisionWorker` with `set_auto_start_enabled(True)` and steady full-body frames emits `auto_start_beep` `[3, 2, 1]` and `auto_start_triggered` once.
3. Calling `configure(...)` mid-countdown resets countdown cleanly without premature trigger.
4. `calibration_failed` and `cancel_test` automatically disarm `AutoStartTracker` (emitting `state == "DISARMED"`) so subsequent steady frames do NOT auto-trigger until `rearm_auto_start()` or `>= 1.0 s` step-out.

- [ ] **Step 3: Run test to verify it fails**

Run: `$env:QT_QPA_PLATFORM="offscreen"; uv run --no-sync pytest tests/test_audio_and_worker.py -W error -v`
Expected: FAIL (`VisionWorker` has no attribute `set_auto_start_enabled` / `auto_start_triggered`)

- [ ] **Step 4: Update `app/audio/cue_player.py` and `app/workers/vision_worker.py`**

- Add `"siap_beep"` to `DEFAULT_CUE_NAMES` in `app/audio/cue_player.py`.
- In `app/workers/vision_worker.py`:
  - Instantiate `self._auto_start = AutoStartTracker(hold_duration_s=config.auto_start_hold_s, step_out_duration_s=config.auto_start_step_out_s, stillness_ratio=config.auto_start_stillness_ratio)`.
  - Queue thread-safe commands for `set_auto_start_enabled`, `disarm_auto_start`, `rearm_auto_start`, `reset_auto_start_countdown` processed in `_execute_command()`.
  - Reset countdown on `configure_mode`, `begin_precheck`, and `start_calibration` (preserving `"DISARMED"` per invariant); disarm on `cancel_test` and `event == "calibration_failed"`.
  - In `PRECHECK` branch of `_process_session_step()`, evaluate `auto_status, beep_sec, should_trigger = self._auto_start.update(status.ready, pose, now_s)`, emit `auto_start_updated`, emit `auto_start_beep` if `beep_sec is not None`, and emit `auto_start_triggered` if `should_trigger`.

- [ ] **Step 5: Run tests and verify they pass**

Run: `$env:QT_QPA_PLATFORM="offscreen"; uv run --no-sync pytest tests/test_audio_and_worker.py -W error -v`
Expected: PASS (0 warnings)

- [ ] **Step 6: Commit**

```powershell
git add scripts/generate_assets.py app/assets/audio/siap_beep.wav app/audio/cue_player.py app/workers/vision_worker.py tests/test_audio_and_worker.py
git commit -m "feat(worker,audio): add siap_beep cue and VisionWorker auto-start integration"
```

---

### Task 3: `PrepScreen` & `MainWindow` Auto-Start UI, Overlay & Safety Guardrails

**Files:**
- Modify: `app/ui/screens/prep_screen.py`
- Modify: `app/ui/main_window.py`
- Test: `tests/test_ui_screens.py`

**Interfaces:**
- Consumes: `AutoStartStatus` (`app.models.domain`), `VisionWorker` auto-start signals & slots (`app.workers.vision_worker`), `AudioCuePlayer` (`app.audio.cue_player`)
- Produces:
  - `PrepScreen`:
    - Widgets: `manual_start_radio`, `auto_start_radio`, `auto_countdown_overlay` (`#CountdownOverlay`), `auto_disarmed_banner`, `rearm_auto_button` (`"Aktifkan Auto-Start Lagi"`)
    - Signals: `auto_start_mode_changed = Signal(bool)`, `rearm_auto_start_requested = Signal()`
    - Methods: `is_auto_start_enabled() -> bool`, `update_auto_start(status: AutoStartStatus) -> None`, `reset_auto_start_ui() -> None`
  - `MainWindow`:
    - Orchestrates auto-start mode sync, `siap_beep` playback, double-guarded `_on_auto_start_triggered()`, Mode Darurat & SettingsDialog pause, and disarm on `calibration_failed` / `cancel` / `discard`.

- [ ] **Step 1: Write failing tests in `tests/test_ui_screens.py`**

Add tests verifying:
1. Default mode on `PrepScreen` is `Manual` (`manual_start_radio.isChecked() is True`, `is_auto_start_enabled() is False`), switching to `Otomatis` emits `auto_start_mode_changed(True)` and notifies worker, and `update_auto_start(COUNTDOWN)` shows `auto_countdown_overlay` with `"3"` while `start_calibration_button` remains clickable for instant manual start.
2. When `override_checkbox` (`Mode Darurat`) is checked, worker receives `set_auto_start_enabled(False)` and `_on_auto_start_triggered()` is strictly ignored; unchecking restores auto mode.
3. Stale `auto_start_triggered` emitted when NOT on `PrepScreen`, when `SettingsDialog` is open (`_settings_open`), or when `_test_locked` is True does NOT call `start_calibration()`.
4. `calibration_failed`, `cancel`, and `discard` disarm auto-start; `update_auto_start(DISARMED)` reveals `auto_disarmed_banner` + `rearm_auto_button`, and clicking `rearm_auto_button` calls `worker.rearm_auto_start()`.
5. `auto_start_beep` plays `"siap_beep"` when on `PrepScreen` and ignores it when on other screens.

- [ ] **Step 2: Run test to verify it fails**

Run: `$env:QT_QPA_PLATFORM="offscreen"; uv run --no-sync pytest tests/test_ui_screens.py -W error -v`
Expected: FAIL (`PrepScreen` has no attribute `manual_start_radio` / `is_auto_start_enabled`)

- [ ] **Step 3: Implement `PrepScreen` UI controls/overlay and `MainWindow` guardrails**

- In `app/ui/screens/prep_screen.py`:
  - Place `self.video_canvas` and `self.auto_countdown_overlay` (`#CountdownOverlay`, `WA_TransparentForMouseEvents`, centered, hidden initially) in a `QGridLayout` inside `video_card` (matching `TestScreen`).
  - Add `"Mode Mulai Kalibrasi"` section with `manual_start_radio` (`"Manual (Klik Tombol)"`, default checked) and `auto_start_radio` (`"Otomatis (Tahan Diam 3 Detik)"`) in a dedicated `QButtonGroup`.
  - Add `auto_disarmed_banner` (warning styling) + `rearm_auto_button` (`"Aktifkan Auto-Start Lagi"`), hidden unless `status.mode == "auto"` and `status.state == "DISARMED"`.
  - In `update_auto_start(status)`:
    - `COUNTDOWN`: show `auto_countdown_overlay` with `f"SIAP!\nKalibrasi otomatis dalam\n{status.countdown_sec}..."` and hide disarmed banner.
    - `DISARMED`: hide overlay, show disarmed banner + `rearm_auto_button` with step-out guidance.
    - `ARMED`: hide overlay & disarmed banner; if `not status.is_still` and `self._precheck_ready`, display `"Tetap berdiri diam..."` note in `precheck_messages_label`.
    - `DISABLED` / `TRIGGERED`: hide overlay & disarmed banner.
- In `app/ui/main_window.py`:
  - Track `self._settings_open = False`.
  - Helper `_effective_auto_start_enabled() -> bool`: `self.prep_screen.is_auto_start_enabled() and not self.prep_screen.override_checkbox.isChecked() and not self._settings_open`.
  - Sync auto-start enabled state in `_sync_worker_precheck()`, `_on_auto_start_mode_changed()`, `_on_override_toggled()`, and around `open_settings_dialog()`.
  - Reset countdown on `_on_camera_config_changed()` and `refresh_cameras()`.
  - Disarm on `_on_cancel_test()`, `_on_session_event("calibration_failed")`, and `_on_discard_review()` (calling `worker.disarm_auto_start(...)` AFTER `_sync_worker_precheck()` so entering `PRECHECK` never clears the disarm); call `worker.rearm_auto_start()` when starting fresh from `ParticipantScreen` or after saving a completed session.
  - Double-guard `_on_auto_start_triggered()` before calling `self.start_calibration()`.
  - Clear `prep_screen.reset_auto_start_ui()` in `reset_precheck()` / `_on_worker_error()`.

- [ ] **Step 4: Run full test suite to verify all tests pass**

Run: `$env:QT_QPA_PLATFORM="offscreen"; uv run --no-sync pytest -W error -v`
Expected: PASS (0 warnings)

- [ ] **Step 5: Commit**

```powershell
git add app/ui/screens/prep_screen.py app/ui/main_window.py tests/test_ui_screens.py
git commit -m "feat(ui): add optional Auto-Start Calibration controls, countdown overlay, and safety guards"
```

---

### Task 4: Documentation Update & Portable Bundle Verification

**Files:**
- Modify: `scripts/templates/PANDUAN_PENGGUNA.txt`
- Modify: `README.md`
- Modify: `docs/DOKUMENTASI_PROYEK.md`

**Interfaces:**
- Consumes: `scripts/build_portable.ps1`, `tests/test_packaging.py`
- Produces: Updated user/project documentation and freshly verified `dist/FukudaFST-Full.zip` (with `siap_beep.wav`) and `dist/FukudaFST-Patch.zip` (`< 100 KB`).

- [ ] **Step 1: Update `PANDUAN_PENGGUNA.txt`, `README.md`, and `docs/DOKUMENTASI_PROYEK.md`**

Document the optional **`Mode Mulai Kalibrasi` (`Manual` vs `Otomatis — Tahan Diam 3 Detik`)**, the per-second beep + countdown overlay, `Mode Darurat` non-auto-trigger rule, and the **step-out ≥ 1 detik / tombol `Aktifkan Auto-Start Lagi`** anti-loop behavior concisely across all three docs.

- [ ] **Step 2: Rebuild portable Windows bundles and verify size & isolation**

Run: `powershell -ExecutionPolicy Bypass -File scripts/build_portable.ps1`
Expected: `dist/FukudaFST-Full.zip` rebuilt including `app/assets/audio/siap_beep.wav`, and `dist/FukudaFST-Patch.zip` `< 100 KB` (exit code 0).

- [ ] **Step 3: Run complete repository test suite**

Run: `$env:QT_QPA_PLATFORM="offscreen"; uv run --no-sync pytest -W error -v`
Expected: All tests pass with 0 warnings and 0 failures.

- [ ] **Step 4: Commit**

```powershell
git add scripts/templates/PANDUAN_PENGGUNA.txt README.md docs/DOKUMENTASI_PROYEK.md
git commit -m "docs: document optional Auto-Start Calibration mode and rebuild portable bundles"
```
