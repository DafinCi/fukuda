"""Tests for the 5-screen PySide6 clinical UI, widgets, MainWindow, and app.main."""

from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace

import openpyxl
from PySide6.QtCore import QObject, Signal
from PySide6.QtGui import QImage
from PySide6.QtWidgets import QDialog, QFileDialog, QMessageBox

from app.config import load_config
from app.data.database import Database, ParticipantRepository, SessionRepository
from app.models.domain import (
    CLINICAL_DISCLAIMER_ID,
    AutoStartStatus,
    LiveMetrics,
    Participant,
    PrecheckStatus,
    TestSummary,
    TimeseriesPoint,
)
from app.ui.main_window import MainWindow, SettingsDialog
from app.ui.widgets.metrics_chart import MetricsChart
from app.ui.widgets.video_canvas import VideoCanvas


def _dummy_summary(
    *,
    target_steps: int = 50,
    step_count: int = 48,
    completion_status: str = "manual_stop",
    clinical_flag: str = "Tidak Lengkap",
    final_yaw_deg: float = -35.0,
    rotation_direction: str = "Kiri",
) -> TestSummary:
    return TestSummary(
        sensor_mode="camera_pose",
        completion_status=completion_status,
        target_steps=target_steps,
        step_count=step_count,
        duration_s=39.0,
        cadence_spm=73.8,
        final_yaw_deg=final_yaw_deg,
        max_abs_yaw_deg=37.0,
        rotation_direction=rotation_direction,
        clinical_flag=clinical_flag,
        mean_tilt_deg=-1.1,
        mean_abs_tilt_deg=2.0,
        max_abs_tilt_deg=4.5,
        sway_range_cm=5.0,
        sway_rms_cm=1.5,
        est_lateral_shift_cm=-2.5,
        est_forward_shift_cm=18.0,
        quality_notes="",
        timeseries=(
            TimeseriesPoint(0.0, 0.0, 0.0, 0.0, 0),
            TimeseriesPoint(10.0, final_yaw_deg, -1.1, 2.0, step_count),
        ),
    )


class _FakeVisionWorker(QObject):
    frame_ready = Signal(QImage)
    precheck_updated = Signal(object)
    auto_start_updated = Signal(object)
    auto_start_beep = Signal(int)
    auto_start_triggered = Signal()
    live_metrics_updated = Signal(object)
    session_event = Signal(str)
    summary_ready = Signal(object)
    error_occurred = Signal(str)

    def __init__(self, config):
        super().__init__()
        self.config = config
        self.running = False
        self.started_count = 0
        self.stop_calls = 0
        self.configured_calls: list[tuple[int, int, bool, str]] = []
        self.precheck_calls: list[tuple[float, str, int | None]] = []
        self.calibration_calls = 0
        self.manual_stop_calls = 0
        self.cancel_calls = 0
        self.auto_start_enabled_calls: list[bool] = []
        self.auto_start_paused_calls: list[bool] = []
        self.disarm_calls: list[str] = []
        self.rearm_calls = 0
        self.auto_start_reset_calls = 0
        self.lens_profile = "auto"
        self.step_sensitivity = "standard"

    def isRunning(self) -> bool:
        return self.running

    def start(self) -> None:
        self.running = True
        self.started_count += 1

    def configure(
        self,
        camera_index: int,
        rotation_deg: int,
        mirror: bool,
        sensor_mode: str,
        lens_profile: str | None = None,
    ) -> None:
        if lens_profile is not None:
            self.lens_profile = lens_profile
        self.configured_calls.append((camera_index, rotation_deg, mirror, sensor_mode))

    def begin_precheck(
        self,
        height_cm: float,
        sensor_mode: str,
        target_steps: int | None = None,
        step_sensitivity: str | None = None,
        lens_profile: str | None = None,
    ) -> None:
        if step_sensitivity is not None:
            self.step_sensitivity = step_sensitivity
        if lens_profile is not None:
            self.lens_profile = lens_profile
        self.precheck_calls.append((height_cm, sensor_mode, target_steps))

    def set_lens_profile(self, lens_profile: str) -> None:
        self.lens_profile = lens_profile

    def set_step_sensitivity(self, sensitivity: str) -> None:
        self.step_sensitivity = sensitivity

    def start_calibration(self) -> None:
        self.calibration_calls += 1

    def stop_manual(self) -> None:
        self.manual_stop_calls += 1

    def cancel_test(self) -> None:
        self.cancel_calls += 1

    def stop_worker(self, timeout_ms: int = 3000) -> bool:
        self.stop_calls += 1
        self.running = False
        return True

    def set_auto_start_enabled(self, enabled: bool) -> None:
        self.auto_start_enabled_calls.append(bool(enabled))

    def disarm_auto_start(self, reason: str = "") -> None:
        self.disarm_calls.append(str(reason))

    def rearm_auto_start(self) -> None:
        self.rearm_calls += 1

    def reset_auto_start_countdown(self) -> None:
        self.auto_start_reset_calls += 1

    def set_auto_start_paused(self, paused: bool) -> None:
        self.auto_start_paused_calls.append(bool(paused))


def test_video_canvas_handles_both_16_9_and_9_16_frames(qtbot):
    canvas = VideoCanvas()
    qtbot.addWidget(canvas)
    canvas.resize(640, 480)
    canvas.set_frame(QImage(640, 360, QImage.Format_RGB888))
    assert canvas.last_aspect_ratio > 1.5
    canvas.set_frame(QImage(360, 640, QImage.Format_RGB888))
    assert canvas.last_aspect_ratio < 0.7


def test_metrics_chart_renders_empty_single_and_multi_point_safely(qtbot):
    chart = MetricsChart()
    qtbot.addWidget(chart)
    chart.resize(520, 260)
    chart.show()
    chart.set_timeseries(())
    chart.repaint()
    chart.set_timeseries((TimeseriesPoint(0.0, 0.0, 0.0, 0.0, 0),))
    chart.repaint()
    chart.set_timeseries(
        (
            TimeseriesPoint(0.0, 0.0, 0.0, 0.0, 0),
            TimeseriesPoint(5.0, -18.5, -1.2, 2.3, 25),
            TimeseriesPoint(10.0, -34.0, -2.0, -1.8, 50),
        )
    )
    chart.repaint()
    assert len(chart.points) == 3


def test_participant_screen_rejects_invalid_height(qtbot, tmp_path: Path):
    cfg = load_config(base_dir=tmp_path)
    db = Database(cfg.db_path)
    db.initialize()
    win = MainWindow(cfg, db, start_camera=False)
    qtbot.addWidget(win)
    ps = win.participant_screen

    ps.nim_input.setText("220999")
    ps.name_input.setText("Test")
    for bad_height in ("", "abc", "30", "49.9", "250.1", "nan"):
        ps.height_input.setText(bad_height)
        assert ps.validate_and_save() is False
        assert ps.error_label.isHidden() is False

    ps.height_input.setText("168")
    assert ps.validate_and_save() is True
    assert ps.error_label.isHidden() is True
    assert ParticipantRepository(db).get_by_nim("220999") is not None
    win.close()


def test_participant_screen_nim_lookup_autofills_and_shows_session_count(qtbot, tmp_path: Path):
    cfg = load_config(base_dir=tmp_path)
    db = Database(cfg.db_path)
    db.initialize()
    p_repo = ParticipantRepository(db)
    s_repo = SessionRepository(db)
    p_repo.upsert(
        Participant(nim="FIS100", full_name="Rina Kartika", age=21, gender="P", height_cm=159.5)
    )
    s_repo.save_session("FIS100", _dummy_summary(step_count=50, completion_status="completed", clinical_flag="Normal"))
    s_repo.save_session("FIS100", _dummy_summary(step_count=50, completion_status="completed", clinical_flag="Normal"))

    win = MainWindow(cfg, db, start_camera=False)
    qtbot.addWidget(win)
    ps = win.participant_screen

    ps.nim_input.setText("  fis100 ")
    assert ps.lookup_nim() is True
    assert ps.name_input.text() == "Rina Kartika"
    assert ps.age_input.text() == "21"
    assert ps.gender_combo.currentData() == "P"
    assert ps.height_input.text() == "159.5"
    assert "2" in ps.session_badge_label.text()
    assert win.active_participant is not None
    assert win.active_participant.nim == "FIS100"

    # Switching NIM to an unregistered ID clears old auto-filled profile cleanly
    ps.nim_input.setText("FIS999")
    assert ps.name_input.text() == ""
    assert win.active_participant is None
    win.close()


def test_prep_screen_hides_imu_and_handles_camera_settings_and_override(qtbot, tmp_path: Path):
    cfg = load_config(base_dir=tmp_path)
    db = Database(cfg.db_path)
    db.initialize()
    workers: list[_FakeVisionWorker] = []

    def make_worker(c):
        w = _FakeVisionWorker(c)
        workers.append(w)
        return w

    cameras = [
        SimpleNamespace(index=0, name="Webcam Laptop (DSHOW)"),
        SimpleNamespace(index=1, name="iPhone DroidCam (DSHOW)"),
    ]
    win = MainWindow(
        cfg,
        db,
        start_camera=True,
        worker_factory=make_worker,
        camera_lister=lambda: cameras,
    )
    qtbot.addWidget(win)
    ps = win.participant_screen
    ps.nim_input.setText("220102")
    ps.name_input.setText("Andi")
    ps.height_input.setText("172")
    ps.continue_button.click()

    prep = win.prep_screen
    assert win.stacked_widget.currentWidget() is prep
    assert prep.imu_radio.isHidden() is True
    assert "3,0–3,8 m" in prep.guidance_label.text()
    assert "2,0–2,7 m" in prep.guidance_label.text()
    assert prep.camera_combo.count() == 2
    assert prep.start_calibration_button.isEnabled() is False

    # Not ready precheck keeps button locked until ready or override
    workers[0].precheck_updated.emit(
        PrecheckStatus(
            full_body_visible=False,
            centered=True,
            scale_ok=False,
            lighting_ok=True,
            aruco_visible=None,
            ready=False,
            messages=("Seluruh tubuh belum terlihat.",),
        )
    )
    assert prep.start_calibration_button.isEnabled() is False

    # Emergency override unlocks Mulai Kalibrasi
    prep.override_checkbox.setChecked(True)
    assert prep.start_calibration_button.isEnabled() is True
    prep.override_checkbox.setChecked(False)
    assert prep.start_calibration_button.isEnabled() is False

    # Ready precheck unlocks Mulai Kalibrasi
    workers[0].precheck_updated.emit(
        PrecheckStatus(
            full_body_visible=True,
            centered=True,
            scale_ok=True,
            lighting_ok=True,
            aruco_visible=True,
            ready=True,
            messages=("Siap kalibrasi.",),
        )
    )
    assert prep.start_calibration_button.isEnabled() is True

    # Rotation, mirror, camera index, and sensor mode propagate to worker
    prep.camera_combo.setCurrentIndex(1)
    prep.rotation_combo.setCurrentIndex(prep.rotation_combo.findData(90))
    prep.mirror_checkbox.setChecked(True)
    prep.aruco_radio.setChecked(True)
    assert workers[0].configured_calls[-1] == (1, 90, True, "camera_aruco")
    win.close()


