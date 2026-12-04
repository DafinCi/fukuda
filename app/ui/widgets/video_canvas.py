"""Aspect-preserving live video widget supporting 16:9 and 9:16 camera feeds."""

from PySide6.QtCore import QRect, Qt
from PySide6.QtGui import QColor, QImage, QPainter, QPaintEvent, QPixmap
from PySide6.QtWidgets import QSizePolicy, QWidget


class VideoCanvas(QWidget):
    """Display QImage frames with Qt.KeepAspectRatio without distorting orientation."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._pixmap: QPixmap | None = None
        self.last_aspect_ratio: float = 0.0
        self._placeholder_text: str = "Menunggu tampilan kamera..."
        self.setMinimumSize(320, 240)
        self.setSizePolicy(
            QSizePolicy.Policy.Expanding,
            QSizePolicy.Policy.Expanding,
        )

    def set_placeholder_text(self, text: str) -> None:
        """Update placeholder message displayed when no video frame is active."""
        self._placeholder_text = text
        if self._pixmap is None:
            self.update()

    def clear(self) -> None:
        """Clear the active frame and show placeholder guidance."""
        self._pixmap = None
        self.update()

    def set_frame(self, image: QImage | None) -> None:
        """Update displayed video frame and track incoming aspect ratio."""
        if image is None or image.isNull() or image.width() <= 0 or image.height() <= 0:
            self.clear()
            return

        self.last_aspect_ratio = float(image.width()) / float(image.height())
        self._pixmap = QPixmap.fromImage(image)
        self.update()

    def paintEvent(self, event: QPaintEvent) -> None:
        """Render the current frame centered inside a dark letterbox canvas."""
        del event
        if self.width() <= 0 or self.height() <= 0:
            return

        painter = QPainter(self)
        try:
            painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, True)
            painter.fillRect(self.rect(), QColor("#0F172A"))

            if self._pixmap is None or self._pixmap.isNull():
                painter.setPen(QColor("#CBD5E1"))
                painter.drawText(
                    self.rect(),
                    Qt.AlignmentFlag.AlignCenter | Qt.TextFlag.TextWordWrap,
                    self._placeholder_text,
                )
                return

            scaled = self._pixmap.scaled(
                self.size(),
                Qt.AspectRatioMode.KeepAspectRatio,
                Qt.TransformationMode.SmoothTransformation,
            )
            x = (self.width() - scaled.width()) // 2
            y = (self.height() - scaled.height()) // 2
            painter.drawPixmap(QRect(x, y, scaled.width(), scaled.height()), scaled)
        finally:
            painter.end()
