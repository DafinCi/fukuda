"""Screen 3: Active 3-second calibration and live Fukuda Stepping Test monitor."""

import math

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QMessageBox,
    QProgressBar,
    QPushButton,
    QSizePolicy,
    QVBoxLayout,
    QWidget,
)

from app.core.clinical_criteria import resolve_clinical_thresholds
from app.models.domain import LiveMetrics
from app.ui.styles import format_clinical_angle_deg
from app.ui.widgets.video_canvas import VideoCanvas


class TestScreen(QWidget):
    """Display live calibration countdown, giant step counter, and anatomical telemetry."""

    __test__ = False

    manual_stop_requested = Signal()
    cancel_requested = Signal()

    def __init__(self, target_steps: int = 100, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._target_steps = int(target_steps)
        self._current_state = "IDLE"
        self._current_steps = 0
        self._build_ui()
        self._connect_signals()

    def _build_ui(self) -> None:
        root = QVBoxLayout(self)
        root.setContentsMargins(16, 10, 16, 10)
        root.setSpacing(8)

        title = QLabel("3. Kalibrasi & Pelaksanaan Fukuda Stepping Test")
        title.setObjectName("ScreenTitle")
        title.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Fixed)
        root.addWidget(title)

        body = QHBoxLayout()
        body.setSpacing(14)

        # Left: live video feed with overlaid 3s calibration countdown
        video_card = QFrame()
        video_card.setObjectName("Card")
        video_grid = QGridLayout(video_card)
        video_grid.setContentsMargins(12, 12, 12, 12)

        self.video_canvas = VideoCanvas()
        self.video_canvas.set_placeholder_text("Menunggu umpan kamera...")

        self.countdown_overlay = QLabel()
        self.countdown_overlay.setObjectName("CountdownOverlay")
        self.countdown_overlay.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.countdown_overlay.setWordWrap(True)
        self.countdown_overlay.setMaximumWidth(420)
        self.countdown_overlay.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
        self.countdown_overlay.hide()

        video_grid.addWidget(self.video_canvas, 0, 0)
        video_grid.addWidget(
            self.countdown_overlay,
            0,
            0,
            alignment=Qt.AlignmentFlag.AlignCenter,
        )
        body.addWidget(video_card, stretch=3)

        # Right: giant step counter, direction arrow, telemetry cards, controls
        panel = QFrame()
        panel.setObjectName("Card")
        panel.setMinimumWidth(340)
        panel.setMaximumWidth(560)
        panel_layout = QVBoxLayout(panel)
        panel_layout.setContentsMargins(14, 12, 14, 12)
        panel_layout.setSpacing(8)

        counter_caption = QLabel("JUMLAH LANGKAH")
        counter_caption.setObjectName("SectionTitle")
        counter_caption.setAlignment(Qt.AlignmentFlag.AlignCenter)
        panel_layout.addWidget(counter_caption)

        self.step_counter_label = QLabel(f"0 / {self._target_steps}")
        self.step_counter_label.setObjectName("StepCounterLabel")
        self.step_counter_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.step_counter_label.setSizePolicy(
            QSizePolicy.Policy.Expanding,
            QSizePolicy.Policy.Fixed,
        )
        panel_layout.addWidget(self.step_counter_label)

        self.step_progress = QProgressBar()
        self.step_progress.setRange(0, max(1, self._target_steps))
        self.step_progress.setValue(0)
        self.step_progress.setTextVisible(False)
        panel_layout.addWidget(self.step_progress)

        self.protocol_hint_label = QLabel()
        self.protocol_hint_label.setObjectName("MutedLabel")
        self.protocol_hint_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.protocol_hint_label.setStyleSheet("font-size: 8.5pt; background-color: transparent;")
        self._refresh_protocol_hint()
        panel_layout.addWidget(self.protocol_hint_label)

        self.direction_label = QLabel("● Netral")
        self.direction_label.setObjectName("DirectionBanner")
        self.direction_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.direction_label.setMinimumHeight(36)
        self.direction_label.setSizePolicy(
            QSizePolicy.Policy.Expanding,
            QSizePolicy.Policy.Fixed,
        )
        panel_layout.addWidget(self.direction_label)

        # Telemetry grid (Yaw, Tilt, Sway, Elapsed)
        metrics_grid = QGridLayout()
        metrics_grid.setSpacing(8)
        self.yaw_value_label = self._add_telemetry_card(metrics_grid, 0, 0, "Yaw (Rotasi)")
        self.tilt_value_label = self._add_telemetry_card(metrics_grid, 0, 1, "Tilt (Kemiringan)")
        self.sway_value_label = self._add_telemetry_card(metrics_grid, 1, 0, "Sway Lateral")
        self.elapsed_value_label = self._add_telemetry_card(metrics_grid, 1, 1, "Durasi Tes")
        panel_layout.addLayout(metrics_grid)

        self.warnings_banner = QLabel()
        self.warnings_banner.setObjectName("WarningBanner")
        self.warnings_banner.setWordWrap(True)
        self.warnings_banner.hide()
        panel_layout.addWidget(self.warnings_banner)

        panel_layout.addStretch(1)

        self.manual_stop_button = QPushButton("Selesaikan & Review Sekarang")
        self.manual_stop_button.setProperty("role", "warning")
        self.manual_stop_button.setMinimumHeight(36)
        self.manual_stop_button.setEnabled(False)

        self.cancel_button = QPushButton("Batalkan / Ulangi")
        self.cancel_button.setProperty("role", "danger")
        self.cancel_button.setMinimumHeight(34)

        panel_layout.addWidget(self.manual_stop_button)
        panel_layout.addWidget(self.cancel_button)

        body.addWidget(panel, stretch=2)
        root.addLayout(body, stretch=1)

    def _add_telemetry_card(
        self,
        grid: QGridLayout,
        row: int,
        col: int,
        caption: str,
    ) -> QLabel:
        card = QFrame()
        card.setObjectName("MetricCard")
        card.setMinimumHeight(54)
        card.setSizePolicy(
            QSizePolicy.Policy.Expanding,
            QSizePolicy.Policy.Fixed,
        )
        layout = QVBoxLayout(card)
        layout.setContentsMargins(8, 6, 8, 6)
        layout.setSpacing(2)
        title = QLabel(caption)
        title.setObjectName("MutedLabel")
        value = QLabel("0.0")
        value.setStyleSheet("font-size: 14pt; font-weight: 700; background-color: transparent;")
        layout.addWidget(title)
        layout.addWidget(value)
        grid.addWidget(card, row, col)
        return value

    def _connect_signals(self) -> None:
        self.manual_stop_button.clicked.connect(self.manual_stop_requested.emit)
        self.cancel_button.clicked.connect(self._on_cancel_clicked)

    def _on_cancel_clicked(self) -> None:
        if self._current_state == "RUNNING" or self._current_steps > 0:
            ans = QMessageBox.question(
                self,
                "Batalkan Pengukuran?",
                (
                    f"Tes sedang berjalan ({self._current_steps} langkah terekam). "
                    "Yakin ingin membatalkan dan mengulangi sesi ini?"
                ),
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                QMessageBox.StandardButton.No,
            )
            if ans != QMessageBox.StandardButton.Yes:
                return
        self.cancel_requested.emit()

    def _refresh_protocol_hint(self) -> None:
        th = resolve_clinical_thresholds(self._target_steps)
        hint = (
            f"Protokol {th.protocol_steps} langkah · "
            f"Batas referensi ≤ {th.yaw_threshold_deg:g}° & < {th.displacement_threshold_cm:g} cm"
        )
        if self.protocol_hint_label.text() != hint:
            self.protocol_hint_label.setText(hint)

    def set_target_steps(self, target_steps: int) -> None:
        """Update target step count shown on counter and progress bar."""
        self._target_steps = max(1, int(target_steps))
        self.step_progress.setRange(0, self._target_steps)
        current_text = self.step_counter_label.text().split("/")[0].strip()
        try:
            current_steps = int(current_text)
        except ValueError:
            current_steps = 0
        self.step_counter_label.setText(f"{current_steps} / {self._target_steps}")
        self._refresh_protocol_hint()

    def show_calibrating(self, target_steps: int, duration_s: float = 3.0) -> None:
        """Initialize the 3-second calibration countdown overlay."""
        self.setUpdatesEnabled(False)
        try:
            self._current_state = "CALIBRATING"
            self._current_steps = 0
            self._target_steps = max(1, int(target_steps))
            self.step_counter_label.setText(f"0 / {self._target_steps}")
            self.step_progress.setRange(0, self._target_steps)
            self.step_progress.setValue(0)
            self._refresh_protocol_hint()
            self.direction_label.setText("● Netral")
            self.yaw_value_label.setText("0.0°")
            self.yaw_value_label.setStyleSheet(
                "font-size: 14pt; font-weight: 700; color: #0F172A; background-color: transparent;"
            )
            self.tilt_value_label.setText("0.0°")
            self.sway_value_label.setText("0.0 cm")
            self.elapsed_value_label.setText("0.0 dtk")
            self.warnings_banner.hide()
            self.manual_stop_button.setEnabled(False)

            secs = max(1, int(math.ceil(duration_s)))
            self.countdown_overlay.setText(
                f"KALIBRASI DIAM — {secs}\n"
                "Mata tetap terbuka, luruskan kedua lengan ke depan."
            )
            self.countdown_overlay.show()
        finally:
            self.setUpdatesEnabled(True)

    def update_live_metrics(self, metrics: LiveMetrics) -> None:
        """Refresh giant step counter, anatomical arrow, and countdown overlay."""
        self.setUpdatesEnabled(False)
        try:
            self._current_state = metrics.state
            self._current_steps = int(metrics.step_count)
            target = max(1, int(metrics.target_steps))
            self._target_steps = target
            self._refresh_protocol_hint()
            th = resolve_clinical_thresholds(target)
            step_text = f"{metrics.step_count} / {target}"
            if self.step_counter_label.text() != step_text:
                self.step_counter_label.setText(step_text)
            if self.step_progress.maximum() != target:
                self.step_progress.setRange(0, target)
            clamped_steps = min(metrics.step_count, target)
            if self.step_progress.value() != clamped_steps:
                self.step_progress.setValue(clamped_steps)

            if metrics.rotation_direction == "Kiri":
                dir_text = "◀ Kiri (Anatomi)"
            elif metrics.rotation_direction == "Kanan":
                dir_text = "Kanan (Anatomi) ▶"
            else:
                dir_text = "● Netral"
            if self.direction_label.text() != dir_text:
                self.direction_label.setText(dir_text)

            yaw_txt = format_clinical_angle_deg(metrics.yaw_deg, threshold_deg=th.yaw_threshold_deg)
            yaw_color = (
                "#B91C1C"
                if math.isfinite(metrics.yaw_deg) and abs(metrics.yaw_deg) >= th.yaw_threshold_deg
                else "#0F172A"
            )
            self.yaw_value_label.setStyleSheet(
                f"font-size: 14pt; font-weight: 700; color: {yaw_color}; background-color: transparent;"
            )
            for lbl, txt in (
                (self.yaw_value_label, yaw_txt),
                (self.tilt_value_label, f"{metrics.tilt_deg:+.1f}°"),
                (self.sway_value_label, f"{metrics.sway_cm:+.1f} cm"),
                (self.elapsed_value_label, f"{metrics.elapsed_s:.1f} dtk"),
            ):
                if lbl.text() != txt:
                    lbl.setText(txt)

            if metrics.state in {"CALIBRATING", "READY_COUNTDOWN"}:
                secs = max(1, int(math.ceil(max(0.0, metrics.calibration_remaining_s))))
                if metrics.state == "CALIBRATING":
                    overlay_text = (
                        f"KALIBRASI DIAM — {secs}\n"
                        "Mata tetap terbuka, luruskan kedua lengan ke depan."
                    )
                else:
                    overlay_text = (
                        f"TUTUP MATA — {secs}\n"
                        "Bersiap jalan di tempat saat aba-aba Mulai!"
                    )
                if self.countdown_overlay.text() != overlay_text:
                    self.countdown_overlay.setText(overlay_text)
                if self.countdown_overlay.isHidden():
                    self.countdown_overlay.show()
                self.manual_stop_button.setEnabled(False)
            else:
                if not self.countdown_overlay.isHidden():
                    self.countdown_overlay.hide()
                self.manual_stop_button.setEnabled(metrics.state == "RUNNING")

            if metrics.quality_warnings:
                warn_text = "\n".join(metrics.quality_warnings)
                if self.warnings_banner.text() != warn_text:
                    self.warnings_banner.setText(warn_text)
                if self.warnings_banner.isHidden():
                    self.warnings_banner.show()
            elif not self.warnings_banner.isHidden():
                self.warnings_banner.hide()
        finally:
            self.setUpdatesEnabled(True)