def test_mainwindow_audio_cues_settings_target_steps_and_error_handling(
    qtbot, tmp_path: Path, monkeypatch
):
    cfg = load_config(base_dir=tmp_path)
    db = Database(cfg.db_path)
    db.initialize()
    workers: list[_FakeVisionWorker] = []

    def make_worker(c):
        w = _FakeVisionWorker(c)
        workers.append(w)
        return w

    win = MainWindow(
        cfg,
        db,
        start_camera=True,
        worker_factory=make_worker,
        camera_lister=lambda: [],
    )
    qtbot.addWidget(win)

    played_cues: list[str] = []
    monkeypatch.setattr(win.audio_player, "play", lambda cue: played_cues.append(cue) or True)

    # Update protocol via SettingsDialog (locked to 50 or 100 standard steps)
    def _fake_exec(dialog_self: SettingsDialog) -> int:
        dialog_self.protocol_combo.setCurrentIndex(dialog_self.protocol_combo.findData(100))
        dialog_self.mute_checkbox.setChecked(True)
        return int(QDialog.DialogCode.Accepted)

    monkeypatch.setattr(SettingsDialog, "exec", _fake_exec)
    win.open_settings_dialog()
    assert win.target_steps == 100
    assert win.audio_player.is_muted is True
    win.mute_button.setChecked(False)
    assert win.audio_player.is_muted is False

    win.participant_screen.nim_input.setText("220555")
    win.participant_screen.name_input.setText("Sari")
    win.participant_screen.height_input.setText("160")
    win.participant_screen.continue_button.click()

    worker = workers[0]
    assert worker.precheck_calls[-1] == (160.0, "camera_pose", 100)

    # Frame routing on PrepScreen
    worker.frame_ready.emit(QImage(320, 180, QImage.Format_RGB888))
    assert win.prep_screen.video_canvas.last_aspect_ratio > 1.5

    # Start calibration -> plays "kalibrasi" and shows TestScreen countdown
    win.prep_screen.override_checkbox.setChecked(True)
    win.prep_screen.start_calibration_button.click()
    assert win.stacked_widget.currentWidget() is win.test_screen
    assert played_cues == ["kalibrasi"]
    assert worker.calibration_calls == 1

    # Frame routing on TestScreen (portrait 9:16)
    worker.frame_ready.emit(QImage(180, 320, QImage.Format_RGB888))
    assert win.test_screen.video_canvas.last_aspect_ratio < 0.7

    worker.live_metrics_updated.emit(
        LiveMetrics(
            state="CALIBRATING",
            step_count=0,
            target_steps=30,
            elapsed_s=0.0,
            calibration_remaining_s=2.2,
            yaw_deg=0.0,
            tilt_deg=0.0,
            sway_cm=0.0,
            rotation_direction="Netral",
            fallback_active=False,
            quality_warnings=(),
        )
    )
    assert win.test_screen.countdown_overlay.isHidden() is False
    assert win.test_screen.manual_stop_button.isEnabled() is False

    # Calibration failed -> reverts to PrepScreen and shows retry banner
    worker.session_event.emit("calibration_failed")
    assert win.stacked_widget.currentWidget() is win.prep_screen
    assert win.error_banner.isHidden() is False
    assert "kalibrasi" in win.error_banner.text().lower()

    # Retry calibration -> calibration_done plays "mulai"
    win.prep_screen.start_calibration_button.click()
    worker.session_event.emit("calibration_done")
    assert played_cues[-1] == "mulai"

    worker.live_metrics_updated.emit(
        LiveMetrics(
            state="RUNNING",
            step_count=15,
            target_steps=30,
            elapsed_s=12.5,
            calibration_remaining_s=0.0,
            yaw_deg=-18.4,
            tilt_deg=-2.1,
            sway_cm=-3.2,
            rotation_direction="Kiri",
            fallback_active=True,
            quality_warnings=("Pergelangan kaki terpotong: pelacakan langkah beralih ke lutut.",),
        )
    )
    assert win.test_screen.countdown_overlay.isHidden() is True
    assert win.test_screen.manual_stop_button.isEnabled() is True
    assert win.test_screen.step_counter_label.text() == "15 / 30"
    assert "kiri" in win.test_screen.direction_label.text().lower()
    assert win.test_screen.warnings_banner.isHidden() is False

    # Manual stop and cancel buttons dispatch to worker cleanly
    win.test_screen.manual_stop_button.click()
    assert worker.manual_stop_calls == 1

    worker.session_event.emit("halfway")
    assert played_cues[-1] == "setengah"

    worker.session_event.emit("completed")
    assert played_cues[-1] == "selesai"

    summary = _dummy_summary(
        target_steps=100,
        step_count=100,
        completion_status="completed",
        clinical_flag="Deviasi Signifikan",
        final_yaw_deg=-50.0,
        rotation_direction="Kiri",
    )
    worker.summary_ready.emit(summary)
    assert win.stacked_widget.currentWidget() is win.review_screen
    assert CLINICAL_DISCLAIMER_ID in win.review_screen.disclaimer_label.text()
    assert "Estimasi" in win.review_screen.displacement_value_label.text()
    assert "Estimasi" in win.review_screen.result_tabs.clinical_details_label.text()

    # Cancel test button returns to PrepScreen and resets worker
    monkeypatch.setattr(QMessageBox, "question", lambda *args, **kwargs: QMessageBox.StandardButton.Yes)
    win.review_screen.discard_button.click()
    assert win.stacked_widget.currentWidget() is win.prep_screen
    win.prep_screen.start_calibration_button.click()
    assert win.stacked_widget.currentWidget() is win.test_screen
    win.test_screen.cancel_button.click()
    assert worker.cancel_calls == 1
    assert win.stacked_widget.currentWidget() is win.prep_screen

    # Non-blocking error handling from worker
    worker.error_occurred.emit("Koneksi kamera terputus.")
    assert win.error_banner.isHidden() is False
    assert "kamera" in win.error_banner.text().lower()

    win.close()
    assert worker.stop_calls >= 1


def test_review_discard_vs_save_and_history_export(
    qtbot, tmp_path: Path, monkeypatch
):
    cfg = load_config(base_dir=tmp_path)
    db = Database(cfg.db_path)
    db.initialize()
    win = MainWindow(cfg, db, start_camera=False)
    qtbot.addWidget(win)

    win.participant_screen.nim_input.setText("220101")
    win.participant_screen.name_input.setText("Dewi")
    win.participant_screen.height_input.setText("165")
    assert win.participant_screen.validate_and_save() is True

    # Enter review and discard -> DB remains empty
    monkeypatch.setattr(QMessageBox, "question", lambda *args, **kwargs: QMessageBox.StandardButton.Yes)
    win.show_review(_dummy_summary())
    win.review_screen.discard_button.click()
    assert len(SessionRepository(db).list_sessions()) == 0

    # Enter review and save -> DB has 1 record visible in History
    win.show_review(_dummy_summary())
    win.review_screen.notes_input.setPlainText("Cukup stabil")
    win.review_screen.save_button.click()
    assert len(SessionRepository(db).list_sessions()) == 1

    win.show_history()
    hs = win.history_screen
    assert hs.table.rowCount() == 1
    assert "Dewi" in hs.detail_summary_label.text()

    # Search and date filters
    hs.search_input.setText("tidakada")
    assert hs.table.rowCount() == 0
    hs.search_input.setText("220101")
    assert hs.table.rowCount() == 1
    hs.date_filter_input.setText("1999-01")
    assert hs.table.rowCount() == 0
    hs.date_filter_input.clear()
    assert hs.table.rowCount() == 1

    # Export CSV & XLSX into data/exports/
    csv_target = cfg.exports_dir / "uji_fst.csv"
    xlsx_target = cfg.exports_dir / "uji_fst.xlsx"
    monkeypatch.setattr(
        QFileDialog,
        "getSaveFileName",
        lambda *args, **kwargs: (str(csv_target), "CSV (*.csv)"),
    )
    hs.export_csv_button.click()
    assert csv_target.exists()
    assert "Cukup stabil" in csv_target.read_text(encoding="utf-8-sig")

    monkeypatch.setattr(
        QFileDialog,
        "getSaveFileName",
        lambda *args, **kwargs: (str(xlsx_target), "Excel (*.xlsx)"),
    )
    hs.export_xlsx_button.click()
    assert xlsx_target.exists()
    wb = openpyxl.load_workbook(xlsx_target)
    try:
        assert "Data FST" in wb.sheetnames
        assert wb["Data FST"].max_row == 2
    finally:
        wb.close()

    # Export OSError (e.g. file locked by Excel) shows Indonesian error banner without crashing
    import app.ui.screens.history_screen as hs_mod

    monkeypatch.setattr(
        hs_mod,
        "export_sessions_csv",
        lambda *_args, **_kwargs: (_ for _ in ()).throw(PermissionError("locked")),
    )
    assert hs.export_csv(output_path=csv_target) is None
    assert hs.status_banner.isHidden() is False
    assert "gagal mengekspor" in hs.status_banner.text().lower()

    # Delete session confirmation: No keeps row, Yes deletes row
    monkeypatch.setattr(QMessageBox, "question", lambda *args, **kwargs: QMessageBox.StandardButton.No)
    hs.delete_button.click()
    assert hs.table.rowCount() == 1

    monkeypatch.setattr(QMessageBox, "question", lambda *args, **kwargs: QMessageBox.StandardButton.Yes)
    hs.delete_button.click()
    assert hs.table.rowCount() == 0
    assert len(SessionRepository(db).list_sessions()) == 0
    win.close()


