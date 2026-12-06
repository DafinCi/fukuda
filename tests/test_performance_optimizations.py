"""Tests verifying startup lazy loading, layout stability, and main-thread responsiveness."""

from pathlib import Path
import subprocess
import sys
import threading
import time
from types import SimpleNamespace

from PySide6.QtCore import Qt, QTimer
from PySide6.QtGui import QImage
from PySide6.QtWidgets import QLabel

from app.config import load_config
from app.data.database import Database, ParticipantRepository, SessionRepository
from app.models.domain import Participant, TestSummary, TimeseriesPoint
from app.ui.main_window import MainWindow
from app.ui.styles import set_status_variant
from app.ui.widgets.video_canvas import VideoCanvas


def _sample_summary(step_count: int = 50, final_yaw_deg: float = -12.0) -> TestSummary:
    return TestSummary(
        sensor_mode="camera_pose",
        completion_status="completed",
        target_steps=50,
        step_count=step_count,
        duration_s=35.0,
        cadence_spm=85.7,
        final_yaw_deg=final_yaw_deg,
        max_abs_yaw_deg=abs(final_yaw_deg) + 2.0,
        rotation_direction="Kiri" if final_yaw_deg < -5.0 else "Netral",
        clinical_flag="Normal",
        mean_tilt_deg=0.5,
        mean_abs_tilt_deg=1.0,
        max_abs_tilt_deg=2.0,
        sway_range_cm=4.0,
        sway_rms_cm=1.2,
        est_lateral_shift_cm=-1.5,
        est_forward_shift_cm=10.0,
        quality_notes="",
        timeseries=(
            TimeseriesPoint(0.0, 0.0, 0.0, 0.0, 0),
            TimeseriesPoint(5.0, final_yaw_deg, 0.5, -1.0, step_count),
        ),
    )


def test_startup_main_window_defers_heavy_modules_and_secondary_screens(tmp_path: Path):
    """Startup to first paint must not import mediapipe, cv2, openpyxl, or QtMultimedia."""
    script = f"""
import os, sys
from pathlib import Path
os.environ["QT_QPA_PLATFORM"] = "offscreen"
from PySide6.QtWidgets import QApplication
import app.main
from app.config import load_config
from app.data.database import Database
from app.ui.main_window import MainWindow

app_inst = QApplication([])
cfg = load_config(base_dir=Path({str(tmp_path)!r}))
db = Database(cfg.db_path)
db.initialize()
win = MainWindow(config=cfg, db=db, start_camera=True, camera_lister=lambda: [])
win.show()

heavy = [
    m for m in ("mediapipe", "cv2", "openpyxl", "PySide6.QtMultimedia")
    if m in sys.modules
]
lazy_flags = (
    win._prep_screen is None,
    win._test_screen is None,
    win._review_screen is None,
    win._history_screen is None,
    win._worker is None,
    win.audio_player.is_loaded is False,
)
win.close()
db.close()
assert heavy == [], f"Unexpected eager heavy imports before first paint: {{heavy}}"
assert all(lazy_flags), f"Secondary screens/worker/audio were eagerly initialized: {{lazy_flags}}"
print("STARTUP_LAZY_OK")
"""
    res = subprocess.run(
        [sys.executable, "-W", "error", "-c", script],
        capture_output=True,
        text=True,
        timeout=30,
    )
    assert res.returncode == 0, res.stderr
    assert "STARTUP_LAZY_OK" in res.stdout


def test_set_status_variant_skips_redundant_repolish(qtbot, monkeypatch):
    lbl = QLabel("OK")
    qtbot.addWidget(lbl)
    polish_calls = 0
    style = lbl.style()
    orig_polish = style.polish

    def _spy_polish(widget):
        nonlocal polish_calls
        polish_calls += 1
        return orig_polish(widget)

    monkeypatch.setattr(style, "polish", _spy_polish)
    set_status_variant(lbl, "ok")
    set_status_variant(lbl, "ok")
    set_status_variant(lbl, "ok")
    assert polish_calls == 1

    set_status_variant(lbl, "warn")
    assert polish_calls == 2


def test_video_canvas_caches_scaled_pixmap_across_repeated_paints(qtbot):
    canvas = VideoCanvas()
    qtbot.addWidget(canvas)
    canvas.resize(640, 360)
    canvas.show()
    qtbot.waitExposed(canvas)

    canvas.set_frame(QImage(1280, 720, QImage.Format.Format_RGB888))
    canvas.grab()
    first_cached = canvas._scaled_pixmap
    assert first_cached is not None

    # Repeated paint at same size reuses cached scaled QPixmap
    canvas.grab()
    assert canvas._scaled_pixmap is first_cached

    # Resizing invalidates cache and regenerates scaled QPixmap
    canvas.resize(480, 320)
    canvas.grab()
    assert canvas._scaled_pixmap is not None
    assert canvas._scaled_pixmap is not first_cached


