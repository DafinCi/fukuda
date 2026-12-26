"""MainWindow orchestrating all 5 FST clinical screens, audio cues, and VisionWorker."""

from __future__ import annotations

import inspect
from typing import TYPE_CHECKING, Any, Callable

from PySide6.QtCore import QEventLoop, Qt, QTimer
from PySide6.QtGui import QCloseEvent, QImage
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QFormLayout,
    QFrame,
    QHBoxLayout,
    QLabel,
    QMainWindow,
    QPushButton,
    QSizePolicy,
    QStackedWidget,
    QVBoxLayout,
    QWidget,
)

from app.audio.cue_player import AudioCuePlayer
from app.config import AppConfig
from app.core.clinical_criteria import normalize_protocol_steps
from app.data.database import Database, SessionRepository
from app.data.settings_store import SettingsStore
from app.models.domain import AutoStartStatus, Participant, TestSummary, UserSettings
from app.ui.screens.participant_screen import ParticipantScreen
from app.ui.styles import CLINICAL_STYLESHEET
from app.workers.background_task import run_off_main_thread

if TYPE_CHECKING:
    from app.core.camera import CameraDevice
    from app.ui.screens.history_screen import HistoryScreen
    from app.ui.screens.prep_screen import PrepScreen
    from app.ui.screens.review_screen import ReviewScreen
    from app.ui.screens.test_screen import TestScreen


