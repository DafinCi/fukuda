"""SPSS-ready CSV and 3-tab Excel exporters for Fukuda Stepping Test sessions."""

from __future__ import annotations

import csv
from pathlib import Path
from typing import TYPE_CHECKING, Any

from app.core.clinical_criteria import (
    CLINICAL_FLAG_DISPLACEMENT,
    CLINICAL_FLAG_INCOMPLETE,
    CLINICAL_FLAG_NORMAL,
    CLINICAL_FLAG_SIGNIFICANT,
    DISPLACEMENT_FLAG_ATTENTION,
    DISPLACEMENT_FLAG_INCOMPLETE,
    DISPLACEMENT_FLAG_NORMAL,
    interpret_test_summary,
)
from app.models.domain import (
    CLINICAL_DISCLAIMER_ID,
    TestSessionRecord,
    format_completion_status_label,
    format_sensor_mode_label,
)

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
    "Jarak Pergeseran Total 2D (cm)",
    "Status Pergeseran (Referensi)",
    "Ambang Yaw Protokol (deg)",
    "Ambang Pergeseran Protokol (cm)",
    "Catatan Kualitas",
    "Catatan Pemeriksa",
)

_SPSS_HEADERS: tuple[str, ...] = (
    "session_id",
    "nim",
    "full_name",
    "age_years",
    "gender",
    "height_cm",
    "tested_at",
    "sensor_mode",
    "sensor_mode_code",
    "completion_status",
    "completion_code",
    "target_steps",
    "step_count",
    "duration_s",
    "cadence_spm",
    "final_yaw_deg",
    "max_abs_yaw_deg",
    "rotation_direction",
    "direction_code",
    "clinical_flag",
    "clinical_flag_code",
    "mean_tilt_deg",
    "mean_abs_tilt_deg",
    "max_abs_tilt_deg",
    "sway_range_cm",
    "sway_rms_cm",
    "est_lateral_shift_cm",
    "est_forward_shift_cm",
    "total_displacement_cm",
    "displacement_flag",
    "displacement_flag_code",
    "yaw_threshold_deg",
    "displacement_threshold_cm",
    "quality_notes",
    "examiner_notes",
)

_SENSOR_MODE_CODES: dict[str, int] = {
    "camera_pose": 1,
    "camera_aruco": 2,
    "imu_6dof": 3,
}
_COMPLETION_CODES: dict[str, int] = {
    "completed": 1,
    "manual_stop": 2,
}
_DIRECTION_CODES: dict[str, int] = {
    "Netral": 0,
    "Kiri": 1,
    "Kanan": 2,
}
_CLINICAL_FLAG_CODES: dict[str, int] = {
    CLINICAL_FLAG_INCOMPLETE: 0,
    CLINICAL_FLAG_NORMAL: 1,
    CLINICAL_FLAG_SIGNIFICANT: 2,
    CLINICAL_FLAG_DISPLACEMENT: 3,
}
_DISPLACEMENT_FLAG_CODES: dict[str, int] = {
    DISPLACEMENT_FLAG_INCOMPLETE: 0,
    DISPLACEMENT_FLAG_NORMAL: 1,
    DISPLACEMENT_FLAG_ATTENTION: 2,
}


def _get_header_styles() -> tuple[Any, Any, Any, Any]:
    from openpyxl.styles import Alignment, Font, PatternFill

    return (
        Font(bold=True, color="FFFFFF"),
        PatternFill(fill_type="solid", start_color="1F4E78", end_color="1F4E78"),
        Alignment(horizontal="center", vertical="center"),
        Font(bold=True),
    )


def sanitize_spreadsheet_cell(value: str) -> str:
    """Prefix leading formula characters with a single quote to prevent CSV injection."""
    if not value:
        return value
    if value.lstrip(" ").startswith(_DANGEROUS_CELL_PREFIXES):
        return f"'{value}"
    return value


def _session_to_csv_row(record: TestSessionRecord) -> list[Any]:
    summary = record.summary
    interp = interpret_test_summary(summary, use_stored_flag=True)
    return [
        record.id,
        sanitize_spreadsheet_cell(record.participant_nim),
        sanitize_spreadsheet_cell(record.participant_name),
        record.participant_age,
        record.participant_gender,
        record.participant_height_cm,
        record.tested_at,
        format_sensor_mode_label(summary.sensor_mode),
        format_completion_status_label(summary.completion_status),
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
        round(interp.total_displacement_cm, 2),
        interp.displacement_flag,
        interp.thresholds.yaw_threshold_deg,
        interp.thresholds.displacement_threshold_cm,
        sanitize_spreadsheet_cell(summary.quality_notes),
        sanitize_spreadsheet_cell(record.examiner_notes),
    ]


def _session_to_xlsx_fst_row(record: TestSessionRecord) -> list[Any]:
    summary = record.summary
    interp = interpret_test_summary(summary, use_stored_flag=True)
    return [
        record.id,
        record.participant_nim,
        record.participant_name,
        record.participant_age,
        record.participant_gender,
        record.participant_height_cm,
        record.tested_at,
        format_sensor_mode_label(summary.sensor_mode),
        format_completion_status_label(summary.completion_status),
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
        round(interp.total_displacement_cm, 2),
        interp.displacement_flag,
        interp.thresholds.yaw_threshold_deg,
        interp.thresholds.displacement_threshold_cm,
        summary.quality_notes,
        record.examiner_notes,
    ]