def test_app_main_bootstraps_logging_and_launches_window(
    qtbot, tmp_path: Path, monkeypatch
):
    import app.main as app_main

    cfg = load_config(base_dir=tmp_path)
    monkeypatch.setattr(app_main, "load_config", lambda: cfg)
    monkeypatch.setattr(app_main, "_run_event_loop", lambda qapp: 0)

    exit_code = app_main.main(start_camera=False, show_window=False)
    assert exit_code == 0
    assert (cfg.logs_dir / "app.log").exists()
    assert cfg.db_path.exists()


def test_review_save_attributes_pending_participant_even_after_switching_participant_on_screen1(
    qtbot, tmp_path: Path
):
    cfg = load_config(base_dir=tmp_path)
    db = Database(cfg.db_path)
    db.initialize()
    p_repo = ParticipantRepository(db)
    s_repo = SessionRepository(db)
    p_repo.upsert(Participant(nim="NIM_A", full_name="Peserta A", age=20, gender="P", height_cm=160.0))
    p_repo.upsert(Participant(nim="NIM_B", full_name="Peserta B", age=22, gender="L", height_cm=175.0))

    win = MainWindow(cfg, db, start_camera=False)
    qtbot.addWidget(win)

    # Select Participant A and enter ReviewScreen for Participant A's test
    win.participant_screen.nim_input.setText("NIM_A")
    assert win.participant_screen.lookup_nim() is True
    win.show_review(_dummy_summary())
    assert win.stacked_widget.currentWidget() is win.review_screen

    # Operator navigates to Screen 1, loads Participant B (or clears form), then clicks 4. Review
    win.nav_participant_btn.click()
    win.participant_screen.nim_input.setText("NIM_B")
    assert win.participant_screen.lookup_nim() is True
    assert win.active_participant is not None and win.active_participant.nim == "NIM_B"

    win.nav_review_btn.click()
    assert win.stacked_widget.currentWidget() is win.review_screen
    win.review_screen.save_button.click()

    saved = s_repo.list_sessions()
    assert len(saved) == 1
    assert saved[0].participant_nim == "NIM_A"
    win.close()


def test_refresh_cameras_stops_running_worker_before_probing_and_restarts_after(
    qtbot, tmp_path: Path
):
    cfg = load_config(base_dir=tmp_path)
    db = Database(cfg.db_path)
    db.initialize()
    events: list[str] = []

    class _TrackingWorker(_FakeVisionWorker):
        def start(self) -> None:
            events.append("worker_start")
            super().start()

        def stop_worker(self, timeout_ms: int = 3000) -> None:
            events.append("worker_stop")
            super().stop_worker(timeout_ms)

    def _lister():
        events.append(f"list_cameras(running={workers[0].isRunning()})")
        return [SimpleNamespace(index=0, name="Webcam Laptop (DSHOW)")]

    workers: list[_TrackingWorker] = []

    def make_worker(c):
        w = _TrackingWorker(c)
        workers.append(w)
        return w

    win = MainWindow(
        cfg,
        db,
        start_camera=True,
        worker_factory=make_worker,
        camera_lister=_lister,
    )
    qtbot.addWidget(win)
    win.participant_screen.nim_input.setText("220777")
    win.participant_screen.name_input.setText("Citra")
    win.participant_screen.height_input.setText("164")
    win.participant_screen.continue_button.click()

    assert workers[0].isRunning() is True
    events.clear()

    win.prep_screen.refresh_cameras_button.click()

    assert events == [
        "worker_stop",
        "list_cameras(running=False)",
        "worker_start",
    ]
    assert workers[0].isRunning() is True
    win.close()


def test_prep_screen_worker_error_resets_precheck_and_camera_switch_restarts_worker(
    qtbot, tmp_path: Path
):
    cfg = load_config(base_dir=tmp_path)
    db = Database(cfg.db_path)
    db.initialize()
    workers: list[_FakeVisionWorker] = []

    def make_worker(c):
        w = _FakeVisionWorker(c)
        workers.append(w)
        return w

    cameras = [
        SimpleNamespace(index=0, name="Webcam Laptop (DSHOW)"),
        SimpleNamespace(index=1, name="iPhone DroidCam (DSHOW)"),
    ]
    win = MainWindow(
        cfg,
        db,
        start_camera=True,
        worker_factory=make_worker,
        camera_lister=lambda: cameras,
    )
    qtbot.addWidget(win)
    win.participant_screen.nim_input.setText("220888")
    win.participant_screen.name_input.setText("Budi")
    win.participant_screen.height_input.setText("170")
    win.participant_screen.continue_button.click()

    worker = workers[0]
    assert win.stacked_widget.currentWidget() is win.prep_screen
    assert worker.isRunning() is True
    assert worker.started_count == 1

    # Seed live video frame and green precheck readiness on PrepScreen
    worker.frame_ready.emit(QImage(320, 180, QImage.Format_RGB888))
    win.test_screen.video_canvas.set_frame(QImage(320, 180, QImage.Format_RGB888))
    worker.precheck_updated.emit(
        PrecheckStatus(
            full_body_visible=True,
            centered=True,
            scale_ok=True,
            lighting_ok=True,
            aruco_visible=None,
            ready=True,
            messages=("Siap kalibrasi.",),
        )
    )
    assert win.prep_screen.start_calibration_button.isEnabled() is True
    assert win.prep_screen.body_status_pill.property("statusVariant") == "ok"
    assert win.prep_screen.video_canvas._pixmap is not None
    assert win.test_screen.video_canvas._pixmap is not None

    # Worker fails on camera 0 while still on PrepScreen
    worker.running = False
    worker.error_occurred.emit("Kamera indeks 0 tidak dapat dibuka.")

    assert win.stacked_widget.currentWidget() is win.prep_screen
    assert win.error_banner.isHidden() is False
    assert win.prep_screen.start_calibration_button.isEnabled() is False
    assert win.prep_screen.body_status_pill.property("statusVariant") == "neutral"
    assert "menunggu" in win.prep_screen.body_status_pill.text().lower()
    assert win.prep_screen.video_canvas._pixmap is None
    assert win.test_screen.video_canvas._pixmap is None

    # Switching camera index to 1 automatically clears error banner and restarts worker
    win.prep_screen.camera_combo.setCurrentIndex(1)
    assert win.error_banner.isHidden() is True
    assert worker.isRunning() is True
    assert worker.started_count == 2
    assert worker.configured_calls[-1][0] == 1
    assert worker.precheck_calls[-1] == (170.0, "camera_pose", win.target_steps)
    win.close()


def test_mainwindow_polish_nav_tab_worker_stop_empty_export_and_startup_error(
    qtbot, tmp_path: Path, monkeypatch
):
    import app.main as app_main

    cfg = load_config(base_dir=tmp_path)
    db = Database(cfg.db_path)
    db.initialize()
    workers: list[_FakeVisionWorker] = []

    def make_worker(c):
        w = _FakeVisionWorker(c)
        workers.append(w)
        return w

    win = MainWindow(
        cfg,
        db,
        start_camera=True,
        worker_factory=make_worker,
        camera_lister=lambda: [],
    )
    qtbot.addWidget(win)
    win.participant_screen.nim_input.setText("220901")
    win.participant_screen.name_input.setText("Dian")
    win.participant_screen.height_input.setText("166")
    win.participant_screen.continue_button.click()

    worker = workers[0]
    assert worker.isRunning() is True

    # Returning to ParticipantScreen stops running VisionWorker
    win.show_participant()
    assert win.stacked_widget.currentWidget() is win.participant_screen
    assert worker.isRunning() is False
    stop_count_before = worker.stop_calls

    # Enter TestScreen and click active "3. Tes FST" tab -> stays checked
    win.show_prep()
    assert worker.isRunning() is True
    win.prep_screen.override_checkbox.setChecked(True)
    win.prep_screen.start_calibration_button.click()
    assert win.stacked_widget.currentWidget() is win.test_screen
    assert win.nav_test_btn.isChecked() is True
    win.nav_test_btn.click()
    assert win.stacked_widget.currentWidget() is win.test_screen
    assert win.nav_test_btn.isChecked() is True

    # Cancel back to PrepScreen, then return to ParticipantScreen again
    win.test_screen.cancel_button.click()
    win.show_participant()
    assert worker.isRunning() is False
    assert worker.stop_calls > stop_count_before

    # Empty HistoryScreen export shows error banner variant (not green success)
    win.show_history()
    assert win.history_screen.export_csv() is None
    assert win.history_screen.status_banner.isHidden() is False
    assert win.history_screen.status_banner.property("statusVariant") == "error"
    assert win.history_screen.export_xlsx() is None
    assert win.history_screen.status_banner.property("statusVariant") == "error"
    win.close()

    # app.main startup error logs to app.log and shows Indonesian QMessageBox.critical
    ro_cfg = load_config(base_dir=tmp_path / "ro_app")
    alerts: list[tuple[str, str]] = []
    monkeypatch.setattr(app_main, "load_config", lambda: ro_cfg)
    monkeypatch.setattr(
        app_main.Database,
        "initialize",
        lambda _self: (_ for _ in ()).throw(PermissionError("directory is read-only")),
    )
    monkeypatch.setattr(
        QMessageBox,
        "critical",
        lambda _parent, title, text: alerts.append((title, text)) or QMessageBox.StandardButton.Ok,
    )
    assert app_main.main(start_camera=False, show_window=False) == 1
    assert len(alerts) == 1
    assert "data\\logs\\app.log" in alerts[0][1]
    assert "gagal" in alerts[0][0].lower()
    log_file = ro_cfg.logs_dir / "app.log"
    assert log_file.exists()
    assert "PermissionError" in log_file.read_text(encoding="utf-8")

    # Even if ensure_data_dirs fails on read-only media, QMessageBox.critical still fires
    alerts.clear()
    ro_cfg2 = load_config(base_dir=tmp_path / "ro_app_2")
    monkeypatch.setattr(app_main, "load_config", lambda: ro_cfg2)
    monkeypatch.setattr(
        type(ro_cfg2),
        "ensure_data_dirs",
        lambda _self: (_ for _ in ()).throw(PermissionError("cannot create data dir")),
    )
    assert app_main.main(start_camera=False, show_window=False) == 1
    assert len(alerts) == 1
    assert "data\\logs\\app.log" in alerts[0][1]


