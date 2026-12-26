"""Tests for SPSS-ready CSV and Excel session exporters."""

from dataclasses import replace
import csv
from pathlib import Path
import re

import openpyxl

from app.data.exporter import (
    export_sessions_csv,
    export_sessions_xlsx,
    sanitize_spreadsheet_cell,
)
from app.models.domain import CLINICAL_DISCLAIMER_ID, TestSessionRecord, TestSummary


def _record(
    *,
    notes: str = "Normal, stabil",
    name: str = "Siti, A.",
    quality_notes: str = "",
    final_yaw_deg: float = 34.5,
    mean_tilt_deg: float = 1.2,
    est_lateral_shift_cm: float = 4.0,
    age: int | None = 21,
    gender: str | None = "P",
) -> TestSessionRecord:
    return TestSessionRecord(
        id=1,
        participant_nim="220101",
        participant_name=name,
        participant_age=age,
        participant_gender=gender,
        participant_height_cm=162.0,
        tested_at="2026-12-04T10:15:00",
        examiner_notes=notes,
        summary=TestSummary(
            sensor_mode="camera_aruco",
            completion_status="completed",
            target_steps=50,
            step_count=50,
            duration_s=40.0,
            cadence_spm=75.0,
            final_yaw_deg=final_yaw_deg,
            max_abs_yaw_deg=36.0,
            rotation_direction="Kanan",
            clinical_flag="Deviasi Signifikan",
            mean_tilt_deg=mean_tilt_deg,
            mean_abs_tilt_deg=2.4,
            max_abs_tilt_deg=6.1,
            sway_range_cm=7.5,
            sway_rms_cm=2.2,
            est_lateral_shift_cm=est_lateral_shift_cm,
            est_forward_shift_cm=30.0,
            quality_notes=quality_notes,
            timeseries=(),
        ),
    )


def test_exporter_sanitizes_formula_injection_and_handles_csv_special_chars(
    tmp_path: Path,
) -> None:
    csv_path = export_sessions_csv(
        [_record(notes='=SUM(A1:A2), "ok"')],
        tmp_path / "out.csv",
    )
    raw = csv_path.read_bytes()
    assert raw.startswith(b"\xef\xbb\xbf")  # UTF-8-SIG for Windows Excel
    with csv_path.open("r", encoding="utf-8-sig", newline="") as handle:
        rows = list(csv.DictReader(handle))
    assert len(rows) == 1
    assert rows[0]["NIM"] == "220101"
    assert rows[0]["Status Klinis (Referensi)"] == "Deviasi Signifikan"
    assert "Estimasi" in " ".join(rows[0].keys())
    assert rows[0]["Catatan Pemeriksa"].startswith("'=SUM")


def test_export_xlsx_creates_data_and_info_sheets(tmp_path: Path) -> None:
    xlsx_path = export_sessions_xlsx([_record()], tmp_path / "out.xlsx")
    wb = openpyxl.load_workbook(xlsx_path)
    try:
        assert "Data FST" in wb.sheetnames
        assert "Keterangan" in wb.sheetnames
        ws = wb["Data FST"]
        headers = [cell.value for cell in ws[1]]
        assert "Yaw Akhir (deg)" in headers
        assert "Tilt Rata-rata Absolut (deg)" in headers
        assert "Estimasi Geser Samping (cm)" in headers
        assert "Estimasi Maju (cm)" in headers
        assert ws.max_row == 2
        info_text = " ".join(
            str(cell.value or "")
            for row in wb["Keterangan"].iter_rows()
            for cell in row
        )
        assert CLINICAL_DISCLAIMER_ID in info_text
    finally:
        wb.close()


def test_sanitize_spreadsheet_cell_prefixes_dangerous_characters() -> None:
    for prefix in ("=", "+", "-", "@", "\t", "\r"):
        assert sanitize_spreadsheet_cell(f"{prefix}payload").startswith("'")
        assert sanitize_spreadsheet_cell(f"  {prefix}payload").startswith("'")

    assert sanitize_spreadsheet_cell("Normal, stabil") == "Normal, stabil"
    assert sanitize_spreadsheet_cell("") == ""
    assert sanitize_spreadsheet_cell("'=already") == "'=already"


