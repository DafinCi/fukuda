"""Screen 4: Post-test dual-audience clinical review, floor map, chart inspection, and Save/Discard."""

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

from app.core.clinical_criteria import interpret_test_summary
from app.models.domain import CLINICAL_DISCLAIMER_ID, Participant, TestSummary
from app.ui.styles import (
    clinical_flag_variant,
    format_clinical_angle_deg,
    format_completion_status_id,
    format_sensor_mode_id,
    set_status_variant,
)
from app.ui.widgets.result_tabs import ResultVisualizationTabs


class ReviewScreen(QWidget):
    """Display dual-audience interpretation, 4 primary cards, 3-tab visuals, and Save/Discard."""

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
        root.setContentsMargins(16, 8, 16, 8)
        root.setSpacing(6)

        top_row = QHBoxLayout()
        title = QLabel("4. Review Hasil Pengukuran FST")
        title.setObjectName("ScreenTitle")
        title.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Fixed)
        self.participant_summary_label = QLabel("Belum ada ringkasan tes")
        self.participant_summary_label.setObjectName("MutedLabel")
        self.participant_summary_label.setWordWrap(True)
        self.participant_summary_label.setSizePolicy(
            QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred
        )
        self.clinical_flag_pill = QLabel("-")
        self.clinical_flag_pill.setProperty("pill", True)
        self.clinical_flag_pill.setMinimumWidth(175)
        self.clinical_flag_pill.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.clinical_flag_pill.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)
        set_status_variant(self.clinical_flag_pill, "neutral")
        top_row.addWidget(title, stretch=1)
        top_row.addSpacing(8)
        top_row.addWidget(self.participant_summary_label, stretch=1)
        top_row.addWidget(self.clinical_flag_pill)
        root.addLayout(top_row)

        # Compact dual-audience interpretation + clinical disclaimer banner
        self.interpretation_banner = QFrame()
        self.interpretation_banner.setObjectName("InterpretationBanner")
        self.interpretation_banner.setSizePolicy(
            QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred
        )
        set_status_variant(self.interpretation_banner, "neutral")
        banner_layout = QVBoxLayout(self.interpretation_banner)
        banner_layout.setContentsMargins(10, 6, 10, 6)
        banner_layout.setSpacing(2)

        self.interpretation_headline_label = QLabel("Ringkasan Hasil Pengukuran")
        self.interpretation_headline_label.setStyleSheet(
            "font-size: 10.5pt; font-weight: 700; background-color: transparent;"
        )
        self.interpretation_headline_label.setWordWrap(True)

        self.interpretation_body_label = QLabel("Menunggu data sesi...")
        self.interpretation_body_label.setStyleSheet(
            "font-size: 9.5pt; background-color: transparent;"
        )
        self.interpretation_body_label.setWordWrap(True)

        self.disclaimer_label = QLabel(CLINICAL_DISCLAIMER_ID)
        self.disclaimer_label.setObjectName("MutedLabel")
        self.disclaimer_label.setStyleSheet("font-size: 8.5pt; background-color: transparent;")
        self.disclaimer_label.setWordWrap(True)

        banner_layout.addWidget(self.interpretation_headline_label)
        banner_layout.addWidget(self.interpretation_body_label)
        banner_layout.addWidget(self.disclaimer_label)
        root.addWidget(self.interpretation_banner)

        # 1 row x 4 primary dual-audience metric cards
        cards_grid = QGridLayout()
        cards_grid.setSpacing(6)
        _, self.steps_value_label, _ = self._make_metric_card(
            cards_grid,
            0,
            "Langkah & Protokol",
            "Jumlah langkah terekam terhadap protokol baku FST (50 atau 100 langkah).",
            with_badge=False,
        )
        _, self.yaw_value_label, self.yaw_badge_label = self._make_metric_card(
            cards_grid,
            1,
            "Putaran Badan (Yaw)",
            "Arah dan sudut putaran badan dari posisi hadap awal. Melebihi batas menunjukkan deviasi rotasi.",
            with_badge=True,
        )
        self.displacement_title_label, self.displacement_value_label, self.displacement_badge_label = (
            self._make_metric_card(
                cards_grid,
                2,
                "Pergeseran Posisi (2D)",
                "Jarak total bergeser dari titik awal (gabungan geser samping & estimasi geser maju kamera tunggal).",
                with_badge=True,
            )
        )
        _, self.stability_value_label, _ = self._make_metric_card(
            cards_grid,
            3,
            "Stabilitas Tubuh",
            "Kestabilan goyangan samping (Sway RMS) dan kemiringan tubuh (Tilt) selama melangkah.",
            with_badge=False,
        )
        root.addLayout(cards_grid)

        self.quality_notes_label = QLabel()
        self.quality_notes_label.setObjectName("WarningBanner")
        self.quality_notes_label.setWordWrap(True)
        self.quality_notes_label.hide()
        root.addWidget(self.quality_notes_label)

        # Lower area: 3-tab visualization (left) + examiner notes & Save/Discard (right)
        lower = QHBoxLayout()
        lower.setSpacing(10)

        self.result_tabs = ResultVisualizationTabs()
        self.metrics_chart = self.result_tabs.metrics_chart
        lower.addWidget(self.result_tabs, stretch=3)

        notes_card = QFrame()
        notes_card.setObjectName("Card")
        notes_card.setMinimumWidth(250)
        notes_card.setMaximumWidth(370)
        notes_layout = QVBoxLayout(notes_card)
        notes_layout.setContentsMargins(10, 8, 10, 8)
        notes_layout.setSpacing(5)

        notes_title = QLabel("Catatan Pemeriksa")
        notes_title.setObjectName("SectionTitle")
        self.notes_input = QPlainTextEdit()
        self.notes_input.setMinimumHeight(36)
        self.notes_input.setPlaceholderText(
            "Tambahkan catatan opsional (mis. pusing, posisi lengan, kondisi ruang)..."
        )
        self.save_new_button = QPushButton("Simpan & Peserta Baru")
        self.save_new_button.setProperty("role", "primary")
        self.save_new_button.setMinimumHeight(32)

        self.save_repeat_button = QPushButton("Simpan & Ulangi Peserta Ini")
        self.save_repeat_button.setMinimumHeight(30)

        self.save_button = QPushButton("Simpan & Lihat Riwayat")
        self.save_button.setMinimumHeight(30)

        self.discard_button = QPushButton("Buang & Ulangi Tes")
        self.discard_button.setProperty("role", "danger")
        self.discard_button.setMinimumHeight(30)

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
        col: int,
        title_text: str,
        tooltip_text: str,
        *,
        with_badge: bool,
    ) -> tuple[QLabel, QLabel, QLabel | None]:
        card = QFrame()
        card.setObjectName("MetricCard")
        card.setMinimumWidth(140)
        card.setMinimumHeight(54)
        card.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        card.setToolTip(tooltip_text)

        layout = QVBoxLayout(card)
        layout.setContentsMargins(9, 5, 9, 5)
        layout.setSpacing(2)

        header_row = QHBoxLayout()
        header_row.setContentsMargins(0, 0, 0, 0)
        header_row.setSpacing(4)
        title = QLabel(title_text)
        title.setObjectName("MutedLabel")
        title.setStyleSheet("font-size: 8.5pt; font-weight: 600; background-color: transparent;")
        title.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Fixed)
        header_row.addWidget(title, stretch=1)

        badge: QLabel | None = None
        if with_badge:
            badge = QLabel("-")
            badge.setObjectName("MicroBadge")
            set_status_variant(badge, "neutral")
            header_row.addWidget(badge)

        value = QLabel("-")
        value.setWordWrap(True)
        value.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred)
        value.setStyleSheet("font-size: 10pt; font-weight: 700; background-color: transparent;")

        layout.addLayout(header_row)
        layout.addWidget(value)
        grid.addWidget(card, 0, col)
        return title, value, badge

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
        """Populate interpretation banner, 4 primary cards, 3-tab visuals, and reset notes."""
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

            interp = interpret_test_summary(summary, use_stored_flag=False)
            th = interp.thresholds
            flag_variant = clinical_flag_variant(summary.clinical_flag)

            self.clinical_flag_pill.setText(f"Referensi: {summary.clinical_flag}")
            set_status_variant(self.clinical_flag_pill, flag_variant)

            set_status_variant(self.interpretation_banner, flag_variant)
            self.interpretation_headline_label.setText(interp.headline)
            self.interpretation_body_label.setText(interp.plain_summary)
            self.interpretation_banner.setToolTip(interp.clinical_note)

            self.steps_value_label.setText(
                f"{summary.step_count} / {summary.target_steps} langkah\n"
                f"{format_completion_status_id(summary.completion_status)} · {summary.duration_s:.1f} dtk"
            )
            self.yaw_value_label.setText(
                f"{format_clinical_angle_deg(summary.final_yaw_deg, threshold_deg=th.yaw_threshold_deg)} "
                f"({summary.rotation_direction})\nMaks |Yaw|: {summary.max_abs_yaw_deg:.1f}°"
            )
            if self.yaw_badge_label is not None:
                if summary.step_count < summary.target_steps:
                    self.yaw_badge_label.setText("Belum Selesai")
                    set_status_variant(self.yaw_badge_label, "warn")
                elif interp.yaw_exceeded:
                    self.yaw_badge_label.setText(f"≥ {th.yaw_threshold_deg:g}°")
                    set_status_variant(self.yaw_badge_label, "error")
                else:
                    self.yaw_badge_label.setText(f"≤ {th.yaw_threshold_deg:g}°")
                    set_status_variant(self.yaw_badge_label, "ok")

            self.displacement_value_label.setText(
                f"{interp.total_displacement_cm:.1f} cm (Total 2D)\n"
                f"Samping {summary.est_lateral_shift_cm:+.1f} · Estimasi {summary.est_forward_shift_cm:+.1f}*"
            )
            if self.displacement_badge_label is not None:
                if summary.step_count < summary.target_steps:
                    self.displacement_badge_label.setText("Belum Selesai")
                    set_status_variant(self.displacement_badge_label, "warn")
                elif interp.displacement_exceeded:
                    self.displacement_badge_label.setText(f"≥ {th.displacement_threshold_cm:g} cm")
                    set_status_variant(self.displacement_badge_label, "warn")
                else:
                    self.displacement_badge_label.setText(f"< {th.displacement_threshold_cm:g} cm")
                    set_status_variant(self.displacement_badge_label, "ok")

            self.stability_value_label.setText(
                f"Sway RMS {summary.sway_rms_cm:.1f} cm\n"
                f"Tilt maks {summary.max_abs_tilt_deg:.1f}° · {format_sensor_mode_id(summary.sensor_mode)}"
            )

            if summary.quality_notes:
                self.quality_notes_label.setText(f"Catatan Kualitas: {summary.quality_notes}")
                self.quality_notes_label.show()
            else:
                self.quality_notes_label.hide()

            self.result_tabs.set_result(summary, interp, reset_tab=True)
        finally:
            self.setUpdatesEnabled(True)