def _ready_precheck() -> PrecheckStatus:
    return PrecheckStatus(
        full_body_visible=True,
        centered=True,
        scale_ok=True,
        lighting_ok=True,
        aruco_visible=None,
        ready=True,
        messages=("Posisi siap.",),
    )


def test_prep_screen_auto_start_default_manual_countdown_overlay_and_instant_manual_click(
    qtbot, tmp_path: Path
):
    cfg = load_config(base_dir=tmp_path)
    db = Database(cfg.db_path)
    db.initialize()
    workers: list[_FakeVisionWorker] = []

    win = MainWindow(
        cfg,
        db,
        start_camera=True,
        worker_factory=lambda c: workers.append(_FakeVisionWorker(c)) or workers[-1],
        camera_lister=lambda: [],
    )
    qtbot.addWidget(win)
    win.participant_screen.nim_input.setText("220701")
    win.participant_screen.name_input.setText("Rina")
    win.participant_screen.height_input.setText("164")
    win.participant_screen.continue_button.click()

    worker = workers[0]
    prep = win.prep_screen
    assert prep.manual_start_radio.isChecked() is True
    assert prep.is_auto_start_enabled() is False
    assert prep.auto_countdown_overlay.isHidden() is True
    assert prep.auto_disarmed_banner.isHidden() is True
    assert prep.rearm_auto_button.isHidden() is True
    assert worker.auto_start_enabled_calls[-1] is False

    # Switch to Otomatis -> notifies worker and keeps start button functional
    mode_events: list[bool] = []
    prep.auto_start_mode_changed.connect(mode_events.append)
    prep.auto_start_radio.setChecked(True)
    assert mode_events == [True]
    assert prep.is_auto_start_enabled() is True
    assert worker.auto_start_enabled_calls[-1] is True

    # Precheck ready + COUNTDOWN update reveals large overlay
    worker.precheck_updated.emit(_ready_precheck())
    worker.auto_start_updated.emit(
        AutoStartStatus(
            mode="auto",
            state="COUNTDOWN",
            remaining_s=2.8,
            countdown_sec=3,
            is_still=True,
            step_out_remaining_s=0.0,
            message="Posisi siap & diam! Kalibrasi otomatis dalam 3...",
        )
    )
    assert prep.auto_countdown_overlay.isHidden() is False
    assert "3" in prep.auto_countdown_overlay.text()
    assert prep.start_calibration_button.isEnabled() is True

    # Clicking Mulai Kalibrasi manually mid-countdown immediately transitions without double-trigger
    prep.start_calibration_button.click()
    assert win.stacked_widget.currentWidget() is win.test_screen
    assert worker.calibration_calls == 1
    win.close()


def test_auto_start_respects_mode_darurat_and_ignores_stale_or_out_of_context_triggers(
    qtbot, tmp_path: Path, monkeypatch
):
    cfg = load_config(base_dir=tmp_path)
    db = Database(cfg.db_path)
    db.initialize()
    workers: list[_FakeVisionWorker] = []

    win = MainWindow(
        cfg,
        db,
        start_camera=True,
        worker_factory=lambda c: workers.append(_FakeVisionWorker(c)) or workers[-1],
        camera_lister=lambda: [],
    )
    qtbot.addWidget(win)
    win.participant_screen.nim_input.setText("220702")
    win.participant_screen.name_input.setText("Tono")
    win.participant_screen.height_input.setText("172")
    win.participant_screen.continue_button.click()

    worker = workers[0]
    win.prep_screen.auto_start_radio.setChecked(True)
    assert worker.auto_start_enabled_calls[-1] is True

    # 1) Checking Mode Darurat disables auto-start and blocks triggered signals
    win.prep_screen.override_checkbox.setChecked(True)
    assert worker.auto_start_enabled_calls[-1] is False
    worker.auto_start_triggered.emit()
    assert win.stacked_widget.currentWidget() is win.prep_screen
    assert worker.calibration_calls == 0

    # Unchecking Mode Darurat restores auto mode
    win.prep_screen.override_checkbox.setChecked(False)
    assert worker.auto_start_enabled_calls[-1] is True

    # 2) Stale trigger and SettingsDialog open/close pause+restore auto-start
    win._settings_open = True
    worker.auto_start_triggered.emit()
    assert win.stacked_widget.currentWidget() is win.prep_screen
    assert worker.calibration_calls == 0
    win._settings_open = False

    def _fake_settings_exec(dlg_self):
        assert win._settings_open is True
        assert worker.auto_start_paused_calls[-1] is True
        worker.auto_start_triggered.emit()  # ignored while modal SettingsDialog is open
        return QDialog.DialogCode.Rejected

    monkeypatch.setattr(SettingsDialog, "exec", _fake_settings_exec)
    enabled_len_before = len(worker.auto_start_enabled_calls)
    win.open_settings_dialog()
    assert win._settings_open is False
    assert worker.calibration_calls == 0
    assert worker.auto_start_paused_calls[-2:] == [True, False]
    # SettingsDialog MUST pause without toggling set_auto_start_enabled
    assert len(worker.auto_start_enabled_calls) == enabled_len_before

    # Camera/rotation/mirror edits reset countdown cleanly
    reset_before_rot = worker.auto_start_reset_calls
    win.prep_screen.rotation_combo.setCurrentIndex(1)
    assert worker.auto_start_reset_calls == reset_before_rot + 1

    # 3) Stale trigger when NOT on PrepScreen (e.g., HistoryScreen) is ignored
    win.show_history()
    worker.auto_start_triggered.emit()
    assert win.stacked_widget.currentWidget() is win.history_screen
    assert worker.calibration_calls == 0

    # 4) Stale trigger when _test_locked is True is ignored
    win.show_prep()
    win._test_locked = True
    worker.auto_start_triggered.emit()
    assert win.stacked_widget.currentWidget() is win.prep_screen
    assert worker.calibration_calls == 0
    win._test_locked = False

    # 5) Valid trigger when armed & on PrepScreen starts calibration once
    play_calls: list[str] = []
    monkeypatch.setattr(win.audio_player, "play", lambda name: play_calls.append(name) or True)
    worker.auto_start_beep.emit(3)
    assert play_calls == ["siap_beep"]
    win.show_history()
    worker.auto_start_beep.emit(2)
    assert play_calls == ["siap_beep"]  # ignored off PrepScreen

    win.show_prep()
    worker.auto_start_triggered.emit()
    assert win.stacked_widget.currentWidget() is win.test_screen
    assert worker.calibration_calls == 1
    win.close()


def test_auto_start_disarms_on_fail_cancel_discard_and_rearms_via_button_or_save(
    qtbot, tmp_path: Path, monkeypatch
):
    cfg = load_config(base_dir=tmp_path)
    db = Database(cfg.db_path)
    db.initialize()
    workers: list[_FakeVisionWorker] = []

    win = MainWindow(
        cfg,
        db,
        start_camera=True,
        worker_factory=lambda c: workers.append(_FakeVisionWorker(c)) or workers[-1],
        camera_lister=lambda: [],
    )
    qtbot.addWidget(win)
    win.participant_screen.nim_input.setText("220703")
    win.participant_screen.name_input.setText("Sari")
    win.participant_screen.height_input.setText("160")
    win.participant_screen.continue_button.click()

    worker = workers[0]
    prep = win.prep_screen
    prep.auto_start_radio.setChecked(True)
    worker.auto_start_triggered.emit()
    assert win.stacked_widget.currentWidget() is win.test_screen

    # Calibration failed -> returns to PrepScreen and disarms auto-start
    worker.session_event.emit("calibration_failed")
    assert win.stacked_widget.currentWidget() is prep
    assert len(worker.disarm_calls) == 1

    # Disarmed AutoStartStatus shows banner + rearm button; clicking rearm calls worker.rearm_auto_start
    worker.auto_start_updated.emit(
        AutoStartStatus(
            mode="auto",
            state="DISARMED",
            remaining_s=0.0,
            countdown_sec=None,
            is_still=True,
            step_out_remaining_s=1.0,
            message="Kalibrasi gagal. Auto-start dijeda.",
        )
    )
    assert prep.auto_disarmed_banner.isHidden() is False
    assert prep.rearm_auto_button.isHidden() is False
    rearm_before = worker.rearm_calls
    prep.rearm_auto_button.click()
    assert worker.rearm_calls == rearm_before + 1

    # Cancel test -> returns to PrepScreen and calls disarm_auto_start AFTER _sync_worker_precheck
    prep.override_checkbox.setChecked(True)
    prep.start_calibration_button.click()
    prep.override_checkbox.setChecked(False)
    disarm_before = len(worker.disarm_calls)
    win.test_screen.cancel_button.click()
    assert win.stacked_widget.currentWidget() is prep
    assert len(worker.disarm_calls) == disarm_before + 1

    # Discard from Review -> returns to PrepScreen and disarms auto-start
    monkeypatch.setattr(QMessageBox, "question", lambda *args, **kwargs: QMessageBox.StandardButton.Yes)
    win.show_review(_dummy_summary())
    disarm_before_discard = len(worker.disarm_calls)
    win.review_screen.discard_button.click()
    assert win.stacked_widget.currentWidget() is prep
    assert len(worker.disarm_calls) == disarm_before_discard + 1

    # Saving completed review -> rearms for next test
    win.show_review(_dummy_summary())
    rearm_before_save = worker.rearm_calls
    win.review_screen.save_button.click()
    assert worker.rearm_calls == rearm_before_save + 1
    win.close()