def _session_to_spss_row(record: TestSessionRecord) -> list[Any]:
    s = record.summary
    interp = interpret_test_summary(s, use_stored_flag=True)
    return [
        record.id,
        record.participant_nim,
        record.participant_name,
        record.participant_age,
        record.participant_gender,
        record.participant_height_cm,
        record.tested_at,
        s.sensor_mode,
        _SENSOR_MODE_CODES.get(s.sensor_mode, 0),
        s.completion_status,
        _COMPLETION_CODES.get(s.completion_status, 0),
        s.target_steps,
        s.step_count,
        s.duration_s,
        s.cadence_spm,
        s.final_yaw_deg,
        s.max_abs_yaw_deg,
        s.rotation_direction,
        _DIRECTION_CODES.get(s.rotation_direction, -1),
        s.clinical_flag,
        _CLINICAL_FLAG_CODES.get(s.clinical_flag, -1),
        s.mean_tilt_deg,
        s.mean_abs_tilt_deg,
        s.max_abs_tilt_deg,
        s.sway_range_cm,
        s.sway_rms_cm,
        s.est_lateral_shift_cm,
        s.est_forward_shift_cm,
        round(interp.total_displacement_cm, 2),
        interp.displacement_flag,
        _DISPLACEMENT_FLAG_CODES.get(interp.displacement_flag, -1),
        interp.thresholds.yaw_threshold_deg,
        interp.thresholds.displacement_threshold_cm,
        s.quality_notes,
        record.examiner_notes,
    ]


def _append_safe_xlsx_row(worksheet: Worksheet, values: list[Any]) -> None:
    """Append row values and force pure text type (no formula evaluation, no quote pollution)."""
    row_idx = worksheet.max_row + 1
    for col_idx, val in enumerate(values, start=1):
        cell = worksheet.cell(row=row_idx, column=col_idx)
        if isinstance(val, str):
            cell.data_type = "s"
            cell.value = val
            cell.data_type = "s"
            if val.lstrip(" ").startswith(_DANGEROUS_CELL_PREFIXES):
                cell.quotePrefix = True
        else:
            cell.value = val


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
            writer.writerow(_session_to_csv_row(session))
    return path


def export_sessions_xlsx(
    sessions: list[TestSessionRecord],
    output_path: Path,
) -> Path:
    """Export FST sessions to a 3-sheet Excel workbook (Data FST, Data SPSS, Keterangan)."""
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
            _append_safe_xlsx_row(data_ws, _session_to_xlsx_fst_row(session))
        _autofit_columns(data_ws)

        spss_ws = workbook.create_sheet(title="Data SPSS")
        spss_ws.append(list(_SPSS_HEADERS))
        _style_header_row(spss_ws, header_font, header_fill, header_alignment)
        spss_ws.freeze_panes = "A2"
        for session in sessions:
            _append_safe_xlsx_row(spss_ws, _session_to_spss_row(session))
        _autofit_columns(spss_ws)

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
                "Standar Protokol Medis & Ambang Batas",
                "Deadzone arah netral: |Yaw| < 5°. "
                "Protokol 100 langkah (standar default: 50 kanan + 50 kiri): Normal bila |Yaw| < 30° dan Jarak 2D < 100 cm; "
                "|Yaw| >= 30° = Deviasi Signifikan; Jarak 2D >= 100 cm (Yaw normal) = Perlu Perhatian (Pergeseran). "
                "Protokol 50 langkah (ringkas): Normal bila |Yaw| < 30° dan Jarak 2D < 50 cm; "
                "|Yaw| >= 30° = Deviasi Signifikan; Jarak 2D >= 50 cm (Yaw normal) = Perlu Perhatian (Pergeseran).",
            ),
            (
                "Jarak Pergeseran Total 2D & Estimasi Kamera Tunggal",
                "total_displacement_cm = sqrt(samping^2 + maju^2). Catatan: 'Estimasi Maju (cm)' "
                "dihitung dari perubahan skala torso kamera tunggal dan dapat dipengaruhi postur membungkuk.",
            ),
            (
                "Detrended Sway vs Estimasi Geser",
                "Rentang Sway & Sway RMS dihitung dari osilasi lateral setelah regresi tren linear (detrended), "
                "sedangkan 'Estimasi Geser Samping (cm)' dan 'Estimasi Maju (cm)' mengukur perpindahan bersih terkoreksi perspektif.",
            ),
            (
                "Kamus Variabel Data SPSS",
                "Sheet 'Data SPSS' siap impor langsung ke IBM SPSS (header snake_case tanpa spasi/simbol): "
                "sensor_mode_code (1 = camera_pose, 2 = camera_aruco, 3 = imu_6dof); "
                "completion_code (1 = completed, 2 = manual_stop); "
                "direction_code (0 = Netral, 1 = Kiri, 2 = Kanan); "
                "clinical_flag_code (0 = Tidak Lengkap, 1 = Normal, 2 = Deviasi Signifikan, 3 = Perlu Perhatian (Pergeseran)); "
                "displacement_flag_code (0 = Tidak Lengkap, 1 = Normal, 2 = Perlu Perhatian).",
            ),
        ]
        for row_idx, (section, description) in enumerate(info_rows, start=2):
            info_ws.append([section, description])
            info_ws.cell(row=row_idx, column=1).font = section_font

        _autofit_columns(info_ws, min_width=20, max_width=105)
        workbook.save(path)
    finally:
        workbook.close()
    return path