def test_participant_save_avoids_redundant_loaded_signal_and_stabilizes_badge(
    qtbot, tmp_path: Path
):
    cfg = load_config(base_dir=tmp_path)
    db = Database(cfg.db_path)
    db.initialize()
    win = MainWindow(cfg, db, start_camera=False)
    qtbot.addWidget(win)
    ps = win.participant_screen
    assert ps.session_badge_label.minimumWidth() >= 200

    loaded_events = []
    saved_events = []
    ps.participant_loaded.connect(loaded_events.append)
    ps.participant_saved.connect(saved_events.append)

    ps.nim_input.setText("fis777")
    ps.name_input.setText("Rudi")
    ps.height_input.setText("171")
    assert ps.validate_and_save() is True
    assert len(saved_events) == 1
    assert len(loaded_events) == 0
    win.close()


def test_camera_probing_runs_off_main_thread_without_freezing_event_loop(
    qtbot, tmp_path: Path
):
    cfg = load_config(base_dir=tmp_path)
    db = Database(cfg.db_path)
    db.initialize()

    probe_thread_ids: list[int] = []
    main_thread_id = threading.get_ident()

    def _slow_camera_lister():
        probe_thread_ids.append(threading.get_ident())
        time.sleep(0.14)
        return [
            SimpleNamespace(index=0, name="Camera 0 (DSHOW)"),
            SimpleNamespace(index=1, name="DroidCam (MSMF)"),
        ]

    ticks = 0
    timer = QTimer()
    timer.setInterval(15)

    def _on_tick():
        nonlocal ticks
        ticks += 1

    timer.timeout.connect(_on_tick)

    win = MainWindow(
        cfg,
        db,
        start_camera=False,
        camera_lister=_slow_camera_lister,
    )
    qtbot.addWidget(win)
    win.participant_screen.nim_input.setText("220911")
    win.participant_screen.name_input.setText("Dina")
    win.participant_screen.height_input.setText("162")

    timer.start()
    try:
        win.participant_screen.continue_button.click()
    finally:
        timer.stop()

    assert len(probe_thread_ids) == 1
    assert probe_thread_ids[0] != main_thread_id
    assert ticks >= 3
    assert win.prep_screen.camera_combo.count() == 2
    assert win.prep_screen.refresh_cameras_button.isEnabled() is True
    win.close()


def test_history_model_view_lazy_timeseries_numeric_sort_and_async_export(
    qtbot, tmp_path: Path, monkeypatch
):
    cfg = load_config(base_dir=tmp_path)
    db = Database(cfg.db_path)
    db.initialize()
    p_repo = ParticipantRepository(db)
    s_repo = SessionRepository(db)

    p_repo.upsert(Participant(nim="220001", full_name="Budi", age=21, gender="L", height_cm=170.0))
    p_repo.upsert(Participant(nim="220002", full_name="Ani", age=20, gender="P", height_cm=160.0))
    sid1 = s_repo.save_session("220001", _sample_summary(step_count=9, final_yaw_deg=-4.0), tested_at="2026-12-05T09:00:00")
    sid2 = s_repo.save_session("220002", _sample_summary(step_count=50, final_yaw_deg=-32.5), tested_at="2026-12-05T10:00:00")

    # list_sessions(include_timeseries=False) omits heavy timeseries JSON
    lightweight = s_repo.list_sessions(include_timeseries=False)
    assert len(lightweight) == 2
    assert all(len(rec.summary.timeseries) == 0 for rec in lightweight)

    win = MainWindow(cfg, db, start_camera=False)
    qtbot.addWidget(win)
    win.show_history()
    hs = win.history_screen

    # Only the selected row's timeseries is fetched lazily for detail_chart
    assert hs.table.rowCount() == 2
    assert len(hs.detail_chart.points) == 2
    assert list(hs._timeseries_cache.keys()) == [sid2]

    # Numeric sort on column 3 ("Langkah": 9 < 50, NOT lexicographical "50" < "9")
    hs.table.sortByColumn(3, Qt.SortOrder.AscendingOrder)
    assert hs._proxy_model.index(0, 3).data() == "9 / 50"
    assert hs._proxy_model.index(1, 3).data() == "50 / 50"
    assert sid1 != sid2

    # Off-main-thread export keeps GUI QTimer alive while exporting
    import app.ui.screens.history_screen as hs_mod

    export_threads: list[int] = []
    main_thread_id = threading.get_ident()
    orig_csv = hs_mod.export_sessions_csv

    def _slow_csv(sessions, target):
        export_threads.append(threading.get_ident())
        time.sleep(0.14)
        return orig_csv(sessions, target)

    monkeypatch.setattr(hs_mod, "export_sessions_csv", _slow_csv)

    ticks = 0
    timer = QTimer()
    timer.setInterval(15)

    def _on_tick():
        nonlocal ticks
        ticks += 1

    timer.timeout.connect(_on_tick)
    out_csv = tmp_path / "async_export.csv"
    timer.start()
    try:
        written = hs.export_csv(output_path=out_csv)
    finally:
        timer.stop()

    assert written == out_csv
    assert out_csv.exists()
    assert len(export_threads) == 1
    assert export_threads[0] != main_thread_id
    assert ticks >= 3
    assert hs.export_csv_button.isEnabled() is True
    assert hs.export_xlsx_button.isEnabled() is True
    win.close()
