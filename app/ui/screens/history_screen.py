"""Screen 5: Saved FST session history with Model/View table, lazy chart loading, and async export."""

from datetime import datetime
from pathlib import Path
from typing import Any

from PySide6.QtCore import (
    QAbstractTableModel,
    QEventLoop,
    QModelIndex,
    QPersistentModelIndex,
    QSortFilterProxyModel,
    Qt,
    Signal,
)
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
    QScrollArea,
    QSizePolicy,
    QSplitter,
    QTableView,
    QVBoxLayout,
    QWidget,
)

from app.core.clinical_criteria import interpret_test_summary
from app.config import AppConfig
from app.data.database import Database, SessionRepository
from app.data.exporter import export_sessions_csv, export_sessions_xlsx
from app.models.domain import CLINICAL_DISCLAIMER_ID, TestSessionRecord, TimeseriesPoint
from app.ui.styles import (
    clinical_flag_variant,
    format_clinical_angle_deg,
    format_completion_status_id,
    format_sensor_mode_id,
    set_status_variant,
)
from app.ui.widgets.result_tabs import ResultVisualizationTabs
from app.workers.background_task import run_off_main_thread

_HEADERS: tuple[str, ...] = (
    "Waktu Tes",
    "NIM",
    "Nama",
    "Langkah",
    "Yaw Akhir",
    "Arah",
    "Status Klinis",
    "Mode",
)
_SORT_ROLE = int(Qt.ItemDataRole.UserRole) + 1


class SessionsTableModel(QAbstractTableModel):
    """Lightweight Model/View backing store for FST history rows (zero QTableWidgetItem churn)."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._records: list[TestSessionRecord] = []

    def set_records(self, records: list[TestSessionRecord]) -> None:
        self.beginResetModel()
        self._records = list(records)
        self.endResetModel()

    def record_at(self, row: int) -> TestSessionRecord | None:
        if 0 <= row < len(self._records):
            return self._records[row]
        return None

    def rowCount(
        self,
        parent: QModelIndex | QPersistentModelIndex = QModelIndex(),
    ) -> int:
        if parent.isValid():
            return 0
        return len(self._records)

    def columnCount(
        self,
        parent: QModelIndex | QPersistentModelIndex = QModelIndex(),
    ) -> int:
        if parent.isValid():
            return 0
        return len(_HEADERS)

    def headerData(
        self,
        section: int,
        orientation: Qt.Orientation,
        role: int = Qt.ItemDataRole.DisplayRole,
    ) -> Any:
        if role == Qt.ItemDataRole.DisplayRole and orientation == Qt.Orientation.Horizontal:
            if 0 <= section < len(_HEADERS):
                return _HEADERS[section]
        return None

    def data(
        self,
        index: QModelIndex | QPersistentModelIndex,
        role: int = Qt.ItemDataRole.DisplayRole,
    ) -> Any:
        if not index.isValid():
            return None
        row = index.row()
        col = index.column()
        if not (0 <= row < len(self._records)):
            return None

        rec = self._records[row]
        summary = rec.summary

        if role == Qt.ItemDataRole.UserRole:
            return rec.id

        if role == _SORT_ROLE:
            if col == 0:
                return rec.tested_at
            if col == 1:
                return rec.participant_nim
            if col == 2:
                return rec.participant_name.lower()
            if col == 3:
                return float(summary.step_count)
            if col == 4:
                return float(summary.final_yaw_deg)
            if col == 5:
                return summary.rotation_direction
            if col == 6:
                return summary.clinical_flag
            if col == 7:
                return format_sensor_mode_id(summary.sensor_mode)
            return None

        if role == Qt.ItemDataRole.DisplayRole:
            if col == 0:
                return rec.tested_at.replace("T", " ")
            if col == 1:
                return rec.participant_nim
            if col == 2:
                return rec.participant_name
            if col == 3:
                return f"{summary.step_count} / {summary.target_steps}"
            if col == 4:
                return format_clinical_angle_deg(summary.final_yaw_deg)
            if col == 5:
                return summary.rotation_direction
            if col == 6:
                return summary.clinical_flag
            if col == 7:
                return format_sensor_mode_id(summary.sensor_mode)

        return None


class _SessionsFilterProxyModel(QSortFilterProxyModel):
    """In-memory NIM/name + date prefix filter and numeric sorter without SQLite stalls."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._query = ""
        self._date_prefix = ""
        self.setSortRole(_SORT_ROLE)
        self.setDynamicSortFilter(True)

    def set_filters(self, query: str, date_prefix: str) -> None:
        cleaned_query = query.strip().lower()
        cleaned_date = date_prefix.strip()
        if cleaned_query == self._query and cleaned_date == self._date_prefix:
            return
        if hasattr(self, "beginFilterChange") and hasattr(self, "endFilterChange"):
            self.beginFilterChange()
            self._query = cleaned_query
            self._date_prefix = cleaned_date
            self.endFilterChange(QSortFilterProxyModel.Direction.Rows)
        else:
            self._query = cleaned_query
            self._date_prefix = cleaned_date
            self.invalidateFilter()

    def filterAcceptsRow(
        self,
        source_row: int,
        source_parent: QModelIndex | QPersistentModelIndex,
    ) -> bool:
        del source_parent
        src = self.sourceModel()
        if not isinstance(src, SessionsTableModel):
            return True
        rec = src.record_at(source_row)
        if rec is None:
            return False
        if self._query:
            if (
                self._query not in rec.participant_nim.lower()
                and self._query not in rec.participant_name.lower()
            ):
                return False
        if self._date_prefix and not rec.tested_at.startswith(self._date_prefix):
            return False
        return True


