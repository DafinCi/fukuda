"""SPSS-ready CSV and Excel exporters for Fukuda Stepping Test sessions."""

from __future__ import annotations

import csv
from pathlib import Path
from typing import TYPE_CHECKING, Any

from app.models.domain import CLINICAL_DISCLAIMER_ID, TestSessionRecord

if TYPE_CHECKING:
    from openpyxl.worksheet.worksheet import Worksheet

_DANGEROUS_CELL_PREFIXES = ("=", "+", "-", "@", "\t", "\r")

_EXPORT_HEADERS: tuple[str, ...] = (
    "ID Sesi",
    "NIM",
    "Nama Peserta",
    "Usia (Tahun)",
    "Jenis Kelamin",
    "Tinggi Badan (cm)",
    "Waktu Tes",
    "Mode Sensor",
    "Status Penyelesaian",
    "Target Langkah",
    "Jumlah Langkah",
    "Durasi (s)",
    "Kadensi (langkah/menit)",
    "Yaw Akhir (deg)",
    "Yaw Maksimum Absolut (deg)",
    "Arah Rotasi",
    "Status Klinis (Referensi)",
    "Tilt Rata-rata (deg)",
    "Tilt Rata-rata Absolut (deg)",
    "Tilt Maksimum Absolut (deg)",
    "Rentang Sway (cm)",
    "Sway RMS (cm)",
    "Estimasi Geser Samping (cm)",
    "Estimasi Maju (cm)",
    "Catatan Kualitas",
    "Catatan Pemeriksa",
)

def _get_header_styles() -> tuple[Any, Any, Any, Any]:
    from openpyxl.styles import Alignment, Font, PatternFill

    return (
        Font(bold=True, color="FFFFFF"),
        PatternFill(fill_type="solid", start_color="1F4E78", end_color="1F4E78"),
        Alignment(horizontal="center", vertical="center"),
        Font(bold=True),
    )


def sanitize_spreadsheet_cell(value: str) -> str:
    """Prefix leading formula characters with a single quote to prevent injection."""
    if not value:
        return value
    if value.lstrip(" ").startswith(_DANGEROUS_CELL_PREFIXES):
        return f"'{value}"
    return value


def _session_to_row(record: TestSessionRecord) -> list[Any]:
    summary = record.summary
    return [
        record.id,
        record.participant_nim,
        sanitize_spreadsheet_cell(record.participant_name),
        record.participant_age,
        record.participant_gender,
        record.participant_height_cm,
        record.tested_at,
        summary.sensor_mode,
        summary.completion_status,
        summary.target_steps,
        summary.step_count,
        summary.duration_s,
        summary.cadence_spm,
        summary.final_yaw_deg,
        summary.max_abs_yaw_deg,
        summary.rotation_direction,
        summary.clinical_flag,
        summary.mean_tilt_deg,
        summary.mean_abs_tilt_deg,
        summary.max_abs_tilt_deg,
        summary.sway_range_cm,
        summary.sway_rms_cm,
        summary.est_lateral_shift_cm,
        summary.est_forward_shift_cm,
        sanitize_spreadsheet_cell(summary.quality_notes),
        sanitize_spreadsheet_cell(record.examiner_notes),
    ]


def _style_header_row(
    worksheet: Worksheet,
    header_font: Any,
    header_fill: Any,
    header_alignment: Any,
) -> None:
    for cell in worksheet[1]:
        cell.font = header_font
        cell.fill = header_fill
        cell.alignment = header_alignment


def _autofit_columns(
    worksheet: Worksheet,
    *,
    min_width: int = 12,
    max_width: int = 48,
) -> None:
    from openpyxl.utils import get_column_letter

    for col_idx, column_cells in enumerate(worksheet.iter_cols(), start=1):
        longest = 0
        for cell in column_cells:
            if cell.value is not None:
                text = str(cell.value)
                longest = max(
                    longest,
                    max((len(line) for line in text.splitlines()), default=0),
                )
        width = max(min_width, min(longest + 4, max_width))
        worksheet.column_dimensions[get_column_letter(col_idx)].width = width


def export_sessions_csv(
    sessions: list[TestSessionRecord],
    output_path: Path,
) -> Path:
    """Export FST test sessions to an SPSS-ready UTF-8-SIG CSV file."""
    path = Path(output_path)
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8-sig", newline="") as handle:
        writer = csv.writer(handle)
        writer.writerow(_EXPORT_HEADERS)
        for session in sessions:
            writer.writerow(_session_to_row(session))
    return path


def export_sessions_xlsx(
    sessions: list[TestSessionRecord],
    output_path: Path,
) -> Path:
    """Export FST test sessions to an Excel workbook with Data FST and Keterangan sheets."""
    import openpyxl

    path = Path(output_path)
    path.parent.mkdir(parents=True, exist_ok=True)
    header_font, header_fill, header_alignment, section_font = _get_header_styles()

    workbook = openpyxl.Workbook()
    try:
        data_ws = workbook.active
        data_ws.title = "Data FST"
        data_ws.append(list(_EXPORT_HEADERS))
        _style_header_row(data_ws, header_font, header_fill, header_alignment)
        data_ws.freeze_panes = "A2"

        for session in sessions:
            data_ws.append(_session_to_row(session))
        _autofit_columns(data_ws)

        info_ws = workbook.create_sheet(title="Keterangan")
        info_ws.append(["Bagian", "Keterangan"])
        _style_header_row(info_ws, header_font, header_fill, header_alignment)

        info_rows = [
            ("Disclaimer Klinis", CLINICAL_DISCLAIMER_ID),
            (
                "Konvensi Tanda Koordinat",
                "Nilai < 0 menunjukkan arah Kiri anatomi; nilai > 0 menunjukkan arah Kanan anatomi "
                "(berlaku untuk Yaw, Tilt, dan Estimasi Geser Samping).",
            ),
            (
                "Ambang Batas Yaw Akhir (Referensi)",
                "|Yaw| < 5° = Netral; 5° <= |Yaw| < 30° = Deviasi Ringan-Sedang; "
                "|Yaw| >= 30° = Deviasi Signifikan.",
            ),
            (
                "Estimasi Pergeseran",
                "Kolom 'Estimasi Geser Samping (cm)' dan 'Estimasi Maju (cm)' adalah perkiraan "
                "antropometrik berbasis tinggi badan/kamera, bukan pengukuran lantai presisi.",
            ),
            (
                "Format Analisis",
                "Setiap baris pada sheet 'Data FST' mewakili satu sesi uji untuk kompatibilitas "
                "langsung dengan SPSS dan Microsoft Excel.",
            ),
        ]
        for row_idx, (section, description) in enumerate(info_rows, start=2):
            info_ws.append([section, description])
            info_ws.cell(row=row_idx, column=1).font = section_font

        _autofit_columns(info_ws, min_width=18, max_width=95)
        workbook.save(path)
    finally:
        workbook.close()
    return path
