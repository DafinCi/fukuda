"""MainWindow orchestrating all 5 FST clinical screens, audio cues, and VisionWorker."""

import inspect
from typing import Any, Callable

from PySide6.QtCore import Qt
from PySide6.QtGui import QCloseEvent, QImage
from PySide6.QtWidgets import (
    QCheckBox,
    QDialog,
    QDialogButtonBox,
    QFormLayout,
    QFrame,
    QHBoxLayout,
    QLabel,
    QMainWindow,
    QPushButton,
    QSpinBox,
    QStackedWidget,
    QVBoxLayout,
    QWidget,
)

from app.audio.cue_player import AudioCuePlayer
from app.config import AppConfig
from app.core.camera import CameraDevice, list_cameras
from app.data.database import Database, SessionRepository
from app.models.domain import AutoStartStatus, Participant, TestSummary
from app.ui.screens.history_screen import HistoryScreen
from app.ui.screens.participant_screen import ParticipantScreen
from app.ui.screens.prep_screen import PrepScreen
from app.ui.screens.review_screen import ReviewScreen
from app.ui.screens.test_screen import TestScreen
from app.ui.styles import CLINICAL_STYLESHEET
from app.workers.vision_worker import VisionWorker


class _ErrorBanner(QFrame):
    """Non-blocking dismissible Indonesian alert banner."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("ErrorBanner")
        layout = QHBoxLayout(self)
        layout.setContentsMargins(12, 8, 12, 8)
        layout.setSpacing(10)

        self._label = QLabel()
        self._label.setObjectName("ErrorBannerText")
        self._label.setWordWrap(True)
        self._dismiss_btn = QPushButton("Tutup")
        self._dismiss_btn.clicked.connect(self.hide)

        layout.addWidget(self._label, stretch=1)
        layout.addWidget(self._dismiss_btn)
        self.hide()

    def text(self) -> str:
        """Return currently displayed banner text."""
        return self._label.text()

    def show_message(self, message: str) -> None:
        """Display an error or retry notice without blocking the event loop."""
        self._label.setText(message)
        self.show()


class SettingsDialog(QDialog):
    """Modal settings dialog for configurable target steps and audio mute."""

    def __init__(
        self,
        *,
        target_steps: int,
        muted: bool,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.setWindowTitle("Pengaturan Tes FST")
        self.setMinimumWidth(340)

        layout = QVBoxLayout(self)
        layout.setSpacing(12)

        form = QFormLayout()
        self.target_steps_spin = QSpinBox()
        self.target_steps_spin.setRange(1, 500)
        self.target_steps_spin.setValue(int(target_steps))
        self.target_steps_spin.setSuffix(" langkah")

        self.mute_checkbox = QCheckBox("Bisukan semua aba-aba suara")
        self.mute_checkbox.setChecked(bool(muted))

        form.addRow("Target Langkah Default:", self.target_steps_spin)
        form.addRow("Audio Aba-aba:", self.mute_checkbox)
        layout.addLayout(form)

        buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel
        )
        buttons.button(QDialogButtonBox.StandardButton.Ok).setText("Simpan")
        buttons.button(QDialogButtonBox.StandardButton.Cancel).setText("Batal")
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)


def _instantiate_worker(
    worker_factory: Callable[..., Any],
    config: AppConfig,
) -> Any:
    """Invoke worker_factory with config when accepted, else zero-argument fallback."""
    try:
        sig = inspect.signature(worker_factory)
        params = list(sig.parameters.values())
    except (TypeError, ValueError):
        return worker_factory(config)

    if any(
        p.kind in (inspect.Parameter.POSITIONAL_ONLY, inspect.Parameter.POSITIONAL_OR_KEYWORD, inspect.Parameter.VAR_POSITIONAL)
        for p in params
    ):
        return worker_factory(config)
    return worker_factory()


class MainWindow(QMainWindow):
    """Top-level desktop window orchestrating the 5-screen Fukuda Stepping Test workflow."""

    def __init__(
        self,
        config: AppConfig,
        db: Database,
        start_camera: bool = True,
        worker_factory: Callable[..., Any] | None = None,
        camera_lister: Callable[[], list[CameraDevice]] | None = None,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self._config = config
        self._db = db
        self._session_repo = SessionRepository(db)
        self._start_camera = bool(start_camera)
        self._camera_lister = camera_lister
        self._cameras_loaded = False

        self.target_steps: int = int(config.target_steps)
        self.active_participant: Participant | None = None
        self._pending_summary: TestSummary | None = None
        self._pending_participant: Participant | None = None
        self._test_locked = False
        self._settings_open = False

        self.setWindowTitle("Fukuda Stepping Test (FST) — Alat Ukur Fisioterapi")
        self.resize(1180, 700)
        self.setMinimumSize(980, 640)
        self.setStyleSheet(CLINICAL_STYLESHEET)

        self.audio_player = AudioCuePlayer(config.audio_dir, parent=self)
        self.worker: Any | None = None
        if worker_factory is not None:
            self.worker = _instantiate_worker(worker_factory, config)
        elif self._start_camera:
            self.worker = VisionWorker(config=config, parent=self)

        self._build_ui()
        self._connect_signals()
        self._update_nav_state()

    def _build_ui(self) -> None:
        central = QWidget()
        root = QVBoxLayout(central)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)

        # Top navigation bar
        nav_bar = QFrame()
        nav_bar.setObjectName("TopNavBar")
        nav_layout = QHBoxLayout(nav_bar)
        nav_layout.setContentsMargins(16, 10, 16, 10)
        nav_layout.setSpacing(8)

        app_title = QLabel("Fukuda Stepping Test")
        app_title.setObjectName("AppTitle")
        nav_layout.addWidget(app_title)
        nav_layout.addSpacing(12)

        self.nav_participant_btn = self._make_nav_button("1. Peserta")
        self.nav_prep_btn = self._make_nav_button("2. Persiapan")
        self.nav_test_btn = self._make_nav_button("3. Tes FST")
        self.nav_review_btn = self._make_nav_button("4. Review")
        self.nav_history_btn = self._make_nav_button("5. Riwayat")

        self._nav_buttons = (
            self.nav_participant_btn,
            self.nav_prep_btn,
            self.nav_test_btn,
            self.nav_review_btn,
            self.nav_history_btn,
        )
        for btn in self._nav_buttons:
            nav_layout.addWidget(btn)

        nav_layout.addStretch(1)

        self.mute_button = QPushButton("Audio: Aktif")
        self.mute_button.setCheckable(True)
        self.settings_button = QPushButton("Pengaturan")
        nav_layout.addWidget(self.mute_button)
        nav_layout.addWidget(self.settings_button)
        root.addWidget(nav_bar)

        # Non-blocking error/retry banner container
        banner_wrap = QWidget()
        banner_layout = QVBoxLayout(banner_wrap)
        banner_layout.setContentsMargins(16, 8, 16, 0)
        banner_layout.setSpacing(0)
        self.error_banner = _ErrorBanner()
        banner_layout.addWidget(self.error_banner)
        root.addWidget(banner_wrap)

        # 5-screen stack
        self.stacked_widget = QStackedWidget()
        self.participant_screen = ParticipantScreen(self._db)
        self.prep_screen = PrepScreen(self._config)
        self.test_screen = TestScreen(target_steps=self.target_steps)
        self.review_screen = ReviewScreen()
        self.history_screen = HistoryScreen(self._config, self._db)

        for screen in (
            self.participant_screen,
            self.prep_screen,
            self.test_screen,
            self.review_screen,
            self.history_screen,
        ):
            self.stacked_widget.addWidget(screen)

        root.addWidget(self.stacked_widget, stretch=1)
        self.setCentralWidget(central)

    def _make_nav_button(self, label: str) -> QPushButton:
        btn = QPushButton(label)
        btn.setCheckable(True)
        btn.setProperty("navStep", True)
        return btn

    def _connect_signals(self) -> None:
        # Top nav & toolbar
        self.nav_participant_btn.clicked.connect(self.show_participant)
        self.nav_prep_btn.clicked.connect(self.show_prep)
        self.nav_test_btn.clicked.connect(self._on_nav_test_clicked)
        self.nav_review_btn.clicked.connect(self._on_nav_review_clicked)
        self.nav_history_btn.clicked.connect(self.show_history)
        self.mute_button.toggled.connect(self._on_mute_toggled)
        self.settings_button.clicked.connect(self.open_settings_dialog)

        # Screen 1: Participant
        self.participant_screen.participant_saved.connect(self._on_participant_saved)
        self.participant_screen.participant_loaded.connect(self._on_participant_saved)
        self.participant_screen.participant_cleared.connect(self._on_participant_cleared)
        self.participant_screen.continue_requested.connect(self._on_participant_continue)

        # Screen 2: Prep
        self.prep_screen.camera_config_changed.connect(self._on_camera_config_changed)
        self.prep_screen.refresh_cameras_requested.connect(self.refresh_cameras)
        self.prep_screen.start_calibration_requested.connect(self.start_calibration)
        self.prep_screen.auto_start_mode_changed.connect(self._on_auto_start_mode_changed)
        self.prep_screen.rearm_auto_start_requested.connect(self._on_rearm_auto_start_requested)
        self.prep_screen.override_checkbox.toggled.connect(self._on_override_toggled)
        self.prep_screen.back_requested.connect(self.show_participant)

        # Screen 3: Test
        self.test_screen.manual_stop_requested.connect(self._on_manual_stop)
        self.test_screen.cancel_requested.connect(self._on_cancel_test)

        # Screen 4: Review
        self.review_screen.save_requested.connect(self._on_save_review)
        self.review_screen.discard_requested.connect(self._on_discard_review)

        # Screen 5: History
        self.history_screen.session_deleted.connect(
            lambda _sid: self.participant_screen.refresh_session_badge()
        )

        # VisionWorker
        if self.worker is not None:
            self.worker.frame_ready.connect(self._on_frame_ready)
            self.worker.precheck_updated.connect(self.prep_screen.update_precheck)
            self.worker.auto_start_updated.connect(self._on_auto_start_updated)
            self.worker.auto_start_beep.connect(self._on_auto_start_beep)
            self.worker.auto_start_triggered.connect(self._on_auto_start_triggered)
            self.worker.live_metrics_updated.connect(self.test_screen.update_live_metrics)
            self.worker.session_event.connect(self._on_session_event)
            self.worker.summary_ready.connect(self.show_review)
            self.worker.error_occurred.connect(self._on_worker_error)

    def show_participant(self) -> None:
        """Navigate to Screen 1 (Participant registration/lookup)."""
        if self._test_locked:
            return
        self._stop_worker_if_running()
        self.stacked_widget.setCurrentWidget(self.participant_screen)
        self.participant_screen.refresh_session_badge()
        self._update_nav_state()

    def show_prep(self) -> None:
        """Navigate to Screen 2 (Pre-test setup) and start/sync VisionWorker."""
        if self._test_locked:
            return
        if self.active_participant is None:
            self.error_banner.show_message(
                "Simpan data peserta terlebih dahulu sebelum masuk ke layar Persiapan."
            )
            self.stacked_widget.setCurrentWidget(self.participant_screen)
            self._update_nav_state()
            return

        self.prep_screen.set_participant(self.active_participant, self.target_steps)
        self.prep_screen.reset_precheck()
        self.stacked_widget.setCurrentWidget(self.prep_screen)
        self._update_nav_state()

        if not self._cameras_loaded and (self._start_camera or self._camera_lister is not None):
            self._stop_worker_if_running()
            self._populate_cameras()

        self._sync_worker_precheck(ensure_running=self._start_camera)

    def show_review(self, summary: TestSummary) -> None:
        """Navigate to Screen 4 (Review) with locked TestSummary."""
        self._pending_summary = summary
        self._pending_participant = self.active_participant
        self._test_locked = False
        self._stop_worker_if_running()
        self.review_screen.set_review_data(summary, self._pending_participant)
        self.stacked_widget.setCurrentWidget(self.review_screen)
        self._update_nav_state()

    def show_history(self) -> None:
        """Navigate to Screen 5 (History) and refresh session records from SQLite."""
        if self._test_locked:
            return
        self._stop_worker_if_running()
        self.history_screen.clear_status()
        self.history_screen.refresh_sessions()
        self.stacked_widget.setCurrentWidget(self.history_screen)
        self._update_nav_state()

    def refresh_cameras(self) -> None:
        """Stop active capture, re-enumerate video devices, and restart VisionWorker."""
        self.error_banner.hide()
        self.prep_screen.reset_auto_start_ui()
        if self.worker is not None:
            self.worker.reset_auto_start_countdown()
        self._stop_worker_if_running()
        self._populate_cameras()
        self._sync_worker_precheck(ensure_running=self._start_camera)

    def start_calibration(self) -> None:
        """Transition from PrepScreen into 3-second calibration on TestScreen."""
        if self.active_participant is None:
            return
        self.error_banner.hide()
        self.prep_screen.reset_auto_start_ui()
        self._pending_summary = None
        self._pending_participant = None
        self._test_locked = True
        self.test_screen.show_calibrating(
            self.target_steps,
            self._config.calibration_duration_s,
        )
        self.stacked_widget.setCurrentWidget(self.test_screen)
        self._update_nav_state()

        self.audio_player.play("kalibrasi")
        if self.worker is not None:
            if self._start_camera and not self.worker.isRunning():
                self._sync_worker_precheck(ensure_running=True)
            self.worker.start_calibration()

    def set_target_steps(self, steps: int) -> None:
        """Update target step count across UI screens and active precheck."""
        resolved = int(steps)
        if resolved < 1:
            raise ValueError("Target langkah harus minimal 1.")
        self.target_steps = resolved
        self.prep_screen.set_target_steps(resolved)
        self.test_screen.set_target_steps(resolved)
        if (
            self.worker is not None
            and self.active_participant is not None
            and self.stacked_widget.currentWidget() is self.prep_screen
        ):
            self.worker.begin_precheck(
                self.active_participant.height_cm,
                self.prep_screen.selected_sensor_mode(),
                self.target_steps,
            )

    def _effective_auto_start_enabled(self) -> bool:
        return (
            self.prep_screen.is_auto_start_enabled()
            and not self.prep_screen.override_checkbox.isChecked()
            and not self._settings_open
        )

    def open_settings_dialog(self) -> None:
        """Open Settings dialog to adjust target_steps and audio mute."""
        was_disarmed = not self.prep_screen.auto_disarmed_banner.isHidden()
        disarm_text = self.prep_screen.auto_disarmed_banner.text()
        self._settings_open = True
        if self.worker is not None:
            self.worker.reset_auto_start_countdown()
            self.worker.set_auto_start_enabled(False)
        try:
            dialog = SettingsDialog(
                target_steps=self.target_steps,
                muted=self.audio_player.is_muted,
                parent=self,
            )
            if dialog.exec() == QDialog.DialogCode.Accepted:
                self.set_target_steps(dialog.target_steps_spin.value())
                self.mute_button.setChecked(dialog.mute_checkbox.isChecked())
        finally:
            self._settings_open = False
            if self.worker is not None and self.stacked_widget.currentWidget() is self.prep_screen:
                self.worker.set_auto_start_enabled(self._effective_auto_start_enabled())
                self.worker.reset_auto_start_countdown()
                if was_disarmed and self._effective_auto_start_enabled():
                    self.worker.disarm_auto_start(disarm_text)

    def _on_nav_test_clicked(self) -> None:
        self._update_nav_state()

    def _on_nav_review_clicked(self) -> None:
        if self._pending_summary is not None and not self._test_locked:
            self.stacked_widget.setCurrentWidget(self.review_screen)
        self._update_nav_state()

    def _on_mute_toggled(self, muted: bool) -> None:
        self.audio_player.set_muted(muted)
        self.mute_button.setText("Audio: Bisukan" if muted else "Audio: Aktif")

    def _on_participant_saved(self, participant: Participant) -> None:
        self.active_participant = participant
        self.prep_screen.set_participant(participant, self.target_steps)
        self.error_banner.hide()

    def _on_participant_cleared(self) -> None:
        self.active_participant = None
        self.prep_screen.set_participant(None, self.target_steps)

    def _on_participant_continue(self, participant: Participant) -> None:
        self.active_participant = participant
        if self.worker is not None:
            self.worker.rearm_auto_start()
        self.show_prep()

    def _on_auto_start_mode_changed(self, _enabled: bool) -> None:
        if self.worker is not None:
            self.worker.set_auto_start_enabled(self._effective_auto_start_enabled())

    def _on_override_toggled(self, checked: bool) -> None:
        if checked:
            self.prep_screen.reset_auto_start_ui()
        if self.worker is not None:
            self.worker.set_auto_start_enabled(self._effective_auto_start_enabled())

    def _on_rearm_auto_start_requested(self) -> None:
        self.prep_screen.reset_auto_start_ui()
        if self.worker is not None:
            self.worker.rearm_auto_start()

    def _on_auto_start_updated(self, status: object) -> None:
        if not isinstance(status, AutoStartStatus):
            return
        if (
            self._test_locked
            or self._settings_open
            or self.stacked_widget.currentWidget() is not self.prep_screen
        ):
            return
        self.prep_screen.update_auto_start(status)

    def _on_auto_start_beep(self, _sec: int) -> None:
        if (
            self._test_locked
            or self._settings_open
            or self.stacked_widget.currentWidget() is not self.prep_screen
            or not self._effective_auto_start_enabled()
        ):
            return
        self.audio_player.play("siap_beep")

    def _on_auto_start_triggered(self) -> None:
        if (
            self._test_locked
            or self._settings_open
            or self.active_participant is None
            or self.stacked_widget.currentWidget() is not self.prep_screen
            or not self._effective_auto_start_enabled()
        ):
            return
        self.start_calibration()

    def _on_camera_config_changed(
        self,
        camera_index: int,
        rotation_deg: int,
        mirror: bool,
        sensor_mode: str,
    ) -> None:
        if self.worker is None:
            return
        self.worker.reset_auto_start_countdown()
        if (
            self.stacked_widget.currentWidget() is self.prep_screen
            and self._start_camera
            and not self.worker.isRunning()
        ):
            self.error_banner.hide()
            if self.active_participant is not None:
                self._sync_worker_precheck(ensure_running=True)
                return
        self.worker.configure(camera_index, rotation_deg, mirror, sensor_mode)

    def _on_frame_ready(self, image: QImage) -> None:
        current = self.stacked_widget.currentWidget()
        if current is self.test_screen:
            self.test_screen.video_canvas.set_frame(image)
        elif current is self.prep_screen:
            self.prep_screen.video_canvas.set_frame(image)

    def _on_session_event(self, event: str) -> None:
        if event == "calibration_done":
            self.audio_player.play("mulai")
        elif event == "halfway":
            self.audio_player.play("setengah")
        elif event == "completed":
            self.audio_player.play("selesai")
        elif event == "calibration_failed":
            self.audio_player.stop_all()
            self._test_locked = False
            self.prep_screen.reset_precheck()
            self.stacked_widget.setCurrentWidget(self.prep_screen)
            self._update_nav_state()
            if self.worker is not None:
                self.worker.disarm_auto_start("Kalibrasi gagal")
            self.error_banner.show_message(
                "Kalibrasi gagal: pastikan seluruh tubuh terlihat jelas dan tetap diam selama 3 detik, lalu coba lagi."
            )

    def _on_manual_stop(self) -> None:
        if self.worker is not None:
            self.worker.stop_manual()

    def _on_cancel_test(self) -> None:
        self.audio_player.stop_all()
        if self.worker is not None:
            self.worker.cancel_test()
        self._test_locked = False
        self.show_prep()
        if self.worker is not None:
            self.worker.disarm_auto_start("Tes dibatalkan")

    def _on_save_review(self, examiner_notes: str) -> None:
        if self._pending_summary is None or self._pending_participant is None:
            self.error_banner.show_message("Tidak ada data tes atau peserta aktif untuk disimpan.")
            return

        self._session_repo.save_session(
            self._pending_participant.nim,
            self._pending_summary,
            examiner_notes=examiner_notes,
        )
        self._pending_summary = None
        self._pending_participant = None
        if self.worker is not None:
            self.worker.rearm_auto_start()
        self.participant_screen.refresh_session_badge()
        self.show_history()
        self.history_screen.show_status("Hasil pengukuran berhasil disimpan ke riwayat.")

    def _on_discard_review(self) -> None:
        self._pending_summary = None
        self._pending_participant = None
        self.show_prep()
        if self.worker is not None:
            self.worker.disarm_auto_start("Hasil tes dibuang")

    def _on_worker_error(self, message: str) -> None:
        self.audio_player.stop_all()
        self._test_locked = False
        self.prep_screen.reset_precheck()
        self.prep_screen.video_canvas.clear()
        self.test_screen.video_canvas.clear()
        if self.stacked_widget.currentWidget() is self.test_screen:
            self.stacked_widget.setCurrentWidget(self.prep_screen)
        self._update_nav_state()
        self.error_banner.show_message(message)

    def _populate_cameras(self) -> None:
        try:
            devices = (
                self._camera_lister()
                if self._camera_lister is not None
                else list_cameras()
            )
        except Exception as exc:
            self.error_banner.show_message(f"Gagal mendeteksi daftar kamera: {exc}")
            devices = []
        self.prep_screen.set_cameras(devices)
        self._cameras_loaded = True

    def _sync_worker_precheck(self, *, ensure_running: bool) -> None:
        if self.worker is None or self.active_participant is None:
            return
        cam_idx = self.prep_screen.selected_camera_index()
        rot_deg = self.prep_screen.selected_rotation_deg()
        mirror = self.prep_screen.is_mirrored()
        mode = self.prep_screen.selected_sensor_mode()

        self.worker.configure(cam_idx, rot_deg, mirror, mode)
        self.worker.begin_precheck(
            self.active_participant.height_cm,
            mode,
            self.target_steps,
        )
        self.worker.set_auto_start_enabled(self._effective_auto_start_enabled())
        if ensure_running and not self.worker.isRunning():
            self.worker.start()

    def _stop_worker_if_running(self) -> None:
        if self.worker is not None and self.worker.isRunning():
            self.worker.stop_worker()

    def _update_nav_state(self) -> None:
        current = self.stacked_widget.currentWidget()
        mapping = {
            self.participant_screen: self.nav_participant_btn,
            self.prep_screen: self.nav_prep_btn,
            self.test_screen: self.nav_test_btn,
            self.review_screen: self.nav_review_btn,
            self.history_screen: self.nav_history_btn,
        }
        active_btn = mapping.get(current)
        for btn in self._nav_buttons:
            btn.setChecked(btn is active_btn)

        self.nav_participant_btn.setEnabled(not self._test_locked)
        self.nav_prep_btn.setEnabled(not self._test_locked)
        self.nav_test_btn.setEnabled(current is self.test_screen)
        self.nav_review_btn.setEnabled(
            (not self._test_locked) and (self._pending_summary is not None)
        )
        self.nav_history_btn.setEnabled(not self._test_locked)
        self.settings_button.setEnabled(not self._test_locked)

    def closeEvent(self, event: QCloseEvent) -> None:
        """Stop audio & VisionWorker and close SQLite cleanly before exit."""
        self.audio_player.stop_all()
        if self.worker is not None:
            self.worker.stop_worker()
        self._db.close()
        super().closeEvent(event)