class _SessionsTableView(QTableView):
    """QTableView with thin rowCount()/columnCount() convenience helpers."""

    def rowCount(self) -> int:
        model = self.model()
        return model.rowCount() if model is not None else 0

    def columnCount(self) -> int:
        model = self.model()
        return model.columnCount() if model is not None else 0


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
        self._timeseries_cache: dict[int, tuple[TimeseriesPoint, ...]] = {}
        self._export_in_progress = False
        self._active_export_loops: set[QEventLoop] = set()

        self._table_model = SessionsTableModel(self)
        self._proxy_model = _SessionsFilterProxyModel(self)
        self._proxy_model.setSourceModel(self._table_model)

        self._build_ui()
        self._connect_signals()

    def _build_ui(self) -> None:
        root = QVBoxLayout(self)
        root.setContentsMargins(16, 10, 16, 10)
        root.setSpacing(8)

        title = QLabel("5. Riwayat Pengukuran & Ekspor Data")
        title.setObjectName("ScreenTitle")
        root.addWidget(title)

        # Filter & Export toolbar
        toolbar = QHBoxLayout()
        toolbar.setSpacing(6)
        self.search_input = QLineEdit()
        self.search_input.setPlaceholderText("Cari NIM atau Nama peserta...")
        self.date_filter_input = QLineEdit()
        self.date_filter_input.setPlaceholderText("Filter tanggal (YYYY-MM-DD, mis. 2026-12-04)")
        self.date_filter_input.setMaximumWidth(210)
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

        # Left: virtualized sortable Model/View sessions table
        table_card = QFrame()
        table_card.setObjectName("Card")
        table_layout = QVBoxLayout(table_card)
        table_layout.setContentsMargins(10, 10, 10, 10)

        self.table = _SessionsTableView()
        self.table.setMinimumWidth(260)
        self.table.setModel(self._proxy_model)
        self.table.setSortingEnabled(True)
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.table.verticalHeader().setVisible(False)
        self.table.verticalHeader().setDefaultSectionSize(30)
        self.table.setAlternatingRowColors(False)

        header = self.table.horizontalHeader()
        header.setSectionResizeMode(QHeaderView.ResizeMode.Interactive)
        header.setSectionResizeMode(2, QHeaderView.ResizeMode.Stretch)
        for col_idx, width in (
            (0, 118),
            (1, 74),
            (3, 62),
            (4, 68),
            (5, 52),
            (6, 86),
            (7, 66),
        ):
            self.table.setColumnWidth(col_idx, width)

        table_layout.addWidget(self.table)
        splitter.addWidget(table_card)

        # Right: selected session details + chart + delete
        detail_card = QFrame()
        detail_card.setObjectName("Card")
        detail_card.setMinimumWidth(300)
        detail_layout = QVBoxLayout(detail_card)
        detail_layout.setContentsMargins(10, 10, 10, 10)
        detail_layout.setSpacing(6)

        detail_header = QHBoxLayout()
        detail_title = QLabel("Detail Sesi Terpilih")
        detail_title.setObjectName("SectionTitle")
        self.detail_flag_pill = QLabel("-")
        self.detail_flag_pill.setProperty("pill", True)
        self.detail_flag_pill.setMinimumWidth(165)
        self.detail_flag_pill.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.detail_flag_pill.setSizePolicy(
            QSizePolicy.Policy.Fixed,
            QSizePolicy.Policy.Fixed,
        )
        set_status_variant(self.detail_flag_pill, "neutral")
        detail_header.addWidget(detail_title)
        detail_header.addStretch(1)
        detail_header.addWidget(self.detail_flag_pill)
        detail_layout.addLayout(detail_header)

        # Compact participant header + dual-audience narrative banner + 3-tab visuals
        self.detail_summary_label = QLabel(
            "Pilih satu sesi pada tabel untuk melihat ringkasan, peta lantai, dan grafik."
        )
        self.detail_summary_label.setWordWrap(True)
        self.detail_summary_label.setStyleSheet("font-size: 9pt; background-color: transparent;")
        detail_layout.addWidget(self.detail_summary_label)

        self.detail_interpretation_banner = QFrame()
        self.detail_interpretation_banner.setObjectName("InterpretationBanner")
        self.detail_interpretation_banner.setSizePolicy(
            QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred
        )
        set_status_variant(self.detail_interpretation_banner, "neutral")
        detail_banner_layout = QVBoxLayout(self.detail_interpretation_banner)
        detail_banner_layout.setContentsMargins(8, 5, 8, 5)
        detail_banner_layout.setSpacing(2)
        self.detail_headline_label = QLabel("Belum ada sesi dipilih")
        self.detail_headline_label.setStyleSheet(
            "font-size: 9.5pt; font-weight: 700; background-color: transparent;"
        )
        self.detail_headline_label.setWordWrap(True)
        self.detail_body_label = QLabel("")
        self.detail_body_label.setStyleSheet("font-size: 8.5pt; background-color: transparent;")
        self.detail_body_label.setWordWrap(True)
        detail_banner_layout.addWidget(self.detail_headline_label)
        detail_banner_layout.addWidget(self.detail_body_label)
        detail_layout.addWidget(self.detail_interpretation_banner)

        self.detail_tabs = ResultVisualizationTabs()
        self.detail_chart = self.detail_tabs.metrics_chart
        detail_layout.addWidget(self.detail_tabs, stretch=1)

        footer_row = QHBoxLayout()
        self.detail_disclaimer_label = QLabel(CLINICAL_DISCLAIMER_ID)
        self.detail_disclaimer_label.setObjectName("MutedLabel")
        self.detail_disclaimer_label.setStyleSheet("font-size: 8pt; background-color: transparent;")
        self.detail_disclaimer_label.setWordWrap(True)
        self.delete_button = QPushButton("Hapus Sesi")
        self.delete_button.setProperty("role", "danger")
        self.delete_button.setEnabled(False)
        footer_row.addWidget(self.detail_disclaimer_label, stretch=1)
        footer_row.addWidget(self.delete_button)
        detail_layout.addLayout(footer_row)

        splitter.addWidget(detail_card)
        splitter.setStretchFactor(0, 3)
        splitter.setStretchFactor(1, 2)
        root.addWidget(splitter, stretch=1)

    def _connect_signals(self) -> None:
        self.search_input.textChanged.connect(lambda _text: self._apply_filters())
        self.date_filter_input.textChanged.connect(lambda _text: self._apply_filters())
        self.refresh_button.clicked.connect(self.refresh_sessions)
        sel_model = self.table.selectionModel()
        if sel_model is not None:
            sel_model.selectionChanged.connect(lambda *_args: self._on_selection_changed())
        self.delete_button.clicked.connect(self._on_delete_clicked)
        self.export_csv_button.clicked.connect(lambda: self.export_csv())
        self.export_xlsx_button.clicked.connect(lambda: self.export_xlsx())

    def refresh_sessions(self) -> None:
        """Query lightweight session summaries from SQLite and update Model/View cleanly."""
        self.setUpdatesEnabled(False)
        try:
            self._sessions = self._repo.list_sessions(include_timeseries=False)
            valid_ids = {rec.id for rec in self._sessions}
            self._timeseries_cache = {
                sid: pts for sid, pts in self._timeseries_cache.items() if sid in valid_ids
            }
            self._table_model.set_records(self._sessions)
            self._apply_filters(force_select=True)
        finally:
            self.setUpdatesEnabled(True)

    def _apply_filters(self, *, force_select: bool = False) -> None:
        self._proxy_model.set_filters(
            self.search_input.text(),
            self.date_filter_input.text(),
        )
        has_filter = bool(
            self.search_input.text().strip() or self.date_filter_input.text().strip()
        )
        visible_count = self._proxy_model.rowCount()
        if has_filter:
            self.export_csv_button.setText(f"Export CSV ({visible_count} Sesi)")
            self.export_xlsx_button.setText(f"Export Excel ({visible_count} Sesi)")
        else:
            self.export_csv_button.setText("Export CSV")
            self.export_xlsx_button.setText("Export Excel (.xlsx)")

        if visible_count > 0:
            if force_select or self.selected_session() is None:
                self.table.selectRow(0)
            else:
                self._on_selection_changed()
        else:
            self.table.clearSelection()
            self._clear_detail()

    def _visible_sessions(self) -> list[TestSessionRecord]:
        visible: list[TestSessionRecord] = []
        for proxy_row in range(self._proxy_model.rowCount()):
            src_idx = self._proxy_model.mapToSource(self._proxy_model.index(proxy_row, 0))
            rec = self._table_model.record_at(src_idx.row())
            if rec is not None:
                visible.append(rec)
        return visible

    def selected_session(self) -> TestSessionRecord | None:
        """Return currently selected TestSessionRecord from table, or None."""
        sel_model = self.table.selectionModel()
        if sel_model is None:
            return None
        selected_rows = sel_model.selectedRows()
        if not selected_rows:
            return None
        src_idx = self._proxy_model.mapToSource(selected_rows[0])
        return self._table_model.record_at(src_idx.row())

    def _on_selection_changed(self) -> None:
        record = self.selected_session()
        if record is None:
            self._clear_detail()
            return
        self._render_detail(record)

    def _clear_detail(self) -> None:
        self.setUpdatesEnabled(False)
        try:
            self.detail_flag_pill.setText("-")
            set_status_variant(self.detail_flag_pill, "neutral")
            self.detail_summary_label.setText(
                "Tidak ada sesi yang dipilih atau cocok dengan filter."
            )
            set_status_variant(self.detail_interpretation_banner, "neutral")
            self.detail_headline_label.setText("Belum ada sesi dipilih")
            self.detail_body_label.setText("")
            self.detail_tabs.clear()
            self.delete_button.setEnabled(False)
        finally:
            self.setUpdatesEnabled(True)

    def _load_timeseries_for(self, rec: TestSessionRecord) -> tuple[TimeseriesPoint, ...]:
        if rec.summary.timeseries:
            return rec.summary.timeseries
        cached = self._timeseries_cache.get(rec.id)
        if cached is not None:
            return cached
        full = self._repo.get_session(rec.id)
        points = full.summary.timeseries if full is not None else ()
        self._timeseries_cache[rec.id] = points
        return points

    def _render_detail(self, rec: TestSessionRecord) -> None:
        self.setUpdatesEnabled(False)
        try:
            s = rec.summary
            interp = interpret_test_summary(s, use_stored_flag=True)
            variant = clinical_flag_variant(s.clinical_flag)

            self.detail_flag_pill.setText(f"Referensi: {s.clinical_flag}")
            set_status_variant(self.detail_flag_pill, variant)

            participant_parts = [
                f"Peserta: {rec.participant_name} ({rec.participant_nim})",
                f"Tinggi: {rec.participant_height_cm:g} cm",
            ]
            if rec.participant_age is not None:
                participant_parts.append(f"Usia: {rec.participant_age} thn")
            if rec.participant_gender:
                participant_parts.append(f"JK: {rec.participant_gender}")

            self.detail_summary_label.setText(
                " | ".join(participant_parts)
                + f"\nWaktu: {rec.tested_at.replace('T', ' ')} | "
                f"Langkah: {s.step_count}/{s.target_steps} ({format_completion_status_id(s.completion_status)}) | "
                f"Mode: {format_sensor_mode_id(s.sensor_mode)}"
            )

            set_status_variant(self.detail_interpretation_banner, variant)
            self.detail_headline_label.setText(interp.headline)
            self.detail_body_label.setText(f"{interp.plain_summary} {interp.clinical_note}")

            pts = self._load_timeseries_for(rec)
            self.detail_tabs.set_result(
                s,
                interp,
                examiner_notes=rec.examiner_notes,
                timeseries=pts,
                reset_tab=False,
            )
            self.delete_button.setEnabled(True)
        finally:
            self.setUpdatesEnabled(True)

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
            self._timeseries_cache.pop(record.id, None)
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
        if self._export_in_progress:
            return None

        sessions_to_export = self._visible_sessions()
        if not sessions_to_export and output_path is None:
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

        self._export_in_progress = True
        self.export_csv_button.setEnabled(False)
        self.export_xlsx_button.setEnabled(False)
        self.show_status(f"Mengekspor {len(sessions_to_export)} sesi ke {target.name}...")
        try:
            completed, written, error = run_off_main_thread(
                lambda: exporter_fn(sessions_to_export, target),
                active_loops=self._active_export_loops,
            )
        finally:
            self._export_in_progress = False
            self.export_csv_button.setEnabled(True)
            self.export_xlsx_button.setEnabled(True)

        if not completed:
            return None

        if error is not None:
            if isinstance(error, OSError):
                self.show_status(
                    f"Gagal mengekspor berkas ke {target}: {error}. "
                    "Pastikan file tidak sedang dibuka di aplikasi lain.",
                    is_error=True,
                )
                return None
            raise error

        self.show_status(
            f"Berhasil mengekspor {len(sessions_to_export)} sesi ke {written}"
        )
        return written

    def cancel_background_tasks(self) -> None:
        """Quit any pending local export event loop cleanly when closing."""
        for loop in list(self._active_export_loops):
            if loop.isRunning():
                loop.quit()

    def clear_status(self) -> None:
        """Hide any previous status banner."""
        self.status_banner.hide()

    def show_status(self, message: str, *, is_error: bool = False) -> None:
        """Display a non-blocking status or error banner on HistoryScreen."""
        set_status_variant(self.status_banner, "error" if is_error else "ok")
        self.status_banner.setText(message)
        self.status_banner.show()
