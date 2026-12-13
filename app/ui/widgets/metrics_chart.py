"""Pure-QPainter dual timeseries chart for Yaw (deg) and Sway (cm)."""

from collections.abc import Sequence
import math

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QFont, QPainter, QPaintEvent, QPen, QPolygonF
from PySide6.QtWidgets import QSizePolicy, QWidget

from app.models.domain import TimeseriesPoint


class MetricsChart(QWidget):
    """Render stacked Yaw (deg) and lateral Sway (cm) plots over session time."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._points: tuple[TimeseriesPoint, ...] = ()
        self._yaw_threshold_deg: float = 30.0
        self._lateral_threshold_cm: float | None = None
        self.setMinimumSize(260, 130)
        self.setSizePolicy(
            QSizePolicy.Policy.Expanding,
            QSizePolicy.Policy.Expanding,
        )

    @property
    def points(self) -> tuple[TimeseriesPoint, ...]:
        """Return currently loaded timeseries points."""
        return self._points

    def clear(self) -> None:
        """Clear chart data and repaint empty state."""
        self._points = ()
        self._yaw_threshold_deg = 30.0
        self._lateral_threshold_cm = None
        self.update()

    def set_timeseries(
        self,
        points: Sequence[TimeseriesPoint],
        *,
        yaw_threshold_deg: float = 30.0,
        lateral_threshold_cm: float | None = None,
    ) -> None:
        """Load timeseries points with protocol thresholds and schedule repaint."""
        self._points = tuple(
            pt
            for pt in points
            if math.isfinite(pt.t) and math.isfinite(pt.yaw) and math.isfinite(pt.sway_cm)
        )
        self._yaw_threshold_deg = (
            float(yaw_threshold_deg)
            if math.isfinite(yaw_threshold_deg) and yaw_threshold_deg > 0.0
            else 30.0
        )
        self._lateral_threshold_cm = (
            float(lateral_threshold_cm)
            if lateral_threshold_cm is not None
            and math.isfinite(lateral_threshold_cm)
            and lateral_threshold_cm > 0.0
            else None
        )
        self.update()

    def paintEvent(self, event: QPaintEvent) -> None:
        """Paint dual Yaw and Sway plots cleanly with zero external chart dependencies."""
        del event
        if self.width() <= 0 or self.height() <= 0:
            return

        painter = QPainter(self)
        try:
            painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
            outer = QRectF(0.5, 0.5, self.width() - 1.0, self.height() - 1.0)
            painter.fillRect(outer, QColor("#FFFFFF"))
            painter.setPen(QPen(QColor("#CBD5E1"), 1.0))
            painter.drawRoundedRect(outer, 8.0, 8.0)

            if not self._points:
                painter.setPen(QColor("#64748B"))
                painter.drawText(
                    self.rect(),
                    Qt.AlignmentFlag.AlignCenter,
                    "Belum ada data grafik sesi.",
                )
                return

            left_pad = 54.0
            right_pad = 16.0
            top_pad = 14.0
            bottom_pad = 24.0
            gap = 24.0
            usable_w = max(40.0, self.width() - left_pad - right_pad)
            usable_h = max(80.0, self.height() - top_pad - bottom_pad - gap)
            panel_h = usable_h / 2.0

            yaw_rect = QRectF(left_pad, top_pad + 14.0, usable_w, max(30.0, panel_h - 14.0))
            sway_rect = QRectF(
                left_pad,
                top_pad + panel_h + gap + 14.0,
                usable_w,
                max(30.0, panel_h - 14.0),
            )

            t_min = self._points[0].t
            t_max = max(pt.t for pt in self._points)

            sway_refs: tuple[float, ...] = ()
            sway_title = "Goyangan Lateral / Sway (cm)  [− Kiri | + Kanan]"
            if self._lateral_threshold_cm is not None:
                sway_refs = (-self._lateral_threshold_cm, self._lateral_threshold_cm)
                sway_title = (
                    f"Goyangan Lateral / Sway (cm)  "
                    f"[− Kiri | + Kanan | Batas 2D < {self._lateral_threshold_cm:g} cm]"
                )

            self._draw_panel(
                painter,
                rect=yaw_rect,
                title=f"Rotasi Badan / Yaw (°)  [− Kiri | + Kanan | Batas ±{self._yaw_threshold_deg:g}°]",
                values=[pt.yaw for pt in self._points],
                times=[pt.t for pt in self._points],
                t_min=t_min,
                t_max=t_max,
                line_color=QColor("#0F766E"),
                min_half_span=15.0,
                ref_thresholds=(-self._yaw_threshold_deg, self._yaw_threshold_deg),
                unit="°",
            )
            self._draw_panel(
                painter,
                rect=sway_rect,
                title=sway_title,
                values=[pt.sway_cm for pt in self._points],
                times=[pt.t for pt in self._points],
                t_min=t_min,
                t_max=t_max,
                line_color=QColor("#2563EB"),
                min_half_span=5.0,
                ref_thresholds=sway_refs,
                unit=" cm",
            )

            # Time axis footer
            footer_font = QFont(self.font())
            footer_font.setPointSize(8)
            painter.setFont(footer_font)
            painter.setPen(QColor("#475569"))
            painter.drawText(
                QRectF(left_pad, self.height() - bottom_pad + 2.0, usable_w / 2.0, 18.0),
                Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter,
                f"t = {t_min:.1f} dtk",
            )
            painter.drawText(
                QRectF(
                    left_pad + usable_w / 2.0,
                    self.height() - bottom_pad + 2.0,
                    usable_w / 2.0,
                    18.0,
                ),
                Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter,
                f"Durasi: {max(0.0, t_max - t_min):.1f} dtk",
            )
        finally:
            painter.end()

    def _draw_panel(
        self,
        painter: QPainter,
        *,
        rect: QRectF,
        title: str,
        values: list[float],
        times: list[float],
        t_min: float,
        t_max: float,
        line_color: QColor,
        min_half_span: float,
        ref_thresholds: tuple[float, ...],
        unit: str,
    ) -> None:
        title_font = QFont(self.font())
        title_font.setPointSize(9)
        title_font.setBold(True)
        painter.setFont(title_font)
        painter.setPen(QColor("#0F172A"))
        painter.drawText(
            QRectF(rect.left(), rect.top() - 16.0, rect.width(), 15.0),
            Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter,
            title,
        )

        painter.fillRect(rect, QColor("#F8FAFC"))
        painter.setPen(QPen(QColor("#E2E8F0"), 1.0))
        painter.drawRect(rect)

        max_abs = max((abs(v) for v in values), default=0.0)
        half_span = max(min_half_span, max_abs * 1.15)
        y_min = -half_span
        y_max = half_span

        def to_y(val: float) -> float:
            ratio = (val - y_min) / (y_max - y_min)
            return rect.bottom() - ratio * rect.height()

        def to_x(t_val: float) -> float:
            if t_max <= t_min:
                return rect.center().x()
            ratio = (t_val - t_min) / (t_max - t_min)
            return rect.left() + ratio * rect.width()

        # Zero baseline
        zero_y = to_y(0.0)
        painter.setPen(QPen(QColor("#94A3B8"), 1.0, Qt.PenStyle.DashLine))
        painter.drawLine(QPointF(rect.left(), zero_y), QPointF(rect.right(), zero_y))

        # Optional reference threshold lines (e.g. +-30 deg)
        for threshold in ref_thresholds:
            if y_min <= threshold <= y_max:
                ref_y = to_y(threshold)
                painter.setPen(QPen(QColor("#F59E0B"), 1.0, Qt.PenStyle.DotLine))
                painter.drawLine(QPointF(rect.left(), ref_y), QPointF(rect.right(), ref_y))

        # Y-axis labels
        axis_font = QFont(self.font())
        axis_font.setPointSize(8)
        painter.setFont(axis_font)
        painter.setPen(QColor("#475569"))
        for label_val, valign in (
            (y_max, Qt.AlignmentFlag.AlignTop),
            (0.0, Qt.AlignmentFlag.AlignVCenter),
            (y_min, Qt.AlignmentFlag.AlignBottom),
        ):
            y_pos = to_y(label_val)
            painter.drawText(
                QRectF(4.0, y_pos - 8.0, rect.left() - 8.0, 16.0),
                Qt.AlignmentFlag.AlignRight | valign,
                f"{label_val:+.0f}{unit}" if label_val != 0.0 else f"0{unit}",
            )

        # Series polyline or single point marker
        pts = [QPointF(to_x(t), to_y(v)) for t, v in zip(times, values)]
        if len(pts) >= 2:
            painter.setPen(QPen(line_color, 2.2))
            painter.drawPolyline(QPolygonF(pts))

        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(line_color)
        for point in (pts if len(pts) <= 3 else (pts[0], pts[-1])):
            painter.drawEllipse(point, 3.2, 3.2)