def test_open_settings_dialog_preserves_disarmed_and_hides_countdown_overlay(
    qtbot, tmp_path: Path, monkeypatch
):
    from app.core.auto_start import AutoStartTracker

    cfg = load_config(base_dir=tmp_path)
    db = Database(cfg.db_path)
    db.initialize()
    workers: list[_FakeVisionWorker] = []

    win = MainWindow(
        cfg,
        db,
        start_camera=True,
        worker_factory=lambda c: workers.append(_FakeVisionWorker(c)) or workers[-1],
        camera_lister=lambda: [],
    )
    qtbot.addWidget(win)
    win.participant_screen.nim_input.setText("220704")
    win.participant_screen.name_input.setText("Lina")
    win.participant_screen.height_input.setText("163")
    win.participant_screen.continue_button.click()

    worker = workers[0]
    prep = win.prep_screen
    prep.auto_start_radio.setChecked(True)

    # Countdown overlay visible before Settings opens must hide while modal dialog runs
    worker.auto_start_updated.emit(
        AutoStartStatus(
            mode="auto",
            state="COUNTDOWN",
            remaining_s=2.5,
            countdown_sec=3,
            is_still=True,
            step_out_remaining_s=0.0,
            message="Kalibrasi otomatis dalam 3...",
        )
    )
    assert prep.auto_countdown_overlay.isHidden() is False

    tracker = AutoStartTracker(hold_duration_s=3.0, step_out_duration_s=1.0, settle_duration_s=0.4)
    tracker.set_enabled(True)
    tracker.disarm("Kalibrasi gagal")
    st_disarmed, _, _ = tracker.update(True, None, 0.0)
    worker.auto_start_updated.emit(st_disarmed)
    assert prep.auto_disarmed_banner.isHidden() is False
    initial_banner = prep.auto_disarmed_banner.text()

    disarm_len_before = len(worker.disarm_calls)
    overlays_hidden_inside: list[bool] = []

    def _fake_exec(dlg_self):
        overlays_hidden_inside.append(prep.auto_countdown_overlay.isHidden())
        tracker.set_paused(True)
        return QDialog.DialogCode.Rejected

    monkeypatch.setattr(SettingsDialog, "exec", _fake_exec)
    win.open_settings_dialog()
    assert overlays_hidden_inside == [True]
    assert len(worker.disarm_calls) == disarm_len_before  # did NOT re-disarm by scraping UI text!
    tracker.set_paused(False)
    st_after, _, _ = tracker.update(True, None, 1.0)
    worker.auto_start_updated.emit(st_after)
    assert prep.auto_disarmed_banner.text() == initial_banner
    assert prep.auto_disarmed_banner.text().count("Auto-start dijeda") == 1
    win.close()


def test_prep_screen_radio_and_checkbox_indicators_render_visibly(qtbot):
    from PySide6.QtGui import QImage
    from PySide6.QtWidgets import QApplication
    from app.config import load_config
    from app.ui.screens.prep_screen import PrepScreen
    from app.ui.styles import CLINICAL_STYLESHEET

    prep = PrepScreen(load_config())
    prep.setStyleSheet(CLINICAL_STYLESHEET)
    prep.resize(1200, 760)
    qtbot.addWidget(prep)
    prep.show()
    qtbot.waitExposed(prep)
    QApplication.processEvents()

    def _grab_pixels(widget):
        img = (
            widget.parentWidget()
            .grab(widget.geometry())
            .toImage()
            .convertToFormat(QImage.Format.Format_ARGB32)
        )
        return img

    def _indicator_stats(img, max_x=32):
        teal_coords = []
        dark_outline_count = 0
        for y in range(img.height()):
            for x in range(min(max_x, img.width())):
                c = img.pixelColor(x, y)
                r, g, b = c.red(), c.green(), c.blue()
                if abs(r - 15) <= 25 and abs(g - 118) <= 25 and abs(b - 110) <= 25:
                    teal_coords.append((x, y))
                if max(r, g, b) <= 165:
                    dark_outline_count += 1
        return teal_coords, dark_outline_count

    # 1. Background behind unchecked radio on white #Card must stay white (transparent control, not #F4F7FA bar)
    auto_img = _grab_pixels(prep.auto_start_radio)
    corner_bg = auto_img.pixelColor(auto_img.width() - 4, 2)
    assert (corner_bg.red(), corner_bg.green(), corner_bg.blue()) == (255, 255, 255)

    # 2. Unchecked radio and checkbox must have visible slate borders inside indicator box
    _, auto_outline = _indicator_stats(auto_img)
    assert auto_outline >= 15

    override_unchecked_img = _grab_pixels(prep.override_checkbox)
    _, override_outline = _indicator_stats(override_unchecked_img)
    assert override_outline >= 15

    # 3. Checked radio (manual_start_radio default) must show unmistakable #0F766E teal indicator
    manual_img = _grab_pixels(prep.manual_start_radio)
    manual_teal, _ = _indicator_stats(manual_img)
    assert len(manual_teal) >= 15

    # 4. Checked checkbox must show both #0F766E teal fill/accent AND visible white checkmark contrast inside it
    prep.override_checkbox.setChecked(True)
    QApplication.processEvents()
    override_checked_img = _grab_pixels(prep.override_checkbox)
    cb_teal, _ = _indicator_stats(override_checked_img)
    assert len(cb_teal) >= 20
    min_x = min(x for x, _ in cb_teal)
    max_x = max(x for x, _ in cb_teal)
    min_y = min(y for _, y in cb_teal)
    max_y = max(y for _, y in cb_teal)
    bright_inside = sum(
        1
        for y in range(min_y + 2, max(min_y + 2, max_y - 1))
        for x in range(min_x + 2, max(min_x + 2, max_x - 1))
        if min(
            override_checked_img.pixelColor(x, y).red(),
            override_checked_img.pixelColor(x, y).green(),
            override_checked_img.pixelColor(x, y).blue(),
        )
        >= 230
    )
    assert bright_inside >= 6
    prep.close()


def test_prep_screen_sticky_mirror_banner_quick_flip_button_and_wrong_id(
    qtbot, tmp_path: Path
):
    cfg = load_config(base_dir=tmp_path)
    db = Database(cfg.db_path)
    db.initialize()
    workers: list[_FakeVisionWorker] = []

    win = MainWindow(
        cfg,
        db,
        start_camera=True,
        worker_factory=lambda c: workers.append(_FakeVisionWorker(c)) or workers[-1],
        camera_lister=lambda: [],
    )
    qtbot.addWidget(win)
    win.participant_screen.nim_input.setText("220801")
    win.participant_screen.name_input.setText("Budi")
    win.participant_screen.height_input.setText("170")
    win.participant_screen.continue_button.click()

    worker = workers[0]
    prep = win.prep_screen
    prep.aruco_radio.setChecked(True)
    assert "kamera depan" in prep.mirror_hint_label.text().lower()
    assert "mirror" in prep.mirror_checkbox.toolTip().lower()

    mirrored_status = PrecheckStatus(
        full_body_visible=True,
        centered=True,
        scale_ok=True,
        lighting_ok=True,
        aruco_visible=False,
        ready=False,
        messages=(
            "Marker ArUco terdeteksi terbalik cermin (umum pada kamera depan/DroidCam). "
            "Klik 'Aktifkan Cermin Horizontal Sekarang' atau pakai kamera belakang / matikan Mirror di DroidCam (pastikan kertas cetak tidak terbalik).",
        ),
        aruco_issue="mirrored",
        aruco_detected_id=0,
    )
    not_found_status = PrecheckStatus(
        full_body_visible=True,
        centered=True,
        scale_ok=True,
        lighting_ok=True,
        aruco_visible=False,
        ready=False,
        messages=("Marker ArUco belum terdeteksi. Pastikan kartu ArUco menghadap kamera.",),
    )
    detected_status = PrecheckStatus(
        full_body_visible=True,
        centered=True,
        scale_ok=True,
        lighting_ok=True,
        aruco_visible=True,
        ready=True,
        messages=("Posisi tubuh, jarak, dan pencahayaan siap. Tekan Mulai Kalibrasi.",),
    )
    wrong_id_status = PrecheckStatus(
        full_body_visible=True,
        centered=True,
        scale_ok=True,
        lighting_ok=True,
        aruco_visible=False,
        ready=False,
        messages=(
            "Marker ArUco salah ID (terdeteksi ID 5, dibutuhkan ID 0). "
            "Cetak ulang dari app/assets/aruco_marker_14cm.pdf.",
        ),
        aruco_issue="wrong_id",
        aruco_detected_id=5,
    )

    # 1. Mirrored frame with mirror_checkbox=False -> warn pill, sticky banner, button to enable mirror
    prep.auto_start_radio.setChecked(True)
    worker.precheck_updated.emit(mirrored_status)
    assert prep.aruco_status_pill.text() == "Marker ArUco: Terbalik (Mirror)"
    assert prep.aruco_status_pill.property("statusVariant") == "warn"
    assert prep.aruco_mirror_banner.isHidden() is False
    assert prep.flip_mirror_button.isHidden() is False
    assert prep.flip_mirror_button.text() == "Aktifkan Cermin Horizontal Sekarang"
    assert prep.start_calibration_button.isEnabled() is False
    assert prep.auto_countdown_overlay.isHidden() is True

    # 2. Sticky latch: subsequent not_found frame (user leaning to click) keeps banner & button visible
    worker.precheck_updated.emit(not_found_status)
    assert prep.aruco_status_pill.text() == "Marker ArUco: Terbalik (Mirror)"
    assert prep.aruco_mirror_banner.isHidden() is False
    assert prep.flip_mirror_button.isHidden() is False

    # 3. Mode Darurat enables Start while keeping mirror warning & button visible
    prep.override_checkbox.setChecked(True)
    assert prep.start_calibration_button.isEnabled() is True
    assert prep.aruco_mirror_banner.isHidden() is False
    assert prep.flip_mirror_button.isHidden() is False
    prep.override_checkbox.setChecked(False)

    # 4. Clicking quick button toggles mirror=True, clears latch, reconfigures worker & resets countdown
    resets_before = worker.auto_start_reset_calls
    prep.flip_mirror_button.click()
    assert prep.mirror_checkbox.isChecked() is True
    assert prep.aruco_mirror_banner.isHidden() is True
    assert prep.flip_mirror_button.isHidden() is True
    assert worker.configured_calls[-1][2:] == (True, "camera_aruco")
    assert worker.auto_start_reset_calls > resets_before

    # 5. Mirrored while mirror_checkbox=True adapts button text & turns mirror OFF on click
    worker.precheck_updated.emit(mirrored_status)
    assert prep.flip_mirror_button.text() == "Matikan Cermin Horizontal"
    prep.flip_mirror_button.click()
    assert prep.mirror_checkbox.isChecked() is False
    assert prep.aruco_mirror_banner.isHidden() is True

    # 6. Normal detection clears latched mirror warning
    worker.precheck_updated.emit(mirrored_status)
    worker.precheck_updated.emit(detected_status)
    assert prep.aruco_status_pill.text() == "Marker ArUco: Terdeteksi"
    assert prep.aruco_status_pill.property("statusVariant") == "ok"
    assert prep.aruco_mirror_banner.isHidden() is True
    assert prep.flip_mirror_button.isHidden() is True

    # 7. Wrong ID clears mirror latch and shows Salah ID pill
    worker.precheck_updated.emit(mirrored_status)
    worker.precheck_updated.emit(wrong_id_status)
    assert prep.aruco_status_pill.text() == "Marker ArUco: Salah ID (ID 5)"
    assert prep.aruco_status_pill.property("statusVariant") == "warn"
    assert prep.aruco_mirror_banner.isHidden() is True
    assert prep.flip_mirror_button.isHidden() is True

    # 8. Switching sensor mode, changing rotation, clicking Refresh Kamera, or reset_precheck clears latch
    worker.precheck_updated.emit(mirrored_status)
    prep.pose_radio.setChecked(True)
    assert prep.aruco_mirror_banner.isHidden() is True
    assert prep.aruco_status_pill.text() == "Marker ArUco: Opsional (Mode Pose)"

    prep.aruco_radio.setChecked(True)
    worker.precheck_updated.emit(mirrored_status)
    prep.rotation_combo.setCurrentIndex(1)
    assert prep.aruco_mirror_banner.isHidden() is True

    worker.precheck_updated.emit(mirrored_status)
    prep.refresh_cameras_button.click()
    assert prep.aruco_mirror_banner.isHidden() is True

    worker.precheck_updated.emit(mirrored_status)
    prep.reset_precheck()
    assert prep.aruco_mirror_banner.isHidden() is True
    win.close()


