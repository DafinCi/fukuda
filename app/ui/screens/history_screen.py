"""Screen 5: Saved FST session history, search/date filters, detail chart, and export."""

from datetime import datetime
from pathlib import Path

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QAbstractItemView,
    QFileDialog,
    QFrame,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPushButton,
    QSplitter,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from app.config import AppConfig
from app.data.database import Database, SessionRepository
from app.data.exporter import export_sessions_csv, export_sessions_xlsx
from app.models.domain import CLINICAL_DISCLAIMER_ID, TestSessionRecord
from app.ui.styles import (
    clinical_flag_variant,
    format_completion_status_id,
    format_sensor_mode_id,
    set_status_variant,
)
from app.ui.widgets.metrics_chart import MetricsChart


class _NumericSortItem(QTableWidgetItem):
    """QTableWidgetItem sorting numerically by UserRole + 1 when provided."""

    def __init__(self, display_text: str, sort_value: float) -> None:
        super().__init__(display_text)
        self._sort_value = float(sort_value)

    def __lt__(self, other: QTableWidgetItem) -> bool:
        if isinstance(other, _NumericSortItem):
            return self._sort_value < other._sort_value
        return super().__lt__(other)


class HistoryScreen(QWidget):
    """Browse, filter, inspect, delete, and export saved FST test sessions."""

    session_deleted = Signal(int)

    def __init__(
        self,
        config: AppConfig,
        db: Database,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self._config = config
        self._repo = SessionRepository(db)
        self._sessions: list[TestSessionRecord] = []
        self._session_map: dict[int, TestSessionRecord] = {}

        self._build_ui()
        self._connect_signals()

    def _build_ui(self) -> None:
        root = QVBoxLayout(self)
        root.setContentsMargins(20, 16, 20, 16)
        root.setSpacing(12)

        title = QLabel("5. Riwayat Pengukuran & Ekspor Data")
        title.setObjectName("ScreenTitle")
        root.addWidget(title)

        # Filter & Export toolbar
        toolbar = QHBoxLayout()
        toolbar.setSpacing(8)
        self.search_input = QLineEdit()
        self.search_input.setPlaceholderText("Cari NIM atau Nama peserta...")
        self.date_filter_input = QLineEdit()
        self.date_filter_input.setPlaceholderText("Filter tanggal (YYYY-MM-DD, mis. 2026-12-04)")
        self.date_filter_input.setMaximumWidth(250)
        self.refresh_button = QPushButton("Segarkan")
        self.export_csv_button = QPushButton("Export CSV")
        self.export_xlsx_button = QPushButton("Export Excel (.xlsx)")
        self.export_xlsx_button.setProperty("role", "primary")

        toolbar.addWidget(self.search_input, stretch=2)
        toolbar.addWidget(self.date_filter_input, stretch=1)
        toolbar.addWidget(self.refresh_button)
        toolbar.addWidget(self.export_csv_button)
        toolbar.addWidget(self.export_xlsx_button)
        root.addLayout(toolbar)

        self.status_banner = QLabel()
        self.status_banner.setObjectName("StatusBanner")
        self.status_banner.setWordWrap(True)
        self.status_banner.hide()
        root.addWidget(self.status_banner)

        splitter = QSplitter(Qt.Orientation.Horizontal)

        # Left: sortable sessions table
        table_card = QFrame()
        table_card.setObjectName("Card")
        table_layout = QVBoxLayout(table_card)
        table_layout.setContentsMargins(10, 10, 10, 10)

        self.table = QTableWidget(0, 8)
        self.table.setHorizontalHeaderLabels(
            [
                "Waktu Tes",
                "NIM",
                "Nama",
                "Langkah",
                "Yaw Akhir",
                "Arah",
                "Status Klinis",
                "Mode",
            ]
        )
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.table.verticalHeader().setVisible(False)
        self.table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.ResizeToContents)
        self.table.horizontalHeader().setSectionResizeMode(2, QHeaderView.ResizeMode.Stretch)
        table_layout.addWidget(self.table)
        splitter.addWidget(table_card)

        # Right: selected session details + chart + delete
        detail_card = QFrame()
        detail_card.setObjectName("Card")
        detail_card.setMinimumWidth(360)
        detail_layout = QVBoxLayout(detail_card)
        detail_layout.setContentsMargins(14, 14, 14, 14)
        detail_layout.setSpacing(10)

        detail_header = QHBoxLayout()
        detail_title = QLabel("Detail Sesi Terpilih")
        detail_title.setObjectName("SectionTitle")
        self.detail_flag_pill = QLabel("-")
        self.detail_flag_pill.setProperty("pill", True)
        set_status_variant(self.detail_flag_pill, "neutral")
        detail_header.addWidget(detail_title)
        detail_header.addStretch(1)
        detail_header.addWidget(self.detail_flag_pill)
        detail_layout.addLayout(detail_header)

        self.detail_summary_label = QLabel(
            "Pilih satu sesi pada tabel untuk melihat detail dan grafik."
        )
        self.detail_summary_label.setWordWrap(True)
        detail_layout.addWidget(self.detail_summary_label)

        self.detail_chart = MetricsChart()
        detail_layout.addWidget(self.detail_chart, stretch=1)

        self.detail_disclaimer_label = QLabel(CLINICAL_DISCLAIMER_ID)
        self.detail_disclaimer_label.setObjectName("DisclaimerBanner")
        self.detail_disclaimer_label.setWordWrap(True)
        detail_layout.addWidget(self.detail_disclaimer_label)

        self.delete_button = QPushButton("Hapus Sesi")
        self.delete_button.setProperty("role", "danger")
        self.delete_button.setEnabled(False)
        detail_layout.addWidget(self.delete_button, alignment=Qt.AlignmentFlag.AlignRight)

        splitter.addWidget(detail_card)
        splitter.setStretchFactor(0, 3)
        splitter.setStretchFactor(1, 2)
        root.addWidget(splitter, stretch=1)

    def _connect_signals(self) -> None:
        self.search_input.textChanged.connect(lambda _text: self.refresh_sessions())
        self.date_filter_input.textChanged.connect(lambda _text: self.refresh_sessions())
        self.refresh_button.clicked.connect(self.refresh_sessions)
        self.table.itemSelectionChanged.connect(self._on_selection_changed)
        self.delete_button.clicked.connect(self._on_delete_clicked)
        self.export_csv_button.clicked.connect(lambda: self.export_csv())
        self.export_xlsx_button.clicked.connect(lambda: self.export_xlsx())

    def refresh_sessions(self) -> None:
        """Query SQLite using current search/date filters and repopulate the table."""
        query = self.search_input.text().strip()
        date_prefix = self.date_filter_input.text().strip()
        self._sessions = self._repo.list_sessions(query=query, date_prefix=date_prefix)
        self._session_map = {rec.id: rec for rec in self._sessions}

        self.table.setSortingEnabled(False)
        self.table.setRowCount(len(self._sessions))
        for row_idx, rec in enumerate(self._sessions):
            summary = rec.summary

            time_item = QTableWidgetItem(rec.tested_at.replace("T", " "))
            time_item.setData(Qt.ItemDataRole.UserRole, rec.id)
            nim_item = QTableWidgetItem(rec.participant_nim)
            name_item = QTableWidgetItem(rec.participant_name)
            steps_item = _NumericSortItem(
                f"{summary.step_count} / {summary.target_steps}",
                float(summary.step_count),
            )
            yaw_item = _NumericSortItem(
                f"{summary.final_yaw_deg:+.1f}°",
                float(summary.final_yaw_deg),
            )
            dir_item = QTableWidgetItem(summary.rotation_direction)
            flag_item = QTableWidgetItem(summary.clinical_flag)
            mode_item = QTableWidgetItem(format_sensor_mode_id(summary.sensor_mode))

            self.table.setItem(row_idx, 0, time_item)
            self.table.setItem(row_idx, 1, nim_item)
            self.table.setItem(row_idx, 2, name_item)
            self.table.setItem(row_idx, 3, steps_item)
            self.table.setItem(row_idx, 4, yaw_item)
            self.table.setItem(row_idx, 5, dir_item)
            self.table.setItem(row_idx, 6, flag_item)
            self.table.setItem(row_idx, 7, mode_item)

        self.table.setSortingEnabled(True)
        if self._sessions:
            self.table.selectRow(0)
        else:
            self._clear_detail()

    def selected_session(self) -> TestSessionRecord | None:
        """Return currently selected TestSessionRecord from table, or None."""
        selected = self.table.selectedItems()
        if not selected:
            return None
        row = selected[0].row()
        id_item = self.table.item(row, 0)
        if id_item is None:
            return None
        session_id = id_item.data(Qt.ItemDataRole.UserRole)
        if session_id is None:
            return None
        return self._session_map.get(int(session_id))

    def _on_selection_changed(self) -> None:
        record = self.selected_session()
        if record is None:
            self._clear_detail()
            return
        self._render_detail(record)

    def _clear_detail(self) -> None:
        self.detail_flag_pill.setText("-")
        set_status_variant(self.detail_flag_pill, "neutral")
        self.detail_summary_label.setText(
            "Tidak ada sesi yang dipilih atau cocok dengan filter."
        )
        self.detail_chart.clear()
        self.delete_button.setEnabled(False)

    def _render_detail(self, rec: TestSessionRecord) -> None:
        s = rec.summary
        self.detail_flag_pill.setText(f"Referensi: {s.clinical_flag}")
        set_status_variant(self.detail_flag_pill, clinical_flag_variant(s.clinical_flag))

        lines = [
            f"Peserta: {rec.participant_name} ({rec.participant_nim}) | Tinggi: {rec.participant_height_cm:g} cm",
            f"Waktu Tes: {rec.tested_at.replace('T', ' ')} | Mode: {format_sensor_mode_id(s.sensor_mode)}",
            f"Langkah: {s.step_count} / {s.target_steps} ({format_completion_status_id(s.completion_status)}) | "
            f"Durasi: {s.duration_s:.1f} dtk | Kadensi: {s.cadence_spm:.1f} /mnt",
            f"Yaw Akhir: {s.final_yaw_deg:+.1f}° ({s.rotation_direction}) | Maks |Yaw|: {s.max_abs_yaw_deg:.1f}°",
            f"Tilt Rata-rata: {s.mean_tilt_deg:+.1f}° | Abs: {s.mean_abs_tilt_deg:.1f}° | Puncak: {s.max_abs_tilt_deg:.1f}°",
            f"Sway: Rentang {s.sway_range_cm:.1f} cm | RMS {s.sway_rms_cm:.1f} cm",
            f"Estimasi Geser Samping: {s.est_lateral_shift_cm:+.1f} cm | Estimasi Geser Maju: {s.est_forward_shift_cm:+.1f} cm",
        ]
        if s.quality_notes:
            lines.append(f"Catatan Kualitas: {s.quality_notes}")
        if rec.examiner_notes:
            lines.append(f"Catatan Pemeriksa: {rec.examiner_notes}")

        self.detail_summary_label.setText("\n".join(lines))
        self.detail_chart.set_timeseries(s.timeseries)
        self.delete_button.setEnabled(True)

    def _on_delete_clicked(self) -> None:
        record = self.selected_session()
        if record is None:
            return
        reply = QMessageBox.question(
            self,
            "Konfirmasi Hapus Sesi",
            f"Hapus sesi tes #{record.id} milik {record.participant_name} ({record.participant_nim})?",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        )
        if reply != QMessageBox.StandardButton.Yes:
            return
        if self._repo.delete_session(record.id):
            self.show_status(f"Sesi #{record.id} telah dihapus dari database.")
            self.session_deleted.emit(record.id)
            self.refresh_sessions()

    def export_csv(self, output_path: Path | None = None) -> Path | None:
        """Export currently filtered sessions to UTF-8-SIG CSV in data/exports/."""
        return self._export_with_dialog(
            extension="csv",
            dialog_title="Simpan Export CSV (SPSS / Excel)",
            file_filter="File CSV (*.csv)",
            exporter_fn=export_sessions_csv,
            output_path=output_path,
        )

    def export_xlsx(self, output_path: Path | None = None) -> Path | None:
        """Export currently filtered sessions to an Excel (.xlsx) workbook."""
        return self._export_with_dialog(
            extension="xlsx",
            dialog_title="Simpan Export Excel (.xlsx)",
            file_filter="Workbook Excel (*.xlsx)",
            exporter_fn=export_sessions_xlsx,
            output_path=output_path,
        )

    def _export_with_dialog(
        self,
        *,
        extension: str,
        dialog_title: str,
        file_filter: str,
        exporter_fn,
        output_path: Path | None,
    ) -> Path | None:
        if not self._sessions and output_path is None:
            self.show_status("Belum ada data sesi yang dapat diekspor.", is_error=True)
            return None

        target = output_path
        if target is None:
            self._config.ensure_data_dirs()
            stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
            default_path = self._config.exports_dir / f"fukuda_fst_{stamp}.{extension}"
            chosen, _ = QFileDialog.getSaveFileName(
                self,
                dialog_title,
                str(default_path),
                file_filter,
            )
            if not chosen:
                return None
            target = Path(chosen)
            if target.suffix.lower() != f".{extension}":
                target = target.with_suffix(f".{extension}")

        try:
            written = exporter_fn(self._sessions, target)
        except OSError as exc:
            self.show_status(
                f"Gagal mengekspor berkas ke {target}: {exc}. "
                "Pastikan file tidak sedang dibuka di aplikasi lain.",
                is_error=True,
            )
            return None

        self.show_status(
            f"Berhasil mengekspor {len(self._sessions)} sesi ke {written}"
        )
        return written

    def clear_status(self) -> None:
        """Hide any previous status banner."""
        self.status_banner.hide()

    def show_status(self, message: str, *, is_error: bool = False) -> None:
        """Display a non-blocking status or error banner on HistoryScreen."""
        set_status_variant(self.status_banner, "error" if is_error else "ok")
        self.status_banner.setText(message)
        self.status_banner.show()
