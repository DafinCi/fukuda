"""Top-down Fukuda floor map and reusable 3-tab result visualization widget."""

from collections.abc import Sequence
import html
import math

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QBrush, QColor, QFont, QPainter, QPaintEvent, QPen, QPolygonF
from PySide6.QtWidgets import (
    QFrame,
    QLabel,
    QScrollArea,
    QSizePolicy,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)

from app.core.clinical_criteria import ClinicalInterpretation, interpret_test_summary
from app.models.domain import TestSummary, TimeseriesPoint
from app.ui.styles import (
    clinical_flag_variant,
    format_clinical_angle_deg,
    format_completion_status_id,
    format_sensor_mode_id,
)
from app.ui.widgets.metrics_chart import MetricsChart

_STATUS_COLORS: dict[str, QColor] = {
    "ok": QColor("#16A34A"),
    "warn": QColor("#D97706"),
    "error": QColor("#DC2626"),
    "neutral": QColor("#475569"),
}


class FukudaFloorMapWidget(QWidget):
    """Minimalist top-down Fukuda mat diagram showing origin, reference zones, and final pose."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._summary: TestSummary | None = None
        self._interp: ClinicalInterpretation | None = None
        self.setMinimumSize(240, 130)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)

    def clear(self) -> None:
        """Reset displayed result and repaint placeholder state."""
        self._summary = None
        self._interp = None
        self.update()

    def set_result(
        self,
        summary: TestSummary | None,
        interpretation: ClinicalInterpretation | None = None,
    ) -> None:
        """Load session summary and interpretation, then schedule repaint."""
        self._summary = summary
        self._interp = (
            interpretation
            if interpretation is not None
            else (interpret_test_summary(summary) if summary is not None else None)
        )
        self.update()

    def paintEvent(self, event: QPaintEvent) -> None:
        """Draw top-down concentric mat, normal angle sector, displacement line, and heading."""
        del event
        if self.width() <= 0 or self.height() <= 0:
            return

        painter = QPainter(self)
        try:
            painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
            outer = QRectF(0.5, 0.5, self.width() - 1.0, self.height() - 1.0)
            painter.fillRect(outer, QColor("#FFFFFF"))
            painter.setPen(QPen(QColor("#E2E8F0"), 1.0))
            painter.drawRoundedRect(outer, 6.0, 6.0)

            if self._summary is None or self._interp is None:
                painter.setPen(QColor("#64748B"))
                painter.drawText(
                    self.rect(),
                    Qt.AlignmentFlag.AlignCenter,
                    "Belum ada data Peta Lantai Fukuda.",
                )
                return

            s = self._summary
            interp = self._interp
            th = interp.thresholds

            # Reserve space on right/bottom for compact legend & footnote
            footer_h = 22.0
            pad = 16.0
            legend_w = 158.0 if self.width() >= 470 else 0.0
            map_w = max(120.0, self.width() - 2.0 * pad - legend_w)
            map_h = max(120.0, self.height() - 2.0 * pad - footer_h)
            radius_px = max(48.0, min(map_w, map_h) * 0.44)
            cx = pad + map_w * 0.5
            cy = pad + map_h * 0.52

            max_cm = max(
                th.displacement_threshold_cm * 1.30,
                interp.total_displacement_cm * 1.25,
                65.0,
            )
            px_per_cm = radius_px / max_cm

            def to_px(lat_cm: float, fwd_cm: float) -> QPointF:
                return QPointF(cx + lat_cm * px_per_cm, cy - fwd_cm * px_per_cm)

            # Safe zone fill & concentric rings (50 cm and/or 100 cm)
            th_r_px = th.displacement_threshold_cm * px_per_cm
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(QColor(22, 163, 74, 22))
            painter.drawEllipse(QPointF(cx, cy), th_r_px, th_r_px)

            # Outer boundary scale ring
            outer_r_px = max_cm * px_per_cm
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.setPen(QPen(QColor("#CBD5E1"), 1.0, Qt.PenStyle.DotLine))
            painter.drawEllipse(QPointF(cx, cy), outer_r_px, outer_r_px)

            # Inner 50 cm reference ring when threshold exceeds 50 cm
            if th.displacement_threshold_cm > 50.0:
                r50_px = 50.0 * px_per_cm
                painter.setPen(QPen(QColor("#94A3B8"), 1.0, Qt.PenStyle.DashLine))
                painter.drawEllipse(QPointF(cx, cy), r50_px, r50_px)

            # Protocol displacement threshold ring
            painter.setPen(QPen(QColor("#16A34A"), 1.6, Qt.PenStyle.SolidLine))
            painter.drawEllipse(QPointF(cx, cy), th_r_px, th_r_px)

            # Crosshair axes
            painter.setPen(QPen(QColor("#CBD5E1"), 1.0))
            painter.drawLine(QPointF(cx - outer_r_px, cy), QPointF(cx + outer_r_px, cy))
            painter.drawLine(QPointF(cx, cy - outer_r_px), QPointF(cx, cy + outer_r_px))

            # Normal yaw sector rays (+-30 or +-45 deg from forward-up)
            sector_r = max(th_r_px, outer_r_px * 0.92)
            painter.setPen(QPen(QColor("#F59E0B"), 1.3, Qt.PenStyle.DashLine))
            for sign in (-1.0, 1.0):
                rad = math.radians(sign * th.yaw_threshold_deg)
                end_pt = QPointF(cx + sector_r * math.sin(rad), cy - sector_r * math.cos(rad))
                painter.drawLine(QPointF(cx, cy), end_pt)

            # Axis & threshold labels
            small_font = QFont(self.font())
            small_font.setPointSize(8)
            painter.setFont(small_font)
            painter.setPen(QColor("#475569"))
            painter.drawText(
                QRectF(cx - 50, cy - outer_r_px - 16, 100, 14),
                Qt.AlignmentFlag.AlignCenter,
                "Depan (0°)",
            )
            painter.drawText(
                QRectF(cx - outer_r_px - 36, cy - 8, 34, 16),
                Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter,
                "Kiri",
            )
            painter.drawText(
                QRectF(cx + outer_r_px + 4, cy - 8, 42, 16),
                Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter,
                "Kanan",
            )
            painter.setPen(QColor("#15803D"))
            painter.drawText(
                QRectF(cx + 4, cy - th_r_px - 15, 70, 14),
                Qt.AlignmentFlag.AlignLeft,
                f"Batas {th.displacement_threshold_cm:g} cm",
            )
            painter.setPen(QColor("#B45309"))
            for sign, align in ((-1.0, Qt.AlignmentFlag.AlignRight), (1.0, Qt.AlignmentFlag.AlignLeft)):
                rad = math.radians(sign * th.yaw_threshold_deg)
                lx = cx + (sector_r + 4) * math.sin(rad)
                ly = cy - (sector_r + 4) * math.cos(rad)
                box = QRectF(lx - 42 if sign < 0 else lx, ly - 10, 42, 16)
                painter.drawText(box, align | Qt.AlignmentFlag.AlignVCenter, f"{sign * th.yaw_threshold_deg:+.0f}°")

            # Initial position (0,0) & thin initial forward arrow
            painter.setPen(QPen(QColor("#64748B"), 1.5))
            painter.drawLine(QPointF(cx, cy), QPointF(cx, cy - min(22.0, radius_px * 0.35)))
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(QColor("#334155"))
            painter.drawEllipse(QPointF(cx, cy), 4.5, 4.5)

            # Displacement vector & final pose marker
            lat = s.est_lateral_shift_cm if math.isfinite(s.est_lateral_shift_cm) else 0.0
            fwd = s.est_forward_shift_cm if math.isfinite(s.est_forward_shift_cm) else 0.0
            end_pt = to_px(lat, fwd)
            color = _STATUS_COLORS.get(
                clinical_flag_variant(interp.clinical_flag),
                _STATUS_COLORS["neutral"],
            )

            painter.setPen(QPen(color, 2.0, Qt.PenStyle.DashLine))
            painter.drawLine(QPointF(cx, cy), end_pt)

            # Heading arrow & shoulder bar rotated by final_yaw_deg
            yaw_deg = s.final_yaw_deg if math.isfinite(s.final_yaw_deg) else 0.0
            yaw_rad = math.radians(yaw_deg)
            hx, hy = math.sin(yaw_rad), -math.cos(yaw_rad)
            sx, sy = math.cos(yaw_rad), math.sin(yaw_rad)

            painter.setPen(QPen(color, 3.0, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
            painter.drawLine(
                QPointF(end_pt.x() - sx * 10.0, end_pt.y() - sy * 10.0),
                QPointF(end_pt.x() + sx * 10.0, end_pt.y() + sy * 10.0),
            )
            tip = QPointF(end_pt.x() + hx * 24.0, end_pt.y() + hy * 24.0)
            painter.drawLine(end_pt, tip)

            # Arrowhead
            head_len = 7.5
            left_wing = QPointF(
                tip.x() - hx * head_len + sx * 4.5,
                tip.y() - hy * head_len + sy * 4.5,
            )
            right_wing = QPointF(
                tip.x() - hx * head_len - sx * 4.5,
                tip.y() - hy * head_len - sy * 4.5,
            )
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(QBrush(color))
            painter.drawPolygon(QPolygonF([tip, left_wing, right_wing]))
            painter.drawEllipse(end_pt, 5.0, 5.0)

            # Compact right legend when space permits
            if legend_w > 0:
                lx = pad + map_w + 6.0
                ly = pad + 6.0
                title_font = QFont(self.font())
                title_font.setPointSize(9)
                title_font.setBold(True)
                painter.setFont(title_font)
                painter.setPen(QColor("#0F172A"))
                painter.drawText(QRectF(lx, ly, legend_w - 8, 18), "Posisi & Arah Akhir")

                painter.setFont(small_font)
                painter.setPen(QColor("#334155"))
                rows = [
                    f"• Protokol: {th.protocol_steps} langkah",
                    f"• Putaran: {format_clinical_angle_deg(yaw_deg, threshold_deg=th.yaw_threshold_deg)} ({s.rotation_direction})",
                    f"• Batas Rotasi: ≤ {th.yaw_threshold_deg:g}°",
                    f"• Jarak 2D: {interp.total_displacement_cm:.1f} cm",
                    f"• Batas Jarak: < {th.displacement_threshold_cm:g} cm",
                    f"• Samping: {lat:+.1f} cm",
                    f"• Maju*: {fwd:+.1f} cm",
                ]
                for idx, line in enumerate(rows):
                    painter.drawText(
                        QRectF(lx, ly + 24 + idx * 17, legend_w - 8, 16),
                        Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter,
                        line,
                    )

            # Footnote
            painter.setFont(small_font)
            painter.setPen(QColor("#64748B"))
            painter.drawText(
                QRectF(pad, self.height() - footer_h, self.width() - 2 * pad, footer_h - 2),
                Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter,
                f"Lingkaran hijau: batas < {th.displacement_threshold_cm:g} cm · "
                f"Garis kuning: batas ±{th.yaw_threshold_deg:g}° · "
                "*Jarak maju adalah estimasi kamera tunggal.",
            )
        finally:
            painter.end()


class ResultVisualizationTabs(QTabWidget):
    """Reusable 3-tab visualization shared by ReviewScreen and HistoryScreen."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("ResultTabs")
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)

        self.floor_map = FukudaFloorMapWidget()
        self.metrics_chart = MetricsChart()

        details_scroll = QScrollArea()
        details_scroll.setWidgetResizable(True)
        details_scroll.setFrameShape(QFrame.Shape.NoFrame)
        details_host = QWidget()
        details_layout = QVBoxLayout(details_host)
        details_layout.setContentsMargins(10, 8, 10, 8)
        self.clinical_details_label = QLabel("Belum ada rincian klinis sesi.")
        self.clinical_details_label.setWordWrap(True)
        self.clinical_details_label.setAlignment(Qt.AlignmentFlag.AlignTop | Qt.AlignmentFlag.AlignLeft)
        self.clinical_details_label.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        details_layout.addWidget(self.clinical_details_label)
        details_layout.addStretch(1)
        details_scroll.setWidget(details_host)

        self.addTab(self.floor_map, "Peta Lantai Fukuda")
        self.addTab(self.metrics_chart, "Grafik Waktu (Yaw & Sway)")
        self.addTab(details_scroll, "Rincian Klinis")

    def clear(self) -> None:
        """Clear all three visualization tabs."""
        self.floor_map.clear()
        self.metrics_chart.clear()
        self.clinical_details_label.setText("Belum ada rincian klinis sesi.")

    def set_result(
        self,
        summary: TestSummary,
        interpretation: ClinicalInterpretation | None = None,
        *,
        examiner_notes: str = "",
        timeseries: Sequence[TimeseriesPoint] | None = None,
        reset_tab: bool = True,
    ) -> None:
        """Populate floor map, dynamic-threshold chart, and clinical detail table."""
        interp = interpretation if interpretation is not None else interpret_test_summary(summary)
        th = interp.thresholds
        pts = summary.timeseries if timeseries is None else timeseries

        self.floor_map.set_result(summary, interp)
        self.metrics_chart.set_timeseries(
            pts,
            yaw_threshold_deg=th.yaw_threshold_deg,
            lateral_threshold_cm=th.displacement_threshold_cm,
        )
        self.clinical_details_label.setText(_build_clinical_details_html(summary, interp, examiner_notes))
        if reset_tab:
            self.setCurrentIndex(0)