def test_prep_screen_scrolls_mirror_banner_into_visible_viewport(qtbot, tmp_path: Path):
    from PySide6.QtWidgets import QApplication, QScrollArea

    cfg = load_config(base_dir=tmp_path)
    db = Database(cfg.db_path)
    db.initialize()
    workers: list[_FakeVisionWorker] = []

    win = MainWindow(
        cfg,
        db,
        start_camera=True,
        worker_factory=lambda c: workers.append(_FakeVisionWorker(c)) or workers[-1],
        camera_lister=lambda: [],
    )
    qtbot.addWidget(win)
    win.show()
    qtbot.waitExposed(win)

    win.participant_screen.nim_input.setText("220802")
    win.participant_screen.name_input.setText("Siti")
    win.participant_screen.height_input.setText("165")
    win.participant_screen.continue_button.click()
    QApplication.processEvents()

    prep = win.prep_screen
    scroll = prep.findChild(QScrollArea)
    assert scroll is not None
    prep.aruco_radio.setChecked(True)
    scroll.verticalScrollBar().setValue(0)
    QApplication.processEvents()

    mirrored_status = PrecheckStatus(
        full_body_visible=True,
        centered=True,
        scale_ok=True,
        lighting_ok=True,
        aruco_visible=False,
        ready=False,
        messages=(
            "Marker ArUco terdeteksi terbalik cermin (umum pada kamera depan/DroidCam). "
            "Klik 'Aktifkan Cermin Horizontal Sekarang' atau pakai kamera belakang / matikan Mirror di DroidCam (pastikan kertas cetak tidak terbalik).",
        ),
        aruco_issue="mirrored",
        aruco_detected_id=0,
    )
    workers[0].precheck_updated.emit(mirrored_status)
    QApplication.processEvents()

    vp_rect = scroll.viewport().rect()
    banner_pos = prep.aruco_mirror_banner.mapTo(
        scroll.viewport(), prep.aruco_mirror_banner.rect().center()
    )
    btn_pos = prep.flip_mirror_button.mapTo(
        scroll.viewport(), prep.flip_mirror_button.rect().center()
    )
    assert vp_rect.contains(banner_pos)
    assert vp_rect.contains(btn_pos)

    # Subsequent already-latched update must NOT hijack scrollbar if user scrolls up manually
    scroll.verticalScrollBar().setValue(0)
    workers[0].precheck_updated.emit(mirrored_status)
    QApplication.processEvents()
    assert scroll.verticalScrollBar().value() == 0
    win.close()


def test_prep_screen_ignores_stale_precheck_status_from_previous_mirror_state(
    qtbot, tmp_path: Path
):
    cfg = load_config(base_dir=tmp_path)
    db = Database(cfg.db_path)
    db.initialize()
    workers: list[_FakeVisionWorker] = []

    win = MainWindow(
        cfg,
        db,
        start_camera=True,
        worker_factory=lambda c: workers.append(_FakeVisionWorker(c)) or workers[-1],
        camera_lister=lambda: [],
    )
    qtbot.addWidget(win)
    win.participant_screen.nim_input.setText("220803")
    win.participant_screen.name_input.setText("Andi")
    win.participant_screen.height_input.setText("175")
    win.participant_screen.continue_button.click()

    worker = workers[0]
    prep = win.prep_screen
    prep.aruco_radio.setChecked(True)

    mirrored_from_unmirrored = PrecheckStatus(
        full_body_visible=True,
        centered=True,
        scale_ok=True,
        lighting_ok=True,
        aruco_visible=False,
        ready=False,
        messages=(
            "Marker ArUco terdeteksi terbalik cermin (umum pada kamera depan/DroidCam). "
            "Klik 'Aktifkan Cermin Horizontal Sekarang' atau pakai kamera belakang / matikan Mirror di DroidCam (pastikan kertas cetak tidak terbalik).",
        ),
        aruco_issue="mirrored",
        aruco_detected_id=0,
        mirror_enabled=False,
    )
    worker.precheck_updated.emit(mirrored_from_unmirrored)
    assert prep.aruco_mirror_banner.isHidden() is False
    assert prep.flip_mirror_button.text() == "Aktifkan Cermin Horizontal Sekarang"

    # Click 1-click button -> mirror becomes True & banner hides
    prep.flip_mirror_button.click()
    assert prep.mirror_checkbox.isChecked() is True
    assert prep.aruco_mirror_banner.isHidden() is True

    # Stale queued frame generated BEFORE click (mirror_enabled=False) arrives after click -> MUST NOT re-latch!
    worker.precheck_updated.emit(mirrored_from_unmirrored)
    assert prep.aruco_mirror_banner.isHidden() is True
    assert prep.flip_mirror_button.isHidden() is True
    assert prep.aruco_status_pill.text() != "Marker ArUco: Terbalik (Mirror)"

    # Genuine mirrored status matching current mirror_enabled=True DOES show "Matikan Cermin Horizontal"
    mirrored_from_mirrored = PrecheckStatus(
        full_body_visible=True,
        centered=True,
        scale_ok=True,
        lighting_ok=True,
        aruco_visible=False,
        ready=False,
        messages=(
            "Marker ArUco terdeteksi terbalik cermin saat 'Cerminkan Horizontal' aktif. "
            "Klik 'Matikan Cermin Horizontal' agar orientasi kembali normal (pastikan kertas cetak tidak terbalik).",
        ),
        aruco_issue="mirrored",
        aruco_detected_id=0,
        mirror_enabled=True,
    )
    worker.precheck_updated.emit(mirrored_from_mirrored)
    assert prep.aruco_mirror_banner.isHidden() is False
    assert prep.flip_mirror_button.text() == "Matikan Cermin Horizontal"
    win.close()


def test_prep_screen_flip_mirror_button_stays_fixed_when_precheck_messages_change(
    qtbot, tmp_path: Path
):
    from PySide6.QtWidgets import QApplication

    cfg = load_config(base_dir=tmp_path)
    db = Database(cfg.db_path)
    db.initialize()
    workers: list[_FakeVisionWorker] = []

    win = MainWindow(
        cfg,
        db,
        start_camera=True,
        worker_factory=lambda c: workers.append(_FakeVisionWorker(c)) or workers[-1],
        camera_lister=lambda: [],
    )
    qtbot.addWidget(win)
    win.show()
    qtbot.waitExposed(win)

    win.participant_screen.nim_input.setText("220804")
    win.participant_screen.name_input.setText("Tia")
    win.participant_screen.height_input.setText("161")
    win.participant_screen.continue_button.click()
    QApplication.processEvents()

    prep = win.prep_screen
    prep.aruco_radio.setChecked(True)
    mirror_msg = (
        "Marker ArUco terdeteksi terbalik cermin (umum pada kamera depan/DroidCam). "
        "Klik 'Aktifkan Cermin Horizontal Sekarang' atau pakai kamera belakang / "
        "matikan Mirror di DroidCam (pastikan kertas cetak tidak terbalik)."
    )

    # Frame 1: only mirrored ArUco warning
    workers[0].precheck_updated.emit(
        PrecheckStatus(
            full_body_visible=True,
            centered=True,
            scale_ok=True,
            lighting_ok=True,
            aruco_visible=False,
            ready=False,
            messages=(mirror_msg,),
            aruco_issue="mirrored",
            aruco_detected_id=0,
            mirror_enabled=False,
        )
    )
    QApplication.processEvents()
    banner_y1 = prep.aruco_mirror_banner.y()
    btn_y1 = prep.flip_mirror_button.y()
    assert btn_y1 > prep.aruco_status_pill.y()
    assert prep.precheck_messages_label.y() > btn_y1

    # Frame 2: all 5 requirements fail simultaneously (long multi-line list)
    workers[0].precheck_updated.emit(
        PrecheckStatus(
            full_body_visible=False,
            centered=False,
            scale_ok=False,
            lighting_ok=False,
            aruco_visible=False,
            ready=False,
            messages=(
                "Pencahayaan terlalu gelap. Tambah lampu ruangan agar tubuh terlihat jelas.",
                "Seluruh tubuh dari bahu hingga pergelangan kaki harus terlihat jelas dan tidak terpotong.",
                "Posisi peserta kurang di tengah layar. Geser ke bagian tengah frame.",
                "Peserta terlalu dekat dengan kamera. Mundur lebih jauh agar tubuh tidak terpotong.",
                mirror_msg,
            ),
            aruco_issue="mirrored",
            aruco_detected_id=0,
            mirror_enabled=False,
        )
    )
    QApplication.processEvents()
    banner_y2 = prep.aruco_mirror_banner.y()
    btn_y2 = prep.flip_mirror_button.y()
    assert banner_y2 == banner_y1
    assert btn_y2 == btn_y1
    assert prep.precheck_messages_label.y() > btn_y2
    assert "terbalik cermin" not in prep.precheck_messages_label.text().lower()
    assert "pencahayaan terlalu gelap" in prep.precheck_messages_label.text().lower()

    # Frame 3: subsequent sticky not_found with 2 warnings keeps identical button Y
    workers[0].precheck_updated.emit(
        PrecheckStatus(
            full_body_visible=False,
            centered=True,
            scale_ok=True,
            lighting_ok=False,
            aruco_visible=False,
            ready=False,
            messages=(
                "Pencahayaan terlalu gelap. Tambah lampu ruangan agar tubuh terlihat jelas.",
                "Tubuh peserta belum terdeteksi. Pastikan seluruh badan menghadap kamera.",
            ),
            aruco_issue=None,
            aruco_detected_id=None,
            mirror_enabled=False,
        )
    )
    QApplication.processEvents()
    assert prep.aruco_mirror_banner.y() == banner_y1
    assert prep.flip_mirror_button.y() == btn_y1
    assert prep.precheck_messages_label.y() > btn_y1
    win.close()


