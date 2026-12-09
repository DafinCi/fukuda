"""Screen 4: Post-test clinical review, chart inspection, and Save vs Discard gate."""

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QMessageBox,
    QPlainTextEdit,
    QPushButton,
    QSizePolicy,
    QVBoxLayout,
    QWidget,
)

from app.models.domain import CLINICAL_DISCLAIMER_ID, Participant, TestSummary
from app.ui.styles import (
    clinical_flag_variant,
    format_clinical_angle_deg,
    format_completion_status_id,
    format_sensor_mode_id,
    set_status_variant,
)
from app.ui.widgets.metrics_chart import MetricsChart


class ReviewScreen(QWidget):
    """Display locked TestSummary metrics, chart, disclaimer, and Save/Discard controls."""

    save_requested = Signal(str)
    save_with_action_requested = Signal(str, str)
    discard_requested = Signal()

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._summary: TestSummary | None = None
        self._build_ui()
        self._connect_signals()

    def _build_ui(self) -> None:
        root = QVBoxLayout(self)
        root.setContentsMargins(16, 10, 16, 10)
        root.setSpacing(6)

        top_row = QHBoxLayout()
        title = QLabel("4. Review Hasil Pengukuran FST")
        title.setObjectName("ScreenTitle")
        title.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Fixed)
        self.participant_summary_label = QLabel("Belum ada ringkasan tes")
        self.participant_summary_label.setObjectName("MutedLabel")
        self.participant_summary_label.setWordWrap(True)
        self.participant_summary_label.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        self.clinical_flag_pill = QLabel("-")
        self.clinical_flag_pill.setProperty("pill", True)
        self.clinical_flag_pill.setMinimumWidth(165)
        self.clinical_flag_pill.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.clinical_flag_pill.setSizePolicy(
            QSizePolicy.Policy.Fixed,
            QSizePolicy.Policy.Fixed,
        )
        set_status_variant(self.clinical_flag_pill, "neutral")
        top_row.addWidget(title, stretch=1)
        top_row.addSpacing(8)
        top_row.addWidget(self.participant_summary_label, stretch=1)
        top_row.addWidget(self.clinical_flag_pill)
        root.addLayout(top_row)

        self.disclaimer_label = QLabel(CLINICAL_DISCLAIMER_ID)
        self.disclaimer_label.setObjectName("DisclaimerBanner")
        self.disclaimer_label.setWordWrap(True)
        self.disclaimer_label.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        root.addWidget(self.disclaimer_label)

        # Summary metric cards grid
        cards_grid = QGridLayout()
        cards_grid.setSpacing(6)
        _, self.steps_value_label = self._make_metric_card(cards_grid, 0, 0, "Langkah & Status")
        _, self.duration_value_label = self._make_metric_card(cards_grid, 0, 1, "Durasi & Kadensi")
        _, self.yaw_value_label = self._make_metric_card(cards_grid, 0, 2, "Yaw Akhir & Puncak")
        _, self.tilt_value_label = self._make_metric_card(cards_grid, 0, 3, "Tilt Frontal (Kiri/Kanan)")
        _, self.sway_value_label = self._make_metric_card(cards_grid, 1, 0, "Goyangan Lateral (Sway)")
        self.lateral_shift_title, self.lateral_shift_value_label = self._make_metric_card(
            cards_grid, 1, 1, "Estimasi Geser Samping"
        )
        self.forward_shift_title, self.forward_shift_value_label = self._make_metric_card(
            cards_grid, 1, 2, "Estimasi Geser Maju"
        )
        _, self.sensor_value_label = self._make_metric_card(cards_grid, 1, 3, "Mode Sensor & Kualitas")
        root.addLayout(cards_grid)

        self.quality_notes_label = QLabel()
        self.quality_notes_label.setObjectName("WarningBanner")
        self.quality_notes_label.setWordWrap(True)
        self.quality_notes_label.hide()
        root.addWidget(self.quality_notes_label)

        # Chart + examiner notes row
        lower = QHBoxLayout()
        lower.setSpacing(10)

        self.metrics_chart = MetricsChart()
        lower.addWidget(self.metrics_chart, stretch=3)

        notes_card = QFrame()
        notes_card.setObjectName("Card")
        notes_card.setMinimumWidth(260)
        notes_card.setMaximumWidth(380)
        notes_layout = QVBoxLayout(notes_card)
        notes_layout.setContentsMargins(10, 10, 10, 10)
        notes_layout.setSpacing(6)

        notes_title = QLabel("Catatan Pemeriksa")
        notes_title.setObjectName("SectionTitle")
        self.notes_input = QPlainTextEdit()
        self.notes_input.setMinimumHeight(40)
        self.notes_input.setPlaceholderText(
            "Tambahkan catatan pemeriksaan opsional (mis. pusing, posisi lengan, kondisi ruang)..."
        )
        self.save_new_button = QPushButton("Simpan & Peserta Baru")
        self.save_new_button.setProperty("role", "primary")
        self.save_new_button.setMinimumHeight(34)

        self.save_repeat_button = QPushButton("Simpan & Ulangi Peserta Ini")
        self.save_repeat_button.setMinimumHeight(32)

        self.save_button = QPushButton("Simpan & Lihat Riwayat")
        self.save_button.setMinimumHeight(32)

        self.discard_button = QPushButton("Buang & Ulangi Tes")
        self.discard_button.setProperty("role", "danger")
        self.discard_button.setMinimumHeight(32)

        notes_layout.addWidget(notes_title)
        notes_layout.addWidget(self.notes_input, stretch=1)
        notes_layout.addWidget(self.save_new_button)
        notes_layout.addWidget(self.save_repeat_button)
        notes_layout.addWidget(self.save_button)
        notes_layout.addWidget(self.discard_button)

        lower.addWidget(notes_card, stretch=2)
        root.addLayout(lower, stretch=1)

    def _make_metric_card(
        self,
        grid: QGridLayout,
        row: int,
        col: int,
        title_text: str,
    ) -> tuple[QLabel, QLabel]:
        card = QFrame()
        card.setObjectName("MetricCard")
        card.setMinimumWidth(140)
        card.setMinimumHeight(54)
        card.setSizePolicy(
            QSizePolicy.Policy.Expanding,
            QSizePolicy.Policy.Fixed,
        )
        layout = QVBoxLayout(card)
        layout.setContentsMargins(10, 6, 10, 6)
        layout.setSpacing(2)
        title = QLabel(title_text)
        title.setObjectName("MutedLabel")
        title.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Fixed)
        value = QLabel("-")
        value.setWordWrap(True)
        value.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        value.setStyleSheet("font-size: 11pt; font-weight: 700; background-color: transparent;")
        layout.addWidget(title)
        layout.addWidget(value)
        grid.addWidget(card, row, col)
        return title, value

    def _connect_signals(self) -> None:
        self.save_new_button.clicked.connect(
            lambda: self._emit_save("new_participant", emit_legacy=False)
        )
        self.save_repeat_button.clicked.connect(
            lambda: self._emit_save("repeat_participant", emit_legacy=False)
        )
        self.save_button.clicked.connect(
            lambda: self._emit_save("history", emit_legacy=True)
        )
        self.discard_button.clicked.connect(self._on_discard_clicked)

    def _emit_save(self, action: str, *, emit_legacy: bool) -> None:
        notes = self.notes_input.toPlainText().strip()
        if emit_legacy:
            self.save_requested.emit(notes)
        self.save_with_action_requested.emit(notes, action)

    def _on_discard_clicked(self) -> None:
        ans = QMessageBox.question(
            self,
            "Buang Hasil Tes?",
            "Hasil pengukuran ini belum disimpan dan akan hilang. Yakin ingin membuang dan mengulangi tes?",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        )
        if ans == QMessageBox.StandardButton.Yes:
            self.discard_requested.emit()

    def set_review_data(
        self,
        summary: TestSummary,
        participant: Participant | None = None,
    ) -> None:
        """Populate review cards, chart, clinical status, and clear previous notes."""
        self.setUpdatesEnabled(False)
        try:
            self._summary = summary
            self.notes_input.clear()

            if participant is not None:
                extra_parts = [f"Tinggi {participant.height_cm:g} cm"]
                if participant.age is not None:
                    extra_parts.append(f"Usia {participant.age} thn")
                if participant.gender:
                    extra_parts.append(f"JK {participant.gender}")
                self.participant_summary_label.setText(
                    f"Peserta: {participant.full_name} ({participant.nim}) — "
                    + " · ".join(extra_parts)
                )
            else:
                self.participant_summary_label.setText("Ringkasan Sesi Pengukuran")

            self.clinical_flag_pill.setText(f"Referensi: {summary.clinical_flag}")
            set_status_variant(
                self.clinical_flag_pill,
                clinical_flag_variant(summary.clinical_flag),
            )

            self.steps_value_label.setText(
                f"{summary.step_count} / {summary.target_steps} langkah\n"
                f"({format_completion_status_id(summary.completion_status)})"
            )
            self.duration_value_label.setText(
                f"{summary.duration_s:.1f} dtk\n{summary.cadence_spm:.1f} langkah/mnt"
            )
            self.yaw_value_label.setText(
                f"{format_clinical_angle_deg(summary.final_yaw_deg)} ({summary.rotation_direction})\n"
                f"Maks |Yaw|: {summary.max_abs_yaw_deg:.1f}°"
            )
            self.tilt_value_label.setText(
                f"Rata-rata: {summary.mean_tilt_deg:+.1f}° | Abs: {summary.mean_abs_tilt_deg:.1f}°\n"
                f"Puncak |Tilt|: {summary.max_abs_tilt_deg:.1f}°"
            )
            self.sway_value_label.setText(
                f"Rentang: {summary.sway_range_cm:.1f} cm\nRMS: {summary.sway_rms_cm:.1f} cm"
            )
            self.lateral_shift_value_label.setText(
                f"{summary.est_lateral_shift_cm:+.1f} cm\n(Perkiraan lateral)"
            )
            self.forward_shift_value_label.setText(
                f"{summary.est_forward_shift_cm:+.1f} cm\n(Perkiraan maju)"
            )
            self.sensor_value_label.setText(
                f"{format_sensor_mode_id(summary.sensor_mode)}\n"
                + ("Ada catatan kualitas" if summary.quality_notes else "Pelacakan normal")
            )

            if summary.quality_notes:
                self.quality_notes_label.setText(f"Catatan Kualitas: {summary.quality_notes}")
                self.quality_notes_label.show()
            else:
                self.quality_notes_label.hide()

            self.metrics_chart.set_timeseries(summary.timeseries)
        finally:
            self.setUpdatesEnabled(True)