def _build_clinical_details_html(
    s: TestSummary,
    interp: ClinicalInterpretation,
    examiner_notes: str,
) -> str:
    th = interp.thresholds
    yaw_str = format_clinical_angle_deg(s.final_yaw_deg, threshold_deg=th.yaw_threshold_deg)
    rows = [
        ("Protokol & Status", f"{s.step_count} / {s.target_steps} langkah ({format_completion_status_id(s.completion_status)})"),
        ("Status Referensi", f"{interp.clinical_flag} (Evaluasi standar: {interp.evaluated_flag})"),
        ("Ambang Referensi Protokol", f"Rotasi ≤ {th.yaw_threshold_deg:g}° · Pergeseran 2D < {th.displacement_threshold_cm:g} cm"),
        ("Durasi & Kadensi", f"{s.duration_s:.1f} dtk · {s.cadence_spm:.1f} langkah/mnt"),
        ("Yaw Akhir & Puncak", f"{yaw_str} ({s.rotation_direction}) · Maks |Yaw|: {s.max_abs_yaw_deg:.1f}°"),
        ("Tilt Frontal (Kiri/Kanan)", f"Rata-rata: {s.mean_tilt_deg:+.1f}° · Abs: {s.mean_abs_tilt_deg:.1f}° · Puncak: {s.max_abs_tilt_deg:.1f}°"),
        ("Goyangan Lateral (Sway)", f"Rentang: {s.sway_range_cm:.1f} cm · RMS: {s.sway_rms_cm:.1f} cm"),
        ("Geser Samping (Kiri/Kanan)", f"{s.est_lateral_shift_cm:+.1f} cm ({interp.lateral_direction})"),
        ("Estimasi Geser Maju*", f"{s.est_forward_shift_cm:+.1f} cm ({interp.forward_direction}) — *estimasi kamera tunggal"),
        ("Jarak Pergeseran Total 2D", f"{interp.total_displacement_cm:.1f} cm ({interp.displacement_flag})"),
        ("Catatan Interpretasi", html.escape(interp.clinical_note)),
        ("Mode Sensor", format_sensor_mode_id(s.sensor_mode)),
        ("Catatan Kualitas", html.escape(s.quality_notes) if s.quality_notes else "Pelacakan normal"),
    ]
    if examiner_notes.strip():
        rows.append(("Catatan Pemeriksa", html.escape(examiner_notes.strip())))

    tr_html = "".join(
        f"<tr><td style='padding:3px 10px 3px 0;color:#475569;font-weight:600;white-space:nowrap;'>{html.escape(k)}</td>"
        f"<td style='padding:3px 0;color:#0F172A;'>{v}</td></tr>"
        for k, v in rows
    )
    return f"<table cellspacing='0' cellpadding='0' style='font-size:9.5pt;'>{tr_html}</table>"