def test_1366x768_125dpi_layout_keeps_start_calibration_visible_and_fits_viewport(
    qtbot, tmp_path: Path
):
    from PySide6.QtWidgets import QApplication

    cfg = load_config(base_dir=tmp_path)
    db = Database(cfg.db_path)
    db.initialize()
    win = MainWindow(cfg, db, start_camera=False)
    qtbot.addWidget(win)
    win.resize(1092, 560)
    win.show()
    qtbot.waitExposed(win)

    # Instantiate all 5 screens to verify combined QStackedWidget minimumSizeHint fits 1092x560
    win.participant_screen.nim_input.setText("220111")
    win.participant_screen.name_input.setText("Nadia")
    win.participant_screen.height_input.setText("165")
    assert win.participant_screen.validate_and_save() is True
    win.show_prep()
    _ = win.test_screen
    win.show_review(_dummy_summary())
    win.show_history()
    win.show_prep()
    QApplication.processEvents()

    hint = win.minimumSizeHint()
    assert hint.width() <= 920
    assert hint.height() <= 540
    assert win.minimumWidth() <= 920
    assert win.minimumHeight() <= 540

    prep = win.prep_screen
    assert not prep._ctrl_scroll.isAncestorOf(prep.start_calibration_button)
    top_left = prep.start_calibration_button.mapTo(prep, prep.start_calibration_button.rect().topLeft())
    bottom_right = prep.start_calibration_button.mapTo(prep, prep.start_calibration_button.rect().bottomRight())
    assert prep.rect().contains(top_left)
    assert prep.rect().contains(bottom_right)

    hs = win.history_screen
    fixed_col_sum = sum(hs.table.columnWidth(c) for c in (0, 1, 3, 4, 5, 6, 7))
    assert fixed_col_sum <= 530
    win.close()


def test_visual_preview_mirror_does_not_toggle_worker_cv_mirror_and_settings_persist(
    qtbot, tmp_path: Path, monkeypatch
):
    cfg = load_config(base_dir=tmp_path)
    db = Database(cfg.db_path)
    db.initialize()
    workers: list[_FakeVisionWorker] = []

    win = MainWindow(
        cfg,
        db,
        start_camera=True,
        worker_factory=lambda c: workers.append(_FakeVisionWorker(c)) or workers[-1],
        camera_lister=lambda: [],
    )
    qtbot.addWidget(win)
    win.participant_screen.nim_input.setText("220112")
    win.participant_screen.name_input.setText("Lia")
    win.participant_screen.height_input.setText("160")
    win.participant_screen.continue_button.click()

    prep = win.prep_screen
    worker = workers[0]
    prep.preview_mirror_checkbox.setChecked(True)
    assert prep.video_canvas.preview_mirror is True
    assert win.test_screen.video_canvas.preview_mirror is True
    assert worker.configured_calls[-1][2] is False  # CV mirror NOT toggled!

    def _fake_exec(dlg_self: SettingsDialog) -> int:
        dlg_self.protocol_combo.setCurrentIndex(dlg_self.protocol_combo.findData(100))
        dlg_self.mute_checkbox.setChecked(True)
        dlg_self.step_sensitivity_combo.setCurrentIndex(
            dlg_self.step_sensitivity_combo.findData("low_lift")
        )
        dlg_self.lens_profile_combo.setCurrentIndex(
            dlg_self.lens_profile_combo.findData("phone")
        )
        return int(QDialog.DialogCode.Accepted)

    monkeypatch.setattr(SettingsDialog, "exec", _fake_exec)
    win.open_settings_dialog()
    assert worker.step_sensitivity == "low_lift"
    assert worker.lens_profile == "phone"
    win.close()

    # Reopening MainWindow restores all persisted preferences from data/settings.json
    workers2: list[_FakeVisionWorker] = []
    win2 = MainWindow(
        cfg,
        db,
        start_camera=True,
        worker_factory=lambda c: workers2.append(_FakeVisionWorker(c)) or workers2[-1],
        camera_lister=lambda: [],
    )
    qtbot.addWidget(win2)
    assert win2.target_steps == 100
    assert win2.audio_player.is_muted is True
    assert win2.prep_screen.preview_mirror_checkbox.isChecked() is True
    assert win2.prep_screen.video_canvas.preview_mirror is True
    win2.close()


def test_camera_probing_guard_blocks_premature_worker_start_when_controls_change(
    qtbot, tmp_path: Path
):
    from PySide6.QtCore import QTimer

    cfg = load_config(base_dir=tmp_path)
    db = Database(cfg.db_path)
    db.initialize()
    workers: list[_FakeVisionWorker] = []
    probe_events: list[int] = []

    def _slow_lister():
        import time

        time.sleep(0.15)
        return [SimpleNamespace(index=0, name="Cam 0")]

    win = MainWindow(
        cfg,
        db,
        start_camera=True,
        worker_factory=lambda c: workers.append(_FakeVisionWorker(c)) or workers[-1],
        camera_lister=_slow_lister,
    )
    qtbot.addWidget(win)
    win.participant_screen.nim_input.setText("220113")
    win.participant_screen.name_input.setText("Bima")
    win.participant_screen.height_input.setText("172")

    # Toggle controls mid-probe -> MUST NOT call worker.start() while probing is active!
    def _mid_probe_toggle():
        assert win._camera_probing is True
        win.prep_screen.aruco_radio.setChecked(True)
        win.prep_screen.rotation_combo.setCurrentIndex(1)
        win.open_settings_dialog()
        probe_events.append(workers[0].started_count)

    from PySide6.QtWidgets import QDialog

    original_exec = SettingsDialog.exec
    SettingsDialog.exec = lambda self: int(QDialog.DialogCode.Accepted)
    try:
        QTimer.singleShot(40, _mid_probe_toggle)
        win.participant_screen.continue_button.click()
    finally:
        SettingsDialog.exec = original_exec

    assert probe_events == [0]
    assert workers[0].started_count == 1
    win.close()


def test_ready_countdown_overlay_error_audio_confirmations_and_three_review_save_flows(
    qtbot, tmp_path: Path, monkeypatch
):
    cfg = load_config(base_dir=tmp_path)
    db = Database(cfg.db_path)
    db.initialize()
    workers: list[_FakeVisionWorker] = []

    win = MainWindow(
        cfg,
        db,
        start_camera=True,
        worker_factory=lambda c: workers.append(_FakeVisionWorker(c)) or workers[-1],
        camera_lister=lambda: [],
    )
    qtbot.addWidget(win)

    played_cues: list[str] = []
    monkeypatch.setattr(win.audio_player, "play", lambda cue: played_cues.append(cue) or True)

    win.participant_screen.nim_input.setText("220114")
    win.participant_screen.name_input.setText("Tia")
    win.participant_screen.age_input.setText("22")
    win.participant_screen.gender_combo.setCurrentIndex(
        win.participant_screen.gender_combo.findData("P")
    )
    win.participant_screen.height_input.setText("162")
    win.participant_screen.continue_button.click()

    worker = workers[0]
    prep = win.prep_screen
    prep.aruco_radio.setChecked(True)
    worker.precheck_updated.emit(
        PrecheckStatus(
            full_body_visible=True,
            centered=True,
            scale_ok=True,
            lighting_ok=True,
            aruco_visible=False,
            ready=False,
            messages=("Kartu miring",),
            aruco_issue="rotated",
            aruco_detected_id=0,
        )
    )
    assert "Miring" in prep.aruco_status_pill.text()

    prep.override_checkbox.setChecked(True)
    prep.start_calibration_button.click()
    assert "Mata tetap terbuka" in win.test_screen.countdown_overlay.text()

    # READY_COUNTDOWN shows TUTUP MATA and disables manual_stop
    worker.live_metrics_updated.emit(
        LiveMetrics(
            state="READY_COUNTDOWN",
            step_count=0,
            target_steps=50,
            elapsed_s=0.0,
            calibration_remaining_s=5.2,
            yaw_deg=0.0,
            tilt_deg=0.0,
            sway_cm=0.0,
            rotation_direction="Netral",
            fallback_active=False,
            quality_warnings=(),
        )
    )
    assert "TUTUP MATA" in win.test_screen.countdown_overlay.text()
    assert win.test_screen.manual_stop_button.isEnabled() is False

    # calibration_failed and worker error during locked test both play "gagal"
    worker.session_event.emit("calibration_failed")
    assert played_cues[-1] == "gagal"

    prep.start_calibration_button.click()
    worker.error_occurred.emit("Kamera putus")
    assert played_cues[-1] == "gagal"

    # Cancel during RUNNING prompts confirmation: No keeps RUNNING, Yes cancels
    prep.start_calibration_button.click()
    worker.live_metrics_updated.emit(
        LiveMetrics(
            state="RUNNING",
            step_count=10,
            target_steps=50,
            elapsed_s=8.0,
            calibration_remaining_s=0.0,
            yaw_deg=-4.96,
            tilt_deg=0.0,
            sway_cm=0.0,
            rotation_direction="Netral",
            fallback_active=False,
            quality_warnings=(),
        )
    )
    assert "-4.96°" in win.test_screen.yaw_value_label.text()

    monkeypatch.setattr(QMessageBox, "question", lambda *args, **kwargs: QMessageBox.StandardButton.No)
    cancels_before = worker.cancel_calls
    win.test_screen.cancel_button.click()
    assert worker.cancel_calls == cancels_before
    assert win.stacked_widget.currentWidget() is win.test_screen

    monkeypatch.setattr(QMessageBox, "question", lambda *args, **kwargs: QMessageBox.StandardButton.Yes)
    win.test_screen.cancel_button.click()
    assert worker.cancel_calls == cancels_before + 1

    # Review: boundary angle +29.96°, age/gender shown, discard No aborts
    boundary_summary = _dummy_summary(
        target_steps=50,
        step_count=50,
        completion_status="completed",
        clinical_flag="Normal",
        final_yaw_deg=29.96,
        rotation_direction="Kanan",
    )
    win.show_review(boundary_summary)
    assert "+29.96°" in win.review_screen.yaw_value_label.text()
    assert "22" in win.review_screen.participant_summary_label.text()

    monkeypatch.setattr(QMessageBox, "question", lambda *args, **kwargs: QMessageBox.StandardButton.No)
    win.review_screen.discard_button.click()
    assert win.stacked_widget.currentWidget() is win.review_screen

    # Save action 1: Simpan & Ulangi Peserta Ini -> keeps participant, goes to PrepScreen
    win.review_screen.save_repeat_button.click()
    assert win.stacked_widget.currentWidget() is win.prep_screen
    assert win.active_participant is not None and win.active_participant.nim == "220114"

    # Save action 2: Simpan & Peserta Baru -> resets ParticipantScreen, goes to Screen 1
    win.show_review(boundary_summary)
    win.review_screen.save_new_button.click()
    assert win.stacked_widget.currentWidget() is win.participant_screen
    assert win.participant_screen.nim_input.text() == ""
    assert win.active_participant is None

    # Save action 3: Simpan & Lihat Riwayat -> saves 3rd row & opens HistoryScreen with dynamic export count
    win.participant_screen.nim_input.setText("220114")
    assert win.participant_screen.lookup_nim() is True
    win.show_review(boundary_summary)
    win.review_screen.save_button.click()
    assert win.stacked_widget.currentWidget() is win.history_screen
    assert len(SessionRepository(db).list_sessions()) == 3
    assert "22" in win.history_screen.detail_summary_label.text()
    win.history_screen.search_input.setText("220114")
    assert "3 Sesi" in win.history_screen.export_xlsx_button.text()
    win.close()