class _ErrorBanner(QFrame):
    """Non-blocking dismissible Indonesian alert banner."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("ErrorBanner")
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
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
    """Modal settings dialog for configurable target steps, sensitivity, lens, and audio mute."""

    def __init__(
        self,
        *,
        target_steps: int,
        muted: bool,
        step_sensitivity: str = "standard",
        lens_profile: str = "auto",
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.setWindowTitle("Pengaturan Tes FST")
        self.setMinimumWidth(360)

        layout = QVBoxLayout(self)
        layout.setSpacing(12)

        form = QFormLayout()
        self.protocol_combo = QComboBox()
        self.protocol_combo.addItem(
            "Protokol 100 Langkah — Standar (50 kanan + 50 kiri, ≤ 30°, < 100 cm)", 100
        )
        self.protocol_combo.addItem(
            "Protokol 50 Langkah — Ringkas (25 kanan + 25 kiri, ≤ 30°, < 50 cm)", 50
        )
        proto_idx = self.protocol_combo.findData(normalize_protocol_steps(int(target_steps)))
        self.protocol_combo.setCurrentIndex(proto_idx if proto_idx >= 0 else 0)

        self.step_sensitivity_combo = QComboBox()
        self.step_sensitivity_combo.addItem("Standar (~6,5 cm)", "standard")
        self.step_sensitivity_combo.addItem("Langkah Rendah / Lansia (~4,5 cm)", "low_lift")
        sens_idx = self.step_sensitivity_combo.findData(str(step_sensitivity))
        self.step_sensitivity_combo.setCurrentIndex(sens_idx if sens_idx >= 0 else 0)

        self.lens_profile_combo = QComboBox()
        self.lens_profile_combo.addItem("Otomatis (Deteksi Rasio Frame)", "auto")
        self.lens_profile_combo.addItem("Webcam Laptop / USB (~62° HFOV)", "webcam")
        self.lens_profile_combo.addItem("Kamera HP / DroidCam (~75° HFOV)", "phone")
        lens_idx = self.lens_profile_combo.findData(str(lens_profile))
        self.lens_profile_combo.setCurrentIndex(lens_idx if lens_idx >= 0 else 0)

        self.mute_checkbox = QCheckBox("Bisukan semua aba-aba suara")
        self.mute_checkbox.setChecked(bool(muted))

        form.addRow("Protokol Tes FST:", self.protocol_combo)
        form.addRow("Sensitivitas Langkah:", self.step_sensitivity_combo)
        form.addRow("Profil Lensa ArUco:", self.lens_profile_combo)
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

    def selected_target_steps(self) -> int:
        """Return the selected standard FST protocol step count (100 or 50)."""
        return normalize_protocol_steps(int(self.protocol_combo.currentData() or 100))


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
        p.kind
        in (
            inspect.Parameter.POSITIONAL_ONLY,
            inspect.Parameter.POSITIONAL_OR_KEYWORD,
            inspect.Parameter.VAR_POSITIONAL,
        )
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
        self._worker_factory = worker_factory
        self._camera_lister = camera_lister
        self._cameras_loaded = False
        self._camera_probing = False
        self._camera_probe_token = 0
        self._active_event_loops: set[QEventLoop] = set()
        self._closing = False

        self._settings_store = SettingsStore(config.data_dir / "settings.json")
        if self._settings_store.path.is_file():
            self._user_settings = self._settings_store.load()
        else:
            self._user_settings = UserSettings(
                target_steps=int(config.target_steps),
                lens_profile=str(config.lens_profile),
                step_sensitivity=str(config.step_sensitivity),
            )

        self.target_steps: int = normalize_protocol_steps(int(self._user_settings.target_steps))
        self._lens_profile: str = str(self._user_settings.lens_profile)
        self._step_sensitivity: str = str(self._user_settings.step_sensitivity)
        self._preview_mirror: bool = bool(self._user_settings.preview_mirror)
        self.active_participant: Participant | None = None
        self._pending_summary: TestSummary | None = None
        self._pending_participant: Participant | None = None
        self._test_locked = False
        self._settings_open = False

        self._prep_screen: PrepScreen | None = None
        self._test_screen: TestScreen | None = None
        self._review_screen: ReviewScreen | None = None
        self._history_screen: HistoryScreen | None = None

        self._worker: Any | None = None
        self._worker_connected = False

        self.setWindowTitle("Fukuda Stepping Test (FST) — Alat Ukur Fisioterapi")
        self.resize(1180, 700)
        self.setMinimumSize(920, 540)
        self.setStyleSheet(CLINICAL_STYLESHEET)

        # Defer QtMultimedia WAV loading until after window.show() first paint
        self.audio_player = AudioCuePlayer(config.audio_dir, parent=self, defer_load=True)

        self._build_ui()
        self._connect_core_signals()

        muted_pref = bool(self._user_settings.muted)
        self.mute_button.blockSignals(True)
        self.mute_button.setChecked(muted_pref)
        self.mute_button.blockSignals(False)
        self.audio_player.set_muted(muted_pref)
        self.mute_button.setText("Audio: Bisu" if muted_pref else "Audio: Aktif")

        # Custom worker_factory (e.g. lightweight mock in tests) is cheap to wire immediately;
        # real VisionWorker (cv2/numpy) is created lazily on entering Screen 2 or post-show.
        if self._worker_factory is not None:
            self._ensure_worker()

        self._update_nav_state()
        QTimer.singleShot(0, self._post_show_warmup)

    def _post_show_warmup(self) -> None:
        """Warm up non-blocking post-first-paint resources safely."""
        if self._closing:
            return
        self.audio_player.ensure_loaded()

    @property
    def worker(self) -> Any | None:
        """Return the active VisionWorker, lazily initializing it when camera is enabled."""
        if self._worker is None and (self._worker_factory is not None or self._start_camera):
            self._ensure_worker()
        return self._worker

    @worker.setter
    def worker(self, value: Any | None) -> None:
        self._worker = value
        self._worker_connected = False
        if value is not None:
            self._connect_worker_signals(value)

    def _ensure_worker(self) -> Any | None:
        if self._worker is not None:
            return self._worker
        if self._worker_factory is not None:
            self._worker = _instantiate_worker(self._worker_factory, self._config)
        elif self._start_camera:
            from app.workers.vision_worker import VisionWorker

            self._worker = VisionWorker(config=self._config, parent=self)
        if self._worker is not None:
            if hasattr(self._worker, "set_lens_profile"):
                self._worker.set_lens_profile(self._lens_profile)
            if hasattr(self._worker, "set_step_sensitivity"):
                self._worker.set_step_sensitivity(self._step_sensitivity)
            self._connect_worker_signals(self._worker)
        return self._worker

    def _connect_worker_signals(self, worker: Any) -> None:
        if self._worker_connected:
            return
        worker.frame_ready.connect(self._on_frame_ready)
        worker.precheck_updated.connect(self._on_precheck_updated)
        worker.auto_start_updated.connect(self._on_auto_start_updated)
        worker.auto_start_beep.connect(self._on_auto_start_beep)
        worker.auto_start_triggered.connect(self._on_auto_start_triggered)
        worker.live_metrics_updated.connect(self._on_live_metrics_updated)
        worker.session_event.connect(self._on_session_event)
        worker.summary_ready.connect(self.show_review)
        worker.error_occurred.connect(self._on_worker_error)
        self._worker_connected = True

    def _swap_stack_placeholder(self, placeholder: QWidget, widget: QWidget) -> None:
        idx = self.stacked_widget.indexOf(placeholder)
        if idx >= 0:
            was_current = self.stacked_widget.currentIndex() == idx
            self.stacked_widget.removeWidget(placeholder)
            placeholder.deleteLater()
            self.stacked_widget.insertWidget(idx, widget)
            if was_current:
                self.stacked_widget.setCurrentIndex(idx)
        else:
            self.stacked_widget.addWidget(widget)

    @property
    def prep_screen(self) -> PrepScreen:
        """Lazily construct Screen 2 (PrepScreen) on first access."""
        if self._prep_screen is None:
            from app.ui.screens.prep_screen import PrepScreen

            screen = PrepScreen(self._config)
            screen.set_target_steps(self.target_steps)
            screen.apply_user_settings(self._user_settings)
            screen.camera_config_changed.connect(self._on_camera_config_changed)
            screen.preview_mirror_changed.connect(self._on_preview_mirror_changed)
            screen.refresh_cameras_requested.connect(self.refresh_cameras)
            screen.start_calibration_requested.connect(self.start_calibration)
            screen.auto_start_mode_changed.connect(self._on_auto_start_mode_changed)
            screen.rearm_auto_start_requested.connect(self._on_rearm_auto_start_requested)
            screen.override_checkbox.toggled.connect(self._on_override_toggled)
            screen.back_requested.connect(self.show_participant)
            self._prep_screen = screen
            self._swap_stack_placeholder(self._prep_placeholder, screen)
        return self._prep_screen

    @property
    def test_screen(self) -> TestScreen:
        """Lazily construct Screen 3 (TestScreen) on first access."""
        if self._test_screen is None:
            from app.ui.screens.test_screen import TestScreen

            screen = TestScreen(target_steps=self.target_steps)
            screen.video_canvas.set_preview_mirror(self._preview_mirror)
            screen.manual_stop_requested.connect(self._on_manual_stop)
            screen.cancel_requested.connect(self._on_cancel_test)
            self._test_screen = screen
            self._swap_stack_placeholder(self._test_placeholder, screen)
        return self._test_screen

    @property
    def review_screen(self) -> ReviewScreen:
        """Lazily construct Screen 4 (ReviewScreen) on first access."""
        if self._review_screen is None:
            from app.ui.screens.review_screen import ReviewScreen

            screen = ReviewScreen()
            screen.save_with_action_requested.connect(self._on_save_review_with_action)
            screen.discard_requested.connect(self._on_discard_review)
            self._review_screen = screen
            self._swap_stack_placeholder(self._review_placeholder, screen)
        return self._review_screen

    @property
    def history_screen(self) -> HistoryScreen:
        """Lazily construct Screen 5 (HistoryScreen) on first access."""
        if self._history_screen is None:
            from app.ui.screens.history_screen import HistoryScreen

            screen = HistoryScreen(self._config, self._db)
            screen.session_deleted.connect(
                lambda _sid: self.participant_screen.refresh_session_badge()
            )
            self._history_screen = screen
            self._swap_stack_placeholder(self._history_placeholder, screen)
        return self._history_screen

    def _build_ui(self) -> None:
        central = QWidget()
        root = QVBoxLayout(central)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)

        # Top navigation bar
        nav_bar = QFrame()
        nav_bar.setObjectName("TopNavBar")
        nav_bar.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Fixed)
        nav_layout = QHBoxLayout(nav_bar)
        nav_layout.setContentsMargins(12, 6, 12, 6)
        nav_layout.setSpacing(6)

        app_title = QLabel("Fukuda Stepping Test")
        app_title.setObjectName("AppTitle")
        nav_layout.addWidget(app_title)
        nav_layout.addSpacing(8)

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

        # Non-blocking error/retry banner container (zero idle vertical gap when hidden)
        banner_wrap = QWidget()
        banner_layout = QVBoxLayout(banner_wrap)
        banner_layout.setContentsMargins(16, 0, 16, 0)
        banner_layout.setSpacing(0)
        self.error_banner = _ErrorBanner()
        banner_layout.addWidget(self.error_banner)
        root.addWidget(banner_wrap)

        # 5-screen stack: build landing Screen 1 immediately; lazy-load Screens 2..5
        self.stacked_widget = QStackedWidget()
        self.participant_screen = ParticipantScreen(self._db)
        self._prep_placeholder = QWidget()
        self._test_placeholder = QWidget()
        self._review_placeholder = QWidget()
        self._history_placeholder = QWidget()

        for widget in (
            self.participant_screen,
            self._prep_placeholder,
            self._test_placeholder,
            self._review_placeholder,
            self._history_placeholder,
        ):
            self.stacked_widget.addWidget(widget)

        root.addWidget(self.stacked_widget, stretch=1)
        self.setCentralWidget(central)

    def _make_nav_button(self, label: str) -> QPushButton:
        btn = QPushButton(label)
        btn.setCheckable(True)
        btn.setProperty("navStep", True)
        return btn

    def _connect_core_signals(self) -> None:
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

    def show_participant(self) -> None:
        """Navigate to Screen 1 (Participant registration/lookup)."""
        if self._test_locked:
            return
        self._cancel_camera_probe()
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

        prep = self.prep_screen
        prep.set_participant(self.active_participant, self.target_steps)
        prep.reset_precheck()
        self.stacked_widget.setCurrentWidget(prep)
        self._update_nav_state()

        if not self._cameras_loaded and (self._start_camera or self._camera_lister is not None):
            self._stop_worker_if_running()
            if not self._populate_cameras():
                return

        if self._closing or self.stacked_widget.currentWidget() is not prep:
            return
        self._sync_worker_precheck(ensure_running=self._start_camera)

    def show_review(self, summary: TestSummary) -> None:
        """Navigate to Screen 4 (Review) with locked TestSummary."""
        self._pending_summary = summary
        self._pending_participant = self.active_participant
        self._test_locked = False
        self._stop_worker_if_running()
        review = self.review_screen
        review.set_review_data(summary, self._pending_participant)
        self.stacked_widget.setCurrentWidget(review)
        self._update_nav_state()

    def show_history(self) -> None:
        """Navigate to Screen 5 (History) and refresh session records from SQLite."""
        if self._test_locked:
            return
        self._cancel_camera_probe()
        self._stop_worker_if_running()
        history = self.history_screen
        history.clear_status()
        history.refresh_sessions()
        self.stacked_widget.setCurrentWidget(history)
        self._update_nav_state()

    def refresh_cameras(self) -> None:
        """Stop active capture, re-enumerate video devices off-thread, and restart VisionWorker."""
        self.error_banner.hide()
        prep = self.prep_screen
        prep.reset_auto_start_ui()
        if self._worker is not None:
            self._worker.reset_auto_start_countdown()
        self._stop_worker_if_running()
        if not self._populate_cameras():
            return
        if self._closing or self.stacked_widget.currentWidget() is not prep:
            return
        self._sync_worker_precheck(ensure_running=self._start_camera)

    def start_calibration(self) -> None:
        """Transition from PrepScreen into 3-second calibration on TestScreen."""
        if self.active_participant is None:
            return
        self.error_banner.hide()
        if self._prep_screen is not None:
            self._prep_screen.reset_auto_start_ui()
        self._pending_summary = None
        self._pending_participant = None
        self._test_locked = True
        test = self.test_screen
        test.show_calibrating(
            self.target_steps,
            self._config.calibration_duration_s,
        )
        self.stacked_widget.setCurrentWidget(test)
        self._update_nav_state()

        self.audio_player.play("kalibrasi")
        worker = self.worker
        if worker is not None:
            if self._start_camera and not worker.isRunning():
                self._sync_worker_precheck(ensure_running=True)
            worker.start_calibration()

    def open_settings_dialog(self) -> None:
        """Open Settings dialog to edit target_steps and audio mute state."""
        if self._test_locked:
            return
        self._settings_open = True
        if self._prep_screen is not None:
            self._prep_screen.auto_countdown_overlay.hide()
            self._prep_screen.auto_countdown_overlay.setText("")
        if self._worker is not None:
            self._worker.set_auto_start_paused(True)
        try:
            dialog = SettingsDialog(
                target_steps=self.target_steps,
                muted=self.audio_player.is_muted,
                step_sensitivity=self._step_sensitivity,
                lens_profile=self._lens_profile,
                parent=self,
            )
            if dialog.exec() != int(QDialog.DialogCode.Accepted):
                return

            new_steps = dialog.selected_target_steps()
            new_muted = bool(dialog.mute_checkbox.isChecked())
            new_sens = str(dialog.step_sensitivity_combo.currentData() or "standard")
            new_lens = str(dialog.lens_profile_combo.currentData() or "auto")

            self.target_steps = new_steps
            self._step_sensitivity = new_sens
            self._lens_profile = new_lens
            if self._prep_screen is not None:
                self._prep_screen.set_target_steps(new_steps)
            if self._test_screen is not None:
                self._test_screen.set_target_steps(new_steps)
            if self._worker is not None:
                if hasattr(self._worker, "set_step_sensitivity"):
                    self._worker.set_step_sensitivity(new_sens)
                if hasattr(self._worker, "set_lens_profile"):
                    self._worker.set_lens_profile(new_lens)

            self.mute_button.blockSignals(True)
            self.mute_button.setChecked(new_muted)
            self.mute_button.blockSignals(False)
            self.audio_player.set_muted(new_muted)
            self.mute_button.setText("Audio: Bisu" if new_muted else "Audio: Aktif")
            self._persist_user_settings()

            if (
                self._prep_screen is not None
                and self.stacked_widget.currentWidget() is self._prep_screen
                and self.active_participant is not None
                and not self._camera_probing
            ):
                self._sync_worker_precheck(ensure_running=self._start_camera)
        finally:
            self._settings_open = False
            if self._worker is not None:
                self._worker.set_auto_start_paused(False)

    def _effective_auto_start_enabled(self) -> bool:
        if self._prep_screen is None:
            return False
        return (
            self._prep_screen.is_auto_start_enabled()
            and not self._prep_screen.override_checkbox.isChecked()
        )

    def _on_nav_test_clicked(self) -> None:
        if self._test_screen is not None and self.stacked_widget.currentWidget() is self._test_screen:
            self._update_nav_state()
            return
        if self._test_locked:
            self._update_nav_state()
            return
        self._update_nav_state()

    def _on_nav_review_clicked(self) -> None:
        if self._test_locked or self._pending_summary is None:
            self._update_nav_state()
            return
        self.stacked_widget.setCurrentWidget(self.review_screen)
        self._update_nav_state()

    def _persist_user_settings(self) -> None:
        if self._prep_screen is not None:
            cam_idx = self._prep_screen.selected_camera_index()
            rot_deg = self._prep_screen.selected_rotation_deg()
            unmirror = self._prep_screen.is_mirrored()
            preview_mirror = self._prep_screen.is_preview_mirrored()
            sensor_mode = self._prep_screen.selected_sensor_mode()
            auto_start = self._prep_screen.is_auto_start_enabled()
        else:
            cam_idx = self._user_settings.camera_index
            rot_deg = self._user_settings.rotation_deg
            unmirror = self._user_settings.unmirror_input
            preview_mirror = self._preview_mirror
            sensor_mode = self._user_settings.sensor_mode
            auto_start = self._user_settings.auto_start_enabled

        self._user_settings = UserSettings(
            camera_index=int(cam_idx),
            rotation_deg=int(rot_deg),
            unmirror_input=bool(unmirror),
            preview_mirror=bool(preview_mirror),
            sensor_mode=str(sensor_mode),
            lens_profile=str(self._lens_profile),
            auto_start_enabled=bool(auto_start),
            target_steps=int(self.target_steps),
            muted=bool(self.audio_player.is_muted),
            step_sensitivity=str(self._step_sensitivity),
        )
        self._settings_store.save(self._user_settings)

    def _on_mute_toggled(self, muted: bool) -> None:
        self.audio_player.set_muted(muted)
        self.mute_button.setText("Audio: Bisu" if muted else "Audio: Aktif")
        self._persist_user_settings()

    def _on_participant_saved(self, participant: Participant) -> None:
        self.active_participant = participant
        if self._prep_screen is not None:
            self._prep_screen.set_participant(participant, self.target_steps)

    def _on_participant_cleared(self) -> None:
        self.active_participant = None
        if self._prep_screen is not None:
            self._prep_screen.set_participant(None, self.target_steps)

    def _on_participant_continue(self, participant: Participant) -> None:
        self.active_participant = participant
        if self._worker is not None:
            self._worker.rearm_auto_start()
        self.show_prep()

    def _on_precheck_updated(self, status: object) -> None:
        if self._prep_screen is not None and isinstance(status, object):
            self._prep_screen.update_precheck(status)  # type: ignore[arg-type]

    def _on_live_metrics_updated(self, metrics: object) -> None:
        if self._test_screen is not None:
            self._test_screen.update_live_metrics(metrics)  # type: ignore[arg-type]

    def _on_auto_start_mode_changed(self, _enabled: bool) -> None:
        if self._worker is not None:
            self._worker.set_auto_start_enabled(self._effective_auto_start_enabled())
        self._persist_user_settings()

    def _on_preview_mirror_changed(self, enabled: bool) -> None:
        self._preview_mirror = bool(enabled)
        if self._test_screen is not None:
            self._test_screen.video_canvas.set_preview_mirror(self._preview_mirror)
        self._persist_user_settings()

    def _on_override_toggled(self, checked: bool) -> None:
        if checked and self._prep_screen is not None:
            self._prep_screen.reset_auto_start_ui()
        if self._worker is not None:
            self._worker.set_auto_start_enabled(self._effective_auto_start_enabled())

    def _on_rearm_auto_start_requested(self) -> None:
        if self._prep_screen is not None:
            self._prep_screen.reset_auto_start_ui()
        if self._worker is not None:
            self._worker.rearm_auto_start()

    def _on_auto_start_updated(self, status: object) -> None:
        if not isinstance(status, AutoStartStatus):
            return
        if (
            self._test_locked
            or self._settings_open
            or self._prep_screen is None
            or self.stacked_widget.currentWidget() is not self._prep_screen
        ):
            return
        self._prep_screen.update_auto_start(status)

    def _on_auto_start_beep(self, _sec: int) -> None:
        if (
            self._test_locked
            or self._settings_open
            or self._prep_screen is None
            or self.stacked_widget.currentWidget() is not self._prep_screen
            or not self._effective_auto_start_enabled()
        ):
            return
        self.audio_player.play("siap_beep")

    def _on_auto_start_triggered(self) -> None:
        if (
            self._test_locked
            or self._settings_open
            or self.active_participant is None
            or self._prep_screen is None
            or self.stacked_widget.currentWidget() is not self._prep_screen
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
        self._persist_user_settings()
        if self._camera_probing:
            return
        worker = self.worker
        if worker is None:
            return
        worker.reset_auto_start_countdown()
        if (
            self._prep_screen is not None
            and self.stacked_widget.currentWidget() is self._prep_screen
            and self._start_camera
            and not worker.isRunning()
        ):
            self.error_banner.hide()
            if self.active_participant is not None:
                self._sync_worker_precheck(ensure_running=True)
                return
        if self._prep_screen is not None and hasattr(worker, "set_camera_backend"):
            worker.set_camera_backend(self._prep_screen.selected_camera_backend())
        worker.configure(camera_index, rotation_deg, mirror, sensor_mode)

    def _on_frame_ready(self, image: QImage) -> None:
        current = self.stacked_widget.currentWidget()
        if self._test_screen is not None and current is self._test_screen:
            self._test_screen.video_canvas.set_frame(image)
        elif self._prep_screen is not None and current is self._prep_screen:
            self._prep_screen.video_canvas.set_frame(image)

    def _on_session_event(self, event: str) -> None:
        if event == "calibration_done":
            self.audio_player.play("mulai")
        elif event == "halfway":
            self.audio_player.play("setengah")
        elif event == "completed":
            self.audio_player.play("selesai")
        elif event == "calibration_failed":
            self.audio_player.stop_all()
            self.audio_player.play("gagal")
            self._test_locked = False
            prep = self.prep_screen
            prep.reset_precheck()
            self.stacked_widget.setCurrentWidget(prep)
            self._update_nav_state()
            if self._worker is not None:
                self._worker.disarm_auto_start("Kalibrasi gagal")
            self.error_banner.show_message(
                "Kalibrasi gagal: pastikan seluruh tubuh terlihat jelas dan tetap diam selama 3 detik, lalu coba lagi."
            )

    def _on_manual_stop(self) -> None:
        if self._worker is not None:
            self._worker.stop_manual()

    def _on_cancel_test(self) -> None:
        self.audio_player.stop_all()
        if self._worker is not None:
            self._worker.cancel_test()
        self._test_locked = False
        self.show_prep()
        if self._worker is not None:
            self._worker.disarm_auto_start("Tes dibatalkan")

    def _on_save_review(self, examiner_notes: str) -> None:
        self._on_save_review_with_action(examiner_notes, "history")

    def _on_save_review_with_action(
        self,
        examiner_notes: str,
        action: str = "history",
    ) -> None:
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
        if self._worker is not None:
            self._worker.rearm_auto_start()
        self.participant_screen.refresh_session_badge()

        if action == "repeat_participant":
            self.show_prep()
            return
        if action == "new_participant":
            self.participant_screen.reset_form()
            self.active_participant = None
            self.show_participant()
            return

        self.show_history()
        self.history_screen.show_status("Hasil pengukuran berhasil disimpan ke riwayat.")

    def _on_discard_review(self) -> None:
        self._pending_summary = None
        self._pending_participant = None
        self.show_prep()
        if self._worker is not None:
            self._worker.disarm_auto_start("Hasil tes dibuang")

    def _on_worker_error(self, message: str) -> None:
        was_locked = self._test_locked
        self.audio_player.stop_all()
        if was_locked:
            self.audio_player.play("gagal")
        self._test_locked = False
        if self._prep_screen is not None:
            self._prep_screen.reset_precheck()
            self._prep_screen.video_canvas.clear()
        if self._test_screen is not None:
            self._test_screen.video_canvas.clear()
            if self.stacked_widget.currentWidget() is self._test_screen:
                self.stacked_widget.setCurrentWidget(self.prep_screen)
        self._update_nav_state()
        self.error_banner.show_message(message)

    def _cancel_camera_probe(self) -> None:
        self._camera_probe_token += 1
        for loop in list(self._active_event_loops):
            if loop.isRunning():
                loop.quit()

    def _populate_cameras(self) -> bool:
        """Probe available cameras on QThreadPool without freezing the GUI event loop."""
        self._camera_probe_token += 1
        token = self._camera_probe_token
        self._camera_probing = True
        prep = self.prep_screen
        prep.set_camera_probing(True)

        def _probe() -> list[Any]:
            if self._camera_lister is not None:
                return list(self._camera_lister())
            from app.core.camera import list_cameras

            return list_cameras()

        try:
            completed, devices, error = run_off_main_thread(
                _probe,
                active_loops=self._active_event_loops,
            )
        finally:
            self._camera_probing = False
            if self._prep_screen is not None:
                self._prep_screen.set_camera_probing(False)

        if not completed or self._closing or token != self._camera_probe_token:
            return False

        if error is not None:
            self.error_banner.show_message(f"Gagal mendeteksi daftar kamera: {error}")
            resolved_devices: list[Any] = []
        else:
            resolved_devices = list(devices) if devices is not None else []

        prep.set_cameras(resolved_devices)
        self._cameras_loaded = True
        return True

    def _sync_worker_precheck(self, *, ensure_running: bool) -> None:
        worker = self.worker
        if worker is None or self.active_participant is None:
            return
        prep = self.prep_screen
        cam_idx = prep.selected_camera_index()
        rot_deg = prep.selected_rotation_deg()
        mirror = prep.is_mirrored()
        mode = prep.selected_sensor_mode()

        if hasattr(worker, "set_camera_backend"):
            worker.set_camera_backend(prep.selected_camera_backend())
        if hasattr(worker, "set_lens_profile"):
            worker.set_lens_profile(self._lens_profile)
        if hasattr(worker, "set_step_sensitivity"):
            worker.set_step_sensitivity(self._step_sensitivity)
        worker.configure(cam_idx, rot_deg, mirror, mode)
        worker.begin_precheck(
            self.active_participant.height_cm,
            mode,
            self.target_steps,
        )
        worker.set_auto_start_enabled(self._effective_auto_start_enabled())
        if ensure_running and not worker.isRunning():
            worker.start()

    def _stop_worker_if_running(self) -> None:
        if self._worker is not None and self._worker.isRunning():
            stopped = self._worker.stop_worker()
            if stopped is False and hasattr(self._worker, "setParent"):
                self._worker.setParent(None)

    def _update_nav_state(self) -> None:
        current = self.stacked_widget.currentWidget()
        mapping: dict[QWidget, QPushButton] = {
            self.participant_screen: self.nav_participant_btn,
        }
        if self._prep_screen is not None:
            mapping[self._prep_screen] = self.nav_prep_btn
        if self._test_screen is not None:
            mapping[self._test_screen] = self.nav_test_btn
        if self._review_screen is not None:
            mapping[self._review_screen] = self.nav_review_btn
        if self._history_screen is not None:
            mapping[self._history_screen] = self.nav_history_btn

        active_btn = mapping.get(current)
        for btn in self._nav_buttons:
            btn.setChecked(btn is active_btn)

        self.nav_participant_btn.setEnabled(not self._test_locked)
        self.nav_prep_btn.setEnabled(not self._test_locked)
        self.nav_test_btn.setEnabled(
            self._test_screen is not None and current is self._test_screen
        )
        self.nav_review_btn.setEnabled(
            (not self._test_locked) and (self._pending_summary is not None)
        )
        self.nav_history_btn.setEnabled(not self._test_locked)
        self.settings_button.setEnabled(not self._test_locked)

    def closeEvent(self, event: QCloseEvent) -> None:
        """Stop audio, pending background loops, & VisionWorker and close SQLite cleanly."""
        self._closing = True
        self._cancel_camera_probe()
        if self._history_screen is not None:
            self._history_screen.cancel_background_tasks()
        self.audio_player.stop_all()
        if self._worker is not None:
            stopped = self._worker.stop_worker()
            if stopped is False and hasattr(self._worker, "setParent"):
                self._worker.setParent(None)
        self._db.close()
        super().closeEvent(event)