def test_export_csv_creates_parent_dirs_handles_empty_and_preserves_negative_numbers(
    tmp_path: Path,
) -> None:
    empty_path = export_sessions_csv([], tmp_path / "nested" / "empty.csv")
    assert empty_path.exists()
    with empty_path.open("r", encoding="utf-8-sig", newline="") as f:
        reader = list(csv.reader(f))
    assert len(reader) == 1
    assert "NIM" in reader[0]
    assert "Estimasi Geser Samping (cm)" in reader[0]

    neg_record = _record(
        name="+Budi",
        quality_notes="@warn",
        notes="-catatan",
        final_yaw_deg=-15.5,
        mean_tilt_deg=-2.3,
        est_lateral_shift_cm=-4.2,
        age=None,
        gender=None,
    )
    neg_path = export_sessions_csv([neg_record], tmp_path / "nested" / "neg.csv")
    with neg_path.open("r", encoding="utf-8-sig", newline="") as handle:
        rows = list(csv.DictReader(handle))
    assert len(rows) == 1
    assert rows[0]["Nama Peserta"] == "'+Budi"
    assert rows[0]["Catatan Kualitas"] == "'@warn"
    assert rows[0]["Catatan Pemeriksa"] == "'-catatan"
    assert rows[0]["Yaw Akhir (deg)"] == "-15.5"
    assert rows[0]["Tilt Rata-rata (deg)"] == "-2.3"
    assert rows[0]["Estimasi Geser Samping (cm)"] == "-4.2"
    assert rows[0]["Usia (Tahun)"] == ""
    assert rows[0]["Jenis Kelamin"] == ""


def test_export_xlsx_styles_freezes_fits_widths_and_explains_thresholds(
    tmp_path: Path,
) -> None:
    empty_xlsx = export_sessions_xlsx([], tmp_path / "deep" / "empty.xlsx")
    wb_empty = openpyxl.load_workbook(empty_xlsx)
    try:
        assert wb_empty["Data FST"].max_row == 1
        assert wb_empty["Data FST"].freeze_panes == "A2"
    finally:
        wb_empty.close()

    rec = _record(
        name="=Evil",
        quality_notes="\tcheck",
        notes="+note",
        final_yaw_deg=-12.5,
        est_lateral_shift_cm=-3.1,
    )
    xlsx_path = export_sessions_xlsx([rec], tmp_path / "deep" / "styled.xlsx")
    wb = openpyxl.load_workbook(xlsx_path)
    try:
        ws = wb["Data FST"]
        assert ws.freeze_panes == "A2"
        assert all(cell.font.bold for cell in ws[1])
        for col_dim in ws.column_dimensions.values():
            assert col_dim.width is not None and col_dim.width > 0

        headers = [cell.value for cell in ws[1]]
        row2 = {headers[idx]: ws.cell(row=2, column=idx + 1).value for idx in range(len(headers))}
        assert row2["Nama Peserta"] == "=Evil"
        assert row2["Catatan Kualitas"] == "\tcheck"
        assert row2["Catatan Pemeriksa"] == "+note"
        assert ws.cell(row=2, column=headers.index("Nama Peserta") + 1).data_type == "s"
        assert ws.cell(row=2, column=headers.index("Nama Peserta") + 1).quotePrefix is True
        assert row2["Yaw Akhir (deg)"] == -12.5
        assert isinstance(row2["Yaw Akhir (deg)"], float)
        assert row2["Estimasi Geser Samping (cm)"] == -3.1

        info_text = " ".join(
            str(cell.value or "")
            for row in wb["Keterangan"].iter_rows()
            for cell in row
        )
        assert "< 0" in info_text
        assert "Kiri anatomi" in info_text
        assert "> 0" in info_text
        assert "Kanan anatomi" in info_text
        assert "< 5°" in info_text
        assert "Netral" in info_text
        assert ">= 30°" in info_text
        assert "Deviasi Signifikan" in info_text
    finally:
        wb.close()


