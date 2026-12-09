"""Aspect-preserving live video widget supporting 16:9, 9:16, and visual-only mirror."""

from PySide6.QtCore import QRect, QSize, Qt
from PySide6.QtGui import QColor, QImage, QPainter, QPaintEvent, QPixmap, QResizeEvent
from PySide6.QtWidgets import QSizePolicy, QWidget


class VideoCanvas(QWidget):
    """Display QImage frames with Qt.KeepAspectRatio and optional display-only mirror."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._raw_image: QImage | None = None
        self._pixmap: QPixmap | None = None
        self._scaled_pixmap: QPixmap | None = None
        self._scaled_size: QSize = QSize()
        self._preview_mirror = False
        self.last_aspect_ratio: float = 0.0
        self._placeholder_text: str = "Menunggu tampilan kamera..."
        self.setMinimumSize(300, 210)
        self.setSizePolicy(
            QSizePolicy.Policy.Expanding,
            QSizePolicy.Policy.Expanding,
        )

    @property
    def preview_mirror(self) -> bool:
        """Whether display-only horizontal mirroring is enabled."""
        return self._preview_mirror

    def set_preview_mirror(self, enabled: bool) -> None:
        """Toggle visual-only horizontal mirroring without touching CV sensor input."""
        target = bool(enabled)
        if target == self._preview_mirror:
            return
        self._preview_mirror = target
        self._rebuild_pixmap()
        self.update()

    def set_placeholder_text(self, text: str) -> None:
        """Update placeholder message displayed when no video frame is active."""
        if self._placeholder_text == text:
            return
        self._placeholder_text = text
        if self._pixmap is None:
            self.update()

    def clear(self) -> None:
        """Clear the active frame and show placeholder guidance."""
        self._raw_image = None
        self._pixmap = None
        self._scaled_pixmap = None
        self._scaled_size = QSize()
        self.update()

    def set_frame(self, image: QImage | None) -> None:
        """Update displayed video frame and track incoming aspect ratio."""
        if image is None or image.isNull() or image.width() <= 0 or image.height() <= 0:
            self.clear()
            return

        self.last_aspect_ratio = float(image.width()) / float(image.height())
        self._raw_image = image.copy()
        self._rebuild_pixmap()
        self.update()

    def _rebuild_pixmap(self) -> None:
        if self._raw_image is None or self._raw_image.isNull():
            self._pixmap = None
        else:
            disp = self._raw_image.mirrored(True, False) if self._preview_mirror else self._raw_image
            self._pixmap = QPixmap.fromImage(disp)
        self._scaled_pixmap = None
        self._scaled_size = QSize()

    def resizeEvent(self, event: QResizeEvent) -> None:
        """Invalidate scaled pixmap cache when the canvas dimensions change."""
        if event.size() != self._scaled_size:
            self._scaled_pixmap = None
            self._scaled_size = QSize()
        super().resizeEvent(event)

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

            target_size = self.size()
            if self._scaled_pixmap is None or self._scaled_size != target_size:
                self._scaled_pixmap = self._pixmap.scaled(
                    target_size,
                    Qt.AspectRatioMode.KeepAspectRatio,
                    Qt.TransformationMode.SmoothTransformation,
                )
                self._scaled_size = QSize(target_size)

            scaled = self._scaled_pixmap
            x = (self.width() - scaled.width()) // 2
            y = (self.height() - scaled.height()) // 2
            painter.drawPixmap(QRect(x, y, scaled.width(), scaled.height()), scaled)
        finally:
            painter.end()
