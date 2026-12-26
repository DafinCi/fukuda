"""Screen 2: Camera setup, orientation, sensor mode selection, and pre-test check."""

from collections.abc import Sequence
from typing import Any

from PySide6.QtCore import Qt, QTimer, Signal
from PySide6.QtWidgets import (
    QButtonGroup,
    QCheckBox,
    QComboBox,
    QFormLayout,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QRadioButton,
    QScrollArea,
    QSizePolicy,
    QVBoxLayout,
    QWidget,
)

from app.config import AppConfig
from app.models.domain import AutoStartStatus, Participant, PrecheckStatus, UserSettings
from app.ui.styles import set_status_variant
from app.ui.widgets.video_canvas import VideoCanvas


class PrepScreen(QWidget):
    """Pre-test camera framing, rotation/mirror controls, and readiness check screen."""

    camera_config_changed = Signal(int, int, bool, str)
    preview_mirror_changed = Signal(bool)
    refresh_cameras_requested = Signal()
    start_calibration_requested = Signal()
    auto_start_mode_changed = Signal(bool)
    rearm_auto_start_requested = Signal()
    back_requested = Signal()

    def __init__(self, config: AppConfig, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._config = config
        self._target_steps = int(config.target_steps)
        self._participant: Participant | None = None
        self._precheck_ready = False
        self._mirror_warning_latched = False
        self._mirror_warning_message = ""
        self._preferred_camera_index = 0
        self._cameras_populated = False
        self._camera_backends: dict[int, str] = {}

        self._build_ui()
        self._connect_signals()
        self.reset_precheck()

    def _build_ui(self) -> None:
        root = QVBoxLayout(self)
        root.setContentsMargins(16, 10, 16, 10)
        root.setSpacing(8)

        top_row = QHBoxLayout()
        title = QLabel("2. Persiapan Kamera & Pemeriksaan Posisi")
        title.setObjectName("ScreenTitle")
        title.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Fixed)
        self.participant_banner = QLabel("Peserta belum dipilih")
        self.participant_banner.setProperty("pill", True)
        set_status_variant(self.participant_banner, "neutral")
        top_row.addWidget(title, stretch=1)
        top_row.addWidget(self.participant_banner)
        root.addLayout(top_row)

        self.guidance_label = QLabel(
            "Panduan Jarak Kamera: Webcam laptop (16:9): 3,0–3,8 m | Kamera HP portrait (9:16): 2,0–2,7 m "
            "(Tinggi kamera ±90–105 cm, seluruh tubuh dari kepala hingga mata kaki terlihat; kartu ArUco di pinggang/perut atas)."
        )
        self.guidance_label.setObjectName("GuidanceBanner")
        self.guidance_label.setWordWrap(True)
        self.guidance_label.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        root.addWidget(self.guidance_label)

        body = QHBoxLayout()
        body.setSpacing(14)

        # Left: live adaptive video preview with centered auto-start countdown overlay
        video_card = QFrame()
        video_card.setObjectName("Card")
        video_grid = QGridLayout(video_card)
        video_grid.setContentsMargins(12, 12, 12, 12)
        self.video_canvas = VideoCanvas()
        self.video_canvas.set_placeholder_text(
            "Pratinjau kamera akan tampil di sini.\n"
            "Pastikan kamera terpasang lalu klik Refresh Kamera bila perlu."
        )
        self.auto_countdown_overlay = QLabel()
        self.auto_countdown_overlay.setObjectName("CountdownOverlay")
        self.auto_countdown_overlay.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.auto_countdown_overlay.setWordWrap(True)
        self.auto_countdown_overlay.setMaximumWidth(420)
        self.auto_countdown_overlay.setAttribute(
            Qt.WidgetAttribute.WA_TransparentForMouseEvents,
            True,
        )
        self.auto_countdown_overlay.hide()

        video_grid.addWidget(self.video_canvas, 0, 0)
        video_grid.addWidget(
            self.auto_countdown_overlay,
            0,
            0,
            alignment=Qt.AlignmentFlag.AlignCenter,
        )
        body.addWidget(video_card, stretch=3)

        # Right: scrollable controls + readiness lights + sticky action buttons
        right_panel = QWidget()
        right_panel.setMinimumWidth(320)
        right_panel.setMaximumWidth(440)
        right_col = QVBoxLayout(right_panel)
        right_col.setContentsMargins(0, 0, 0, 0)
        right_col.setSpacing(8)

        ctrl_scroll = QScrollArea()
        ctrl_scroll.setWidgetResizable(True)
        ctrl_scroll.setFrameShape(QFrame.Shape.NoFrame)
        ctrl_scroll.setMinimumWidth(320)
        ctrl_scroll.setMaximumWidth(440)
        ctrl_scroll.setMinimumHeight(180)
        self._ctrl_scroll = ctrl_scroll

        ctrl_card = QFrame()
        ctrl_card.setObjectName("Card")
        ctrl_layout = QVBoxLayout(ctrl_card)
        ctrl_layout.setContentsMargins(14, 10, 14, 10)
        ctrl_layout.setSpacing(10)

        cam_title = QLabel("Pengaturan Kamera & Sensor")
        cam_title.setObjectName("SectionTitle")
        ctrl_layout.addWidget(cam_title)

        cam_row = QHBoxLayout()
        cam_row.setSpacing(8)
        self.camera_combo = QComboBox()
        self.camera_combo.setSizePolicy(
            QSizePolicy.Policy.Ignored,
            QSizePolicy.Policy.Fixed,
        )
        self.camera_combo.setMinimumWidth(140)
        self.camera_combo.addItem("0 · Kamera 0 (Default)", 0)
        self.camera_combo.setItemData(
            0, "0 · Kamera 0 (Default)", Qt.ItemDataRole.ToolTipRole
        )
        self.camera_combo.setToolTip("0 · Kamera 0 (Default)")
        self.refresh_cameras_button = QPushButton("Refresh Kamera")
        cam_row.addWidget(self.camera_combo, stretch=1)
        cam_row.addWidget(self.refresh_cameras_button)

        self.rotation_combo = QComboBox()
        for deg in (0, 90, 180, 270):
            self.rotation_combo.addItem(f"{deg}°", deg)

        self.mirror_checkbox = QCheckBox(
            "Koreksi Input Kamera Depan Terbalik (Un-Mirror Sensor)"
        )
        self.mirror_checkbox.setToolTip(
            "Centang jika feed kamera depan/DroidCam terbalik seperti cermin (mirror), "
            "agar kartu ArUco terbaca dan arah Kiri/Kanan tetap akurat."
        )
        self.mirror_hint_label = QLabel(
            "Centang jika kamera depan/DroidCam terbalik cermin "
            "(kamera belakang biasanya tidak perlu)."
        )
        self.mirror_hint_label.setObjectName("MutedLabel")
        self.mirror_hint_label.setWordWrap(True)

        self.preview_mirror_checkbox = QCheckBox(
            "Tampilan Layar Seperti Cermin (Hanya Visual)"
        )
        self.preview_mirror_checkbox.setToolTip(
            "Membalik tampilan video di layar saja seperti cermin tanpa mengubah perhitungan sudut/ArUco."
        )

        cam_form = QFormLayout()
        cam_form.setHorizontalSpacing(10)
        cam_form.setVerticalSpacing(6)
        cam_form.addRow("Perangkat:", cam_row)
        cam_form.addRow("Rotasi:", self.rotation_combo)
        ctrl_layout.addLayout(cam_form)
        ctrl_layout.addWidget(self.mirror_checkbox)
        ctrl_layout.addWidget(self.mirror_hint_label)
        ctrl_layout.addWidget(self.preview_mirror_checkbox)

        sensor_title = QLabel("Mode Pelacakan Orientasi")
        sensor_title.setObjectName("SectionTitle")
        ctrl_layout.addWidget(sensor_title)

        self.pose_radio = QRadioButton("Kamera Pose (Tanpa Marker)")
        self.aruco_radio = QRadioButton("Kamera + ArUco (Akurasi Tinggi)")
        self.imu_radio = QRadioButton("IMU 6-DOF (Fase 2)")
        self.pose_radio.setChecked(True)
        self.imu_radio.setVisible(bool(self._config.enable_imu_ui))
        self.imu_radio.setEnabled(bool(self._config.enable_imu_ui))

        self._sensor_group = QButtonGroup(self)
        self._sensor_group.addButton(self.pose_radio)
        self._sensor_group.addButton(self.aruco_radio)
        self._sensor_group.addButton(self.imu_radio)

        ctrl_layout.addWidget(self.pose_radio)
        ctrl_layout.addWidget(self.aruco_radio)
        ctrl_layout.addWidget(self.imu_radio)

        start_mode_title = QLabel("Mode Mulai Kalibrasi")
        start_mode_title.setObjectName("SectionTitle")
        ctrl_layout.addWidget(start_mode_title)

        self.manual_start_radio = QRadioButton("Manual (Klik Tombol)")
        self.auto_start_radio = QRadioButton("Otomatis (Tahan Diam 3 Detik)")
        self.manual_start_radio.setChecked(True)

        self._start_mode_group = QButtonGroup(self)
        self._start_mode_group.addButton(self.manual_start_radio)
        self._start_mode_group.addButton(self.auto_start_radio)

        ctrl_layout.addWidget(self.manual_start_radio)
        ctrl_layout.addWidget(self.auto_start_radio)

        ready_title = QLabel("Indikator Kesiapan Pra-Tes")
        ready_title.setObjectName("SectionTitle")
        ctrl_layout.addWidget(ready_title)

        self.body_status_pill = self._make_pill("Seluruh Tubuh: Menunggu")
        self.center_status_pill = self._make_pill("Posisi di Tengah: Menunggu")
        self.scale_status_pill = self._make_pill("Jarak & Skala: Menunggu")
        self.lighting_status_pill = self._make_pill("Pencahayaan: Menunggu")
        self.aruco_status_pill = self._make_pill("Marker ArUco: Opsional (Mode Pose)")

        for pill in (
            self.body_status_pill,
            self.center_status_pill,
            self.scale_status_pill,
            self.lighting_status_pill,
            self.aruco_status_pill,
        ):
            ctrl_layout.addWidget(pill)

        # Keep sticky ArUco mirror banner & 1-click button above the variable-height
        # precheck messages label so changing requirement bullets never shift them vertically.
        self.aruco_mirror_banner = QLabel()
        self.aruco_mirror_banner.setObjectName("WarningBanner")
        self.aruco_mirror_banner.setWordWrap(True)
        self.aruco_mirror_banner.hide()
        ctrl_layout.addWidget(self.aruco_mirror_banner)

        self.flip_mirror_button = QPushButton("Aktifkan Cermin Horizontal Sekarang")
        self.flip_mirror_button.setProperty("role", "warning")
        self.flip_mirror_button.hide()
        ctrl_layout.addWidget(self.flip_mirror_button)

        self.precheck_messages_label = QLabel("Menunggu analisis frame kamera...")
        self.precheck_messages_label.setObjectName("MutedLabel")
        self.precheck_messages_label.setWordWrap(True)
        ctrl_layout.addWidget(self.precheck_messages_label)

        self.override_checkbox = QCheckBox(
            "Lewati pemeriksaan otomatis (Mode Darurat)"
        )
        ctrl_layout.addWidget(self.override_checkbox)

        self.auto_disarmed_banner = QLabel()
        self.auto_disarmed_banner.setObjectName("WarningBanner")
        self.auto_disarmed_banner.setWordWrap(True)
        self.auto_disarmed_banner.hide()
        ctrl_layout.addWidget(self.auto_disarmed_banner)

        self.rearm_auto_button = QPushButton("Aktifkan Auto-Start Lagi")
        self.rearm_auto_button.setProperty("role", "warning")
        self.rearm_auto_button.hide()
        ctrl_layout.addWidget(self.rearm_auto_button)

        ctrl_layout.addStretch(1)
        ctrl_scroll.setWidget(ctrl_card)
        right_col.addWidget(ctrl_scroll, stretch=1)

        action_row = QHBoxLayout()
        action_row.setSpacing(8)
        self.back_button = QPushButton("Kembali")
        self.start_calibration_button = QPushButton("Mulai Kalibrasi")
        self.start_calibration_button.setProperty("role", "primary")
        self.start_calibration_button.setMinimumHeight(36)
        self.start_calibration_button.setEnabled(False)
        action_row.addWidget(self.back_button)
        action_row.addWidget(self.start_calibration_button, stretch=1)
        right_col.addLayout(action_row)

        body.addWidget(right_panel, stretch=2)
        root.addLayout(body, stretch=1)

    def _make_pill(self, text: str) -> QLabel:
        pill = QLabel(text)
        pill.setProperty("pill", True)
        pill.setMinimumHeight(30)
        pill.setSizePolicy(
            QSizePolicy.Policy.Expanding,
            QSizePolicy.Policy.Fixed,
        )
        set_status_variant(pill, "neutral")
        return pill

    def _connect_signals(self) -> None:
        self.camera_combo.currentIndexChanged.connect(self._emit_camera_config)
        self.rotation_combo.currentIndexChanged.connect(self._emit_camera_config)
        self.mirror_checkbox.toggled.connect(self._emit_camera_config)
        self.preview_mirror_checkbox.toggled.connect(self._on_preview_mirror_toggled)
        self.pose_radio.toggled.connect(self._on_sensor_mode_toggled)
        self.aruco_radio.toggled.connect(self._on_sensor_mode_toggled)
        self.refresh_cameras_button.clicked.connect(self._on_refresh_cameras_clicked)
        self.flip_mirror_button.clicked.connect(self._on_flip_mirror_clicked)
        self.auto_start_radio.toggled.connect(self._on_start_mode_toggled)
        self.rearm_auto_button.clicked.connect(self.rearm_auto_start_requested.emit)
        self.override_checkbox.toggled.connect(lambda _checked: self._refresh_start_button())
        self.start_calibration_button.clicked.connect(self.start_calibration_requested.emit)
        self.back_button.clicked.connect(self.back_requested.emit)

    def _on_refresh_cameras_clicked(self) -> None:
        self._clear_mirror_warning()
        self.refresh_cameras_requested.emit()

    def _on_flip_mirror_clicked(self) -> None:
        self._clear_mirror_warning()
        self.mirror_checkbox.setChecked(not self.mirror_checkbox.isChecked())

    def _on_start_mode_toggled(self, _checked: bool) -> None:
        enabled = self.is_auto_start_enabled()
        if not enabled:
            self.reset_auto_start_ui()
        self.auto_start_mode_changed.emit(enabled)

    def _on_sensor_mode_toggled(self, checked: bool) -> None:
        if not checked:
            return
        self._clear_mirror_warning()
        self._update_aruco_pill_visibility(None)
        self._emit_camera_config()

    def _on_preview_mirror_toggled(self, checked: bool) -> None:
        self.video_canvas.set_preview_mirror(bool(checked))
        self.preview_mirror_changed.emit(bool(checked))

    def _emit_camera_config(self, *_args: object) -> None:
        self._clear_mirror_warning()
        self._sync_camera_combo_tooltip()
        self._preferred_camera_index = self.selected_camera_index()
        self.camera_config_changed.emit(
            self.selected_camera_index(),
            self.selected_rotation_deg(),
            self.is_mirrored(),
            self.selected_sensor_mode(),
        )

    def _sync_camera_combo_tooltip(self) -> None:
        self.camera_combo.setToolTip(self.camera_combo.currentText())

    def set_participant(self, participant: Participant | None, target_steps: int) -> None:
        """Update active participant header and target step count."""
        self._participant = participant
        self._target_steps = int(target_steps)
        self._refresh_participant_banner()
        self._refresh_start_button()

    def set_target_steps(self, target_steps: int) -> None:
        """Update displayed target step count."""
        self._target_steps = int(target_steps)
        self._refresh_participant_banner()

    def _refresh_participant_banner(self) -> None:
        if self._participant is None:
            self.participant_banner.setText("Peserta belum dipilih")
            set_status_variant(self.participant_banner, "warn")
            return
        self.participant_banner.setText(
            f"Peserta: {self._participant.full_name} ({self._participant.nim}) | "
            f"{self._participant.height_cm:g} cm | Target {self._target_steps} langkah"
        )
        set_status_variant(self.participant_banner, "info")

    def set_camera_probing(self, probing: bool) -> None:
        """Show non-blocking probing state while camera devices are enumerated off-thread."""
        busy = bool(probing)
        self.refresh_cameras_button.setEnabled(not busy)
        self.camera_combo.setEnabled(not busy)
        self.refresh_cameras_button.setText("Mencari..." if busy else "Refresh Kamera")

    def set_cameras(self, devices: Sequence[Any]) -> None:
        """Populate camera dropdown while preserving current selection if available."""
        previous_idx = self.selected_camera_index()
        target_idx = (
            previous_idx if self._cameras_populated else self._preferred_camera_index
        )
        self._camera_backends.clear()
        self.camera_combo.blockSignals(True)
        self.camera_combo.clear()
        if devices:
            for dev in devices:
                idx = int(dev.index)
                label = str(dev.name)
                backend = str(getattr(dev, "backend", "") or "").strip().upper()
                self._camera_backends[idx] = backend
                row = self.camera_combo.count()
                self.camera_combo.addItem(label, idx)
                self.camera_combo.setItemData(row, label, Qt.ItemDataRole.ToolTipRole)
        else:
            self.camera_combo.addItem("0 · Kamera 0 (Default)", 0)
            self.camera_combo.setItemData(
                0, "0 · Kamera 0 (Default)", Qt.ItemDataRole.ToolTipRole
            )

        match_pos = self.camera_combo.findData(target_idx)
        self.camera_combo.setCurrentIndex(match_pos if match_pos >= 0 else 0)
        self._sync_camera_combo_tooltip()
        self.camera_combo.blockSignals(False)
        self._cameras_populated = True

        if self.selected_camera_index() != previous_idx:
            self._emit_camera_config()

    def selected_camera_index(self) -> int:
        """Return currently selected camera index (non-negative int)."""
        data = self.camera_combo.currentData()
        return int(data) if data is not None else 0

    def selected_camera_backend(self) -> str:
        """Return preferred capture backend for the currently selected camera, if known."""
        return self._camera_backends.get(self.selected_camera_index(), "")

    def selected_rotation_deg(self) -> int:
        """Return selected frame rotation in degrees (0, 90, 180, or 270)."""
        data = self.rotation_combo.currentData()
        return int(data) if data is not None else 0

    def is_mirrored(self) -> bool:
        """Return whether horizontal un-mirroring is enabled."""
        return bool(self.mirror_checkbox.isChecked())

    def is_preview_mirrored(self) -> bool:
        """Return whether visual-only preview mirroring is enabled."""
        return bool(self.preview_mirror_checkbox.isChecked())

    def apply_user_settings(self, settings: UserSettings) -> None:
        """Restore persisted prep preferences cleanly without firing config signals."""
        self._preferred_camera_index = int(settings.camera_index)
        widgets = (
            self.camera_combo,
            self.rotation_combo,
            self.mirror_checkbox,
            self.preview_mirror_checkbox,
            self.pose_radio,
            self.aruco_radio,
            self.manual_start_radio,
            self.auto_start_radio,
        )
        for widget in widgets:
            widget.blockSignals(True)
        try:
            cam_pos = self.camera_combo.findData(int(settings.camera_index))
            if cam_pos >= 0:
                self.camera_combo.setCurrentIndex(cam_pos)
            self._sync_camera_combo_tooltip()
            rot_pos = self.rotation_combo.findData(int(settings.rotation_deg))
            if rot_pos >= 0:
                self.rotation_combo.setCurrentIndex(rot_pos)
            self.mirror_checkbox.setChecked(bool(settings.unmirror_input))
            self.preview_mirror_checkbox.setChecked(bool(settings.preview_mirror))
            self.video_canvas.set_preview_mirror(bool(settings.preview_mirror))
            if settings.sensor_mode == "camera_aruco":
                self.aruco_radio.setChecked(True)
            else:
                self.pose_radio.setChecked(True)
            if settings.auto_start_enabled:
                self.auto_start_radio.setChecked(True)
            else:
                self.manual_start_radio.setChecked(True)
        finally:
            for widget in widgets:
                widget.blockSignals(False)
        self._update_aruco_pill_visibility(None)
        if not self.is_auto_start_enabled():
            self.reset_auto_start_ui()

    def selected_sensor_mode(self) -> str:
        """Return selected orientation provider key ('camera_pose' or 'camera_aruco')."""
        if self.aruco_radio.isChecked():
            return "camera_aruco"
        return "camera_pose"

    def is_auto_start_enabled(self) -> bool:
        """Return whether optional hands-free auto-start calibration mode is selected."""
        return bool(self.auto_start_radio.isChecked())

    def reset_auto_start_ui(self) -> None:
        """Hide countdown overlay and disarmed banner/button cleanly."""
        self.auto_countdown_overlay.hide()
        self.auto_countdown_overlay.setText("")
        self.auto_disarmed_banner.hide()
        self.auto_disarmed_banner.setText("")
        self.rearm_auto_button.hide()

    def update_auto_start(self, status: AutoStartStatus) -> None:
        """Update auto-start countdown overlay, disarmed controls, and stillness hints."""
        if status.mode != "auto" or self.override_checkbox.isChecked():
            self.reset_auto_start_ui()
            return

        if status.state == "COUNTDOWN" and status.countdown_sec is not None:
            self.auto_disarmed_banner.hide()
            self.rearm_auto_button.hide()
            self.auto_countdown_overlay.setText(
                f"SIAP!\nKalibrasi otomatis dalam\n{status.countdown_sec}..."
            )
            self.auto_countdown_overlay.show()
            return

        if status.state == "DISARMED":
            self.auto_countdown_overlay.hide()
            self.auto_disarmed_banner.setText(
                status.message
                or (
                    "Auto-start dijeda. Melangkah keluar frame ≥1 detik "
                    "atau klik 'Aktifkan Auto-Start Lagi'."
                )
            )
            self.auto_disarmed_banner.show()
            self.rearm_auto_button.show()
            return

        self.auto_countdown_overlay.hide()
        self.auto_disarmed_banner.hide()
        self.rearm_auto_button.hide()
        if status.state == "ARMED" and not status.is_still and self._precheck_ready:
            self.precheck_messages_label.setText(
                f"• {status.message or 'Tetap berdiri diam stabil untuk mulai otomatis.'}"
            )

    def reset_precheck(self) -> None:
        """Reset all readiness indicators back to waiting state."""
        self.setUpdatesEnabled(False)
        try:
            self._precheck_ready = False
            self._clear_mirror_warning()
            self._set_pill(self.body_status_pill, "Seluruh Tubuh: Menunggu", "neutral")
            self._set_pill(self.center_status_pill, "Posisi di Tengah: Menunggu", "neutral")
            self._set_pill(self.scale_status_pill, "Jarak & Skala: Menunggu", "neutral")
            self._set_pill(self.lighting_status_pill, "Pencahayaan: Menunggu", "neutral")
            self._update_aruco_pill_visibility(None)
            self.precheck_messages_label.setText(
                "Posisikan peserta di depan kamera lalu pastikan semua lampu indikator hijau."
            )
            self.reset_auto_start_ui()
            self._refresh_start_button()
        finally:
            self.setUpdatesEnabled(True)

    def update_precheck(self, status: PrecheckStatus) -> None:
        """Update readiness indicator pills and Indonesian messages from VisionWorker."""
        if status.mirror_enabled is not None and status.mirror_enabled != self.is_mirrored():
            return
        self.setUpdatesEnabled(False)
        try:
            self._set_pill(
                self.body_status_pill,
                "Seluruh Tubuh: Terlihat" if status.full_body_visible else "Seluruh Tubuh: Belum Lengkap",
                "ok" if status.full_body_visible else "error",
            )
            self._set_pill(
                self.center_status_pill,
                "Posisi di Tengah: OK" if status.centered else "Posisi di Tengah: Geser ke Tengah",
                "ok" if status.centered else "warn",
            )
            self._set_pill(
                self.scale_status_pill,
                "Jarak & Skala: OK" if status.scale_ok else "Jarak & Skala: Sesuaikan Jarak",
                "ok" if status.scale_ok else "warn",
            )
            self._set_pill(
                self.lighting_status_pill,
                "Pencahayaan: OK" if status.lighting_ok else "Pencahayaan: Terlalu Gelap",
                "ok" if status.lighting_ok else "error",
            )
            mirror_msg = next(
                (m for m in status.messages if "terbalik cermin" in m.lower()),
                "",
            )
            self._update_aruco_pill_visibility(
                status.aruco_visible,
                aruco_issue=status.aruco_issue,
                aruco_detected_id=status.aruco_detected_id,
                mirror_message=mirror_msg,
            )

            self._precheck_ready = bool(status.ready)
            if self._mirror_warning_latched and status.messages:
                filtered_messages = [
                    m
                    for m in status.messages
                    if "terbalik cermin" not in m.lower()
                    and "belum terdeteksi. pastikan kartu aruco" not in m.lower()
                ]
                msg_text = (
                    "\n".join(f"• {m}" for m in filtered_messages)
                    if filtered_messages
                    else "• Posisi tubuh siap — gunakan tombol di atas untuk menyesuaikan Cermin Horizontal."
                )
            elif status.messages:
                msg_text = "\n".join(f"• {m}" for m in status.messages)
            else:
                msg_text = "Pemeriksaan siap."
            if self.precheck_messages_label.text() != msg_text:
                self.precheck_messages_label.setText(msg_text)
            self._refresh_start_button()
        finally:
            self.setUpdatesEnabled(True)

    def _flip_button_label(self) -> str:
        if self.mirror_checkbox.isChecked():
            return "Matikan Cermin Horizontal"
        return "Aktifkan Cermin Horizontal Sekarang"

    def _show_mirror_warning(self, message: str) -> None:
        default_msg = (
            "Marker ArUco terdeteksi terbalik cermin (umum pada kamera depan/DroidCam). "
            "Klik tombol di bawah atau pakai kamera belakang / matikan Mirror di DroidCam "
            "(pastikan cetakan kertas tidak terbalik)."
        )
        was_latched = self._mirror_warning_latched
        resolved = message.strip() or self._mirror_warning_message or default_msg
        self._mirror_warning_latched = True
        self._mirror_warning_message = resolved
        self.aruco_mirror_banner.setText(resolved)
        self.aruco_mirror_banner.show()
        self.flip_mirror_button.setText(self._flip_button_label())
        self.flip_mirror_button.show()
        if not was_latched:
            QTimer.singleShot(0, self._scroll_mirror_controls_into_view)

    def _scroll_mirror_controls_into_view(self) -> None:
        if not self._mirror_warning_latched:
            return
        ctrl_widget = self._ctrl_scroll.widget()
        if ctrl_widget is not None and ctrl_widget.layout() is not None:
            ctrl_widget.layout().activate()
            ctrl_widget.adjustSize()
        self._ctrl_scroll.ensureWidgetVisible(self.aruco_mirror_banner, 0, 16)
        self._ctrl_scroll.ensureWidgetVisible(self.flip_mirror_button, 0, 24)

    def _clear_mirror_warning(self) -> None:
        was_latched = self._mirror_warning_latched
        self._mirror_warning_latched = False
        self._mirror_warning_message = ""
        self.aruco_mirror_banner.hide()
        self.aruco_mirror_banner.setText("")
        self.flip_mirror_button.hide()
        if was_latched and self.selected_sensor_mode() == "camera_aruco":
            self._set_pill(self.aruco_status_pill, "Marker ArUco: Menunggu", "neutral")

    def _update_aruco_pill_visibility(
        self,
        aruco_visible: bool | None,
        aruco_issue: str | None = None,
        aruco_detected_id: int | None = None,
        mirror_message: str = "",
    ) -> None:
        if self.selected_sensor_mode() != "camera_aruco":
            self._clear_mirror_warning()
            self._set_pill(
                self.aruco_status_pill,
                "Marker ArUco: Opsional (Mode Pose)",
                "neutral",
            )
            return

        if aruco_visible is True:
            self._clear_mirror_warning()
            self._set_pill(self.aruco_status_pill, "Marker ArUco: Terdeteksi", "ok")
        elif aruco_issue == "mirrored":
            self._show_mirror_warning(mirror_message)
            self._set_pill(
                self.aruco_status_pill,
                "Marker ArUco: Terbalik (Mirror)",
                "warn",
            )
        elif aruco_issue == "wrong_id":
            self._clear_mirror_warning()
            pill_text = (
                f"Marker ArUco: Salah ID (ID {aruco_detected_id})"
                if aruco_detected_id is not None
                else "Marker ArUco: Salah ID"
            )
            self._set_pill(self.aruco_status_pill, pill_text, "warn")
        elif aruco_issue == "rotated":
            self._clear_mirror_warning()
            self._set_pill(self.aruco_status_pill, "Marker ArUco: Miring / Terbalik", "warn")
        elif self._mirror_warning_latched:
            self._show_mirror_warning(self._mirror_warning_message)
            self._set_pill(
                self.aruco_status_pill,
                "Marker ArUco: Terbalik (Mirror)",
                "warn",
            )
        else:
            self._set_pill(self.aruco_status_pill, "Marker ArUco: Belum Terdeteksi", "error")

    def _set_pill(self, label: QLabel, text: str, variant: str) -> None:
        if label.text() != text:
            label.setText(text)
        set_status_variant(label, variant)

    def _refresh_start_button(self) -> None:
        can_start = self._participant is not None and (
            self._precheck_ready or self.override_checkbox.isChecked()
        )
        self.start_calibration_button.setEnabled(can_start)