def test_exporter_sanitizes_nim_formula_avoids_xlsx_apostrophe_pollution_and_builds_spss_sheet(
    tmp_path: Path,
) -> None:
    base = _record(name="+Budi", notes="- Pasien pusing", quality_notes="=ALERT()")
    rec = replace(
        base,
        participant_nim="=1+1",
        summary=replace(base.summary, sensor_mode="camera_aruco", completion_status="manual_stop"),
    )

    csv_path = export_sessions_csv([rec], tmp_path / "safe.csv")
    with csv_path.open("r", encoding="utf-8-sig", newline="") as handle:
        rows = list(csv.DictReader(handle))
    assert rows[0]["NIM"] == "'=1+1"
    assert rows[0]["Mode Sensor"] == "Kamera + ArUco"
    assert rows[0]["Status Penyelesaian"] == "Dihentikan Manual"

    xlsx_path = export_sessions_xlsx([rec], tmp_path / "spss.xlsx")
    wb = openpyxl.load_workbook(xlsx_path)
    try:
        assert wb.sheetnames == ["Data FST", "Data SPSS", "Keterangan"]

        ws_fst = wb["Data FST"]
        fst_headers = [c.value for c in ws_fst[1]]
        nim_cell = ws_fst.cell(row=2, column=fst_headers.index("NIM") + 1)
        note_cell = ws_fst.cell(row=2, column=fst_headers.index("Catatan Pemeriksa") + 1)
        assert nim_cell.value == "=1+1"
        assert nim_cell.data_type == "s"
        assert nim_cell.quotePrefix is True
        assert note_cell.value == "- Pasien pusing"
        assert note_cell.data_type == "s"
        assert note_cell.quotePrefix is True
        assert ws_fst.cell(row=2, column=fst_headers.index("Mode Sensor") + 1).value == "Kamera + ArUco"
        assert (
            ws_fst.cell(row=2, column=fst_headers.index("Status Penyelesaian") + 1).value
            == "Dihentikan Manual"
        )

        ws_spss = wb["Data SPSS"]
        spss_headers = [c.value for c in ws_spss[1]]
        assert all(isinstance(h, str) and re.match(r"^[a-z][a-z0-9_]*$", h) for h in spss_headers)
        for col_name in ("sensor_mode_code", "completion_code", "direction_code", "clinical_flag_code"):
            assert col_name in spss_headers
        spss_row = {spss_headers[i]: ws_spss.cell(row=2, column=i + 1) for i in range(len(spss_headers))}
        assert spss_row["nim"].data_type == "s"
        assert spss_row["nim"].quotePrefix is True
        assert spss_row["examiner_notes"].value == "- Pasien pusing"
        assert spss_row["sensor_mode_code"].value == 2
        assert spss_row["completion_code"].value == 2
        assert spss_row["direction_code"].value == 2
        assert spss_row["clinical_flag_code"].value == 2

        info_text = " ".join(
            str(cell.value or "")
            for row in wb["Keterangan"].iter_rows()
            for cell in row
        )
        assert "Data SPSS" in info_text
        assert "sensor_mode_code" in info_text
        assert "displacement_flag_code" in info_text
        assert "Detrended" in info_text or "detrended" in info_text.lower()
    finally:
        wb.close()


def test_exporter_supports_displacement_code_3_and_100_step_thresholds(
    tmp_path: Path,
) -> None:
    disp_rec = replace(
        _record(final_yaw_deg=8.0, est_lateral_shift_cm=30.0),
        summary=replace(
            _record().summary,
            target_steps=50,
            step_count=50,
            final_yaw_deg=8.0,
            clinical_flag="Perlu Perhatian (Pergeseran)",
            est_lateral_shift_cm=30.0,
            est_forward_shift_cm=40.0,
        ),
    )
    proto100_rec = replace(
        _record(final_yaw_deg=25.0, est_lateral_shift_cm=20.0),
        id=2,
        summary=replace(
            _record().summary,
            target_steps=100,
            step_count=100,
            final_yaw_deg=25.0,
            clinical_flag="Normal",
            est_lateral_shift_cm=20.0,
            est_forward_shift_cm=30.0,
        ),
    )
    xlsx_path = export_sessions_xlsx([disp_rec, proto100_rec], tmp_path / "protocols.xlsx")
    wb = openpyxl.load_workbook(xlsx_path)
    try:
        ws_spss = wb["Data SPSS"]
        headers = [c.value for c in ws_spss[1]]
        r1 = {headers[i]: ws_spss.cell(row=2, column=i + 1).value for i in range(len(headers))}
        r2 = {headers[i]: ws_spss.cell(row=3, column=i + 1).value for i in range(len(headers))}

        assert r1["clinical_flag_code"] == 3
        assert r1["displacement_flag_code"] == 2
        assert r1["total_displacement_cm"] == 50.0
        assert r1["yaw_threshold_deg"] == 30.0
        assert r1["displacement_threshold_cm"] == 50.0

        assert r2["clinical_flag_code"] == 1
        assert r2["displacement_flag_code"] == 1
        assert r2["yaw_threshold_deg"] == 30.0
        assert r2["displacement_threshold_cm"] == 100.0
    finally:
        wb.close()