def test_styles_settings_coercion_and_dual_audience_tabs_and_viewport_fit(qtbot, tmp_path: Path):
    import json
    from app.data.settings_store import SettingsStore
    from app.models.domain import TimeseriesPoint
    from app.ui.screens.history_screen import HistoryScreen
    from app.ui.screens.review_screen import ReviewScreen
    from app.ui.screens.test_screen import TestScreen
    from app.ui.styles import clinical_flag_variant, format_clinical_angle_deg
    from app.ui.widgets.result_tabs import FukudaFloorMapWidget, ResultVisualizationTabs

    assert format_clinical_angle_deg(44.96, threshold_deg=45.0) == "+44.96°"
    assert format_clinical_angle_deg(-44.96, threshold_deg=45.0) == "-44.96°"
    assert clinical_flag_variant("Perlu Perhatian (Pergeseran)") == "warn"

    # Legacy v1 settings.json (50) migrates 1x to 100; v2 non-standard normalizes to 50 / 100
    s_path = tmp_path / "settings.json"
    s_path.write_text(json.dumps({"target_steps": 50}), encoding="utf-8")
    assert SettingsStore(s_path).load().target_steps == 100
    s_path.write_text(json.dumps({"settings_version": 2, "target_steps": 70}), encoding="utf-8")
    assert SettingsStore(s_path).load().target_steps == 50
    s_path.write_text(json.dumps({"settings_version": 2, "target_steps": 120}), encoding="utf-8")
    assert SettingsStore(s_path).load().target_steps == 100

    # FukudaFloorMapWidget and ResultVisualizationTabs render across all clinical cases
    fmap = FukudaFloorMapWidget()
    qtbot.addWidget(fmap)
    fmap.resize(420, 320)
    assert not fmap.grab().isNull()

    tabs = ResultVisualizationTabs()
    qtbot.addWidget(tabs)
    tabs.resize(520, 340)
    assert tabs.currentIndex() == 0
    assert tabs.count() == 3

    pts = (
        TimeseriesPoint(0.0, 0.0, 0.0, 0.0, 0),
        TimeseriesPoint(20.0, 12.0, 0.5, 4.0, 50),
    )
    for flag, yaw, lat, fwd, steps in (
        ("Normal", 12.0, 8.0, 14.0, 50),
        ("Perlu Perhatian (Pergeseran)", 10.0, 30.0, 40.0, 50),
        ("Deviasi Signifikan", 52.0, 90.0, 110.0, 100),
    ):
        s = replace(
            _dummy_summary(
                target_steps=steps,
                step_count=steps,
                completion_status="completed",
                clinical_flag=flag,
                final_yaw_deg=yaw,
                rotation_direction="Kanan",
            ),
            est_lateral_shift_cm=lat,
            est_forward_shift_cm=fwd,
            timeseries=pts,
        )
        tabs.set_result(s)
        assert not tabs.floor_map.grab().isNull()
        assert not tabs.metrics_chart.grab().isNull()
        assert "Estimasi" in tabs.clinical_details_label.text()

    # ReviewScreen fits 1366x768 @ 125% DPI viewport (1092, 560) cleanly without clipped save buttons
    rs = ReviewScreen()
    qtbot.addWidget(rs)
    rs.resize(1092, 560)
    rs.show()
    disp_summary = replace(
        _dummy_summary(
            target_steps=50,
            step_count=50,
            completion_status="completed",
            clinical_flag="Perlu Perhatian (Pergeseran)",
            final_yaw_deg=11.0,
            rotation_direction="Kanan",
        ),
        est_lateral_shift_cm=30.0,
        est_forward_shift_cm=40.0,
        timeseries=pts,
    )
    rs.set_review_data(disp_summary)
    qtbot.wait(20)
    assert rs.result_tabs.currentIndex() == 0
    assert "Pergeseran" in rs.interpretation_headline_label.text()
    for btn in (rs.save_new_button, rs.save_repeat_button, rs.save_button, rs.discard_button):
        bottom_right = btn.mapTo(rs, btn.rect().bottomRight())
        assert bottom_right.y() <= rs.height()

    # HistoryScreen preserves legacy DB clinical_flag while surfacing modern interpretation
    cfg = load_config(base_dir=tmp_path)
    db = Database(cfg.db_path)
    db.initialize()
    ParticipantRepository(db).upsert(
        Participant(nim="220999", full_name="Bima", age=23, gender="L", height_cm=172.0)
    )
    legacy_summary = replace(
        _dummy_summary(
            target_steps=50,
            step_count=50,
            completion_status="completed",
            clinical_flag="Normal",
            final_yaw_deg=9.0,
            rotation_direction="Kanan",
        ),
        est_lateral_shift_cm=60.0,
        est_forward_shift_cm=10.0,
    )
    SessionRepository(db).save_session("220999", legacy_summary)
    hs = HistoryScreen(cfg, db)
    qtbot.addWidget(hs)
    hs.refresh_sessions()
    assert hs.detail_flag_pill.text() == "Referensi: Normal"
    assert "Status tersimpan historis" in hs.detail_body_label.text()
    assert hs.detail_tabs.currentIndex() == 0

    # TestScreen defaults to 100 steps and uses strict 30° / 50 cm thresholds for both 50 and 100
    ts = TestScreen()
    qtbot.addWidget(ts)
    assert ts.step_counter_label.text() == "0 / 100"
    assert "100 langkah" in ts.protocol_hint_label.text()
    assert "30°" in ts.protocol_hint_label.text() and "50 cm" in ts.protocol_hint_label.text()
    ts.set_target_steps(50)
    assert "50 langkah" in ts.protocol_hint_label.text()
    assert "30°" in ts.protocol_hint_label.text() and "50 cm" in ts.protocol_hint_label.text()


def test_prep_screen_camera_combo_displays_real_names_tooltips_and_forwards_backend(
    qtbot, tmp_path
):
    import json
    from PySide6.QtCore import Qt

    from app.core.camera import CameraDevice

    cfg = load_config(base_dir=tmp_path)
    db = Database(cfg.db_path)
    db.initialize()

    backend_calls: list[str] = []

    class _BackendTrackingWorker(_FakeVisionWorker):
        def set_camera_backend(self, backend: str) -> None:
            backend_calls.append(backend)

    workers: list[_BackendTrackingWorker] = []

    def _make_worker(c):
        w = _BackendTrackingWorker(c)
        workers.append(w)
        return w

    cameras = [
        CameraDevice(index=0, name="0 · DroidCam Video", backend="MSMF"),
        CameraDevice(index=1, name="1 · V2157 (Windows Virtual Camera)", backend="MSMF"),
    ]
    win = MainWindow(
        config=cfg,
        db=db,
        start_camera=False,
        worker_factory=_make_worker,
        camera_lister=lambda: cameras,
    )
    qtbot.addWidget(win)

    ps = win.participant_screen
    ps.nim_input.setText("220555")
    ps.name_input.setText("Nadia")
    ps.age_input.setText("24")
    ps.height_input.setText("165")
    ps.continue_button.click()

    prep = win.prep_screen
    qtbot.waitUntil(lambda: prep.camera_combo.count() == 2, timeout=4000)

    assert prep.camera_combo.itemText(0) == "0 · DroidCam Video"
    assert prep.camera_combo.itemText(1) == "1 · V2157 (Windows Virtual Camera)"
    assert prep.camera_combo.itemData(0) == 0
    assert prep.camera_combo.itemData(1) == 1
    assert prep.camera_combo.itemData(1, Qt.ItemDataRole.ToolTipRole) == (
        "1 · V2157 (Windows Virtual Camera)"
    )
    assert prep.camera_combo.toolTip() == "0 · DroidCam Video"
    assert prep.selected_camera_backend() == "MSMF"
    assert backend_calls[-1] == "MSMF"

    prep.camera_combo.setCurrentIndex(1)
    assert prep.camera_combo.toolTip() == "1 · V2157 (Windows Virtual Camera)"
    assert prep.selected_camera_backend() == "MSMF"
    assert backend_calls[-1] == "MSMF"

    saved = json.loads((cfg.data_dir / "settings.json").read_text(encoding="utf-8"))
    assert saved["camera_index"] == 1
    assert "camera_name" not in saved
    win.close()






