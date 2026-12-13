"""Clinical light theme stylesheet and UI formatting helpers."""

import math

from PySide6.QtWidgets import QWidget

from app.models.domain import format_completion_status_label, format_sensor_mode_label
from app.ui.icons_rc import qInitResources

qInitResources()

CLINICAL_STYLESHEET = """
QWidget {
    background-color: #F4F7FA;
    color: #0F172A;
    font-family: "Segoe UI", Arial, sans-serif;
    font-size: 10pt;
}

QMainWindow {
    background-color: #F4F7FA;
}

QFrame#TopNavBar {
    background-color: #FFFFFF;
    border-bottom: 1px solid #CBD5E1;
}

QLabel#AppTitle {
    font-size: 13pt;
    font-weight: 700;
    color: #0F766E;
    background-color: transparent;
}

QFrame#Card {
    background-color: #FFFFFF;
    border: 1px solid #CBD5E1;
    border-radius: 10px;
}

QFrame#MetricCard {
    background-color: #F8FAFC;
    border: 1px solid #CBD5E1;
    border-radius: 8px;
}

QLabel#ScreenTitle {
    font-size: 15pt;
    font-weight: 700;
    color: #0F172A;
    background-color: transparent;
}

QLabel#SectionTitle {
    font-size: 11pt;
    font-weight: 700;
    color: #0F172A;
    background-color: transparent;
}

QLabel#MutedLabel {
    color: #475569;
    background-color: transparent;
}

QLabel#FieldError {
    color: #B91C1C;
    background-color: #FEE2E2;
    border: 1px solid #FCA5A5;
    border-radius: 6px;
    padding: 8px 10px;
    font-weight: 600;
}

QFrame#ErrorBanner {
    background-color: #FEE2E2;
    border: 1px solid #F87171;
    border-radius: 8px;
}

QLabel#ErrorBannerText {
    color: #991B1B;
    font-weight: 600;
    background-color: transparent;
}

QLabel#GuidanceBanner {
    background-color: #F0FDFA;
    border: 1px solid #99F6E4;
    border-radius: 8px;
    color: #115E59;
    padding: 8px 12px;
    font-weight: 600;
}

QLabel#DisclaimerBanner {
    background-color: #FFFBEB;
    border: 1px solid #FCD34D;
    border-radius: 8px;
    color: #92400E;
    padding: 8px 12px;
    font-weight: 600;
}

QLabel#WarningBanner {
    background-color: #FEF3C7;
    border: 1px solid #F59E0B;
    border-radius: 8px;
    color: #92400E;
    padding: 8px 12px;
    font-weight: 600;
}

QLabel#StatusBanner {
    background-color: #DCFCE7;
    border: 1px solid #86EFAC;
    border-radius: 8px;
    color: #166534;
    padding: 8px 12px;
    font-weight: 600;
}

QLabel#StatusBanner[statusVariant="error"] {
    background-color: #FEE2E2;
    border: 1px solid #FCA5A5;
    color: #B91C1C;
}

QLabel#StepCounterLabel {
    font-size: 48pt;
    font-weight: 800;
    color: #0F172A;
    background-color: transparent;
}

QLabel#CountdownOverlay {
    font-size: 28pt;
    font-weight: 800;
    color: #FFFFFF;
    background-color: rgba(15, 23, 42, 205);
    border: 2px solid #2DD4BF;
    border-radius: 14px;
    padding: 20px 28px;
}

QLabel#DirectionBanner {
    font-size: 16pt;
    font-weight: 700;
    color: #0F766E;
    background-color: #F0FDFA;
    border: 1px solid #99F6E4;
    border-radius: 8px;
    padding: 8px 14px;
}

QLabel[pill="true"] {
    border-radius: 12px;
    padding: 5px 12px;
    font-weight: 700;
}

QLabel[pill="true"][statusVariant="ok"] {
    background-color: #DCFCE7;
    color: #166534;
    border: 1px solid #86EFAC;
}

QLabel[pill="true"][statusVariant="warn"] {
    background-color: #FEF3C7;
    color: #92400E;
    border: 1px solid #FCD34D;
}

QLabel[pill="true"][statusVariant="error"] {
    background-color: #FEE2E2;
    color: #991B1B;
    border: 1px solid #FCA5A5;
}

QLabel[pill="true"][statusVariant="info"] {
    background-color: #CCFBF1;
    color: #115E59;
    border: 1px solid #5EEAD4;
}

QLabel[pill="true"][statusVariant="neutral"] {
    background-color: #E2E8F0;
    color: #334155;
    border: 1px solid #CBD5E1;
}

QLineEdit, QComboBox, QSpinBox, QPlainTextEdit {
    background-color: #FFFFFF;
    border: 1px solid #CBD5E1;
    border-radius: 6px;
    padding: 6px 10px;
    color: #0F172A;
}

QLineEdit:focus, QComboBox:focus, QSpinBox:focus, QPlainTextEdit:focus {
    border: 2px solid #0D9488;
}

QRadioButton, QCheckBox {
    background-color: transparent;
    color: #0F172A;
    spacing: 8px;
    padding: 4px 6px;
    border-radius: 6px;
}

QRadioButton:enabled:hover, QCheckBox:enabled:hover,
QRadioButton:focus, QCheckBox:focus {
    background-color: #F0FDFA;
}

QRadioButton:disabled, QCheckBox:disabled {
    color: #94A3B8;
}

QRadioButton::indicator, QCheckBox::indicator {
    width: 18px;
    height: 18px;
    border: none;
    background-color: transparent;
}

QRadioButton::indicator:unchecked {
    image: url(:/icons/radio_unchecked.svg);
}

QRadioButton::indicator:unchecked:hover {
    image: url(:/icons/radio_hover.svg);
}

QRadioButton::indicator:checked {
    image: url(:/icons/radio_checked.svg);
}

QRadioButton::indicator:disabled, QRadioButton::indicator:checked:disabled {
    image: url(:/icons/radio_disabled.svg);
}

QCheckBox::indicator:unchecked {
    image: url(:/icons/check_unchecked.svg);
}

QCheckBox::indicator:unchecked:hover {
    image: url(:/icons/check_hover.svg);
}

QCheckBox::indicator:checked {
    image: url(:/icons/check_checked.svg);
}

QCheckBox::indicator:disabled, QCheckBox::indicator:checked:disabled {
    image: url(:/icons/check_disabled.svg);
}

QPushButton {
    background-color: #FFFFFF;
    border: 1px solid #CBD5E1;
    border-radius: 7px;
    padding: 7px 14px;
    font-weight: 600;
    color: #0F172A;
}

QPushButton:hover {
    background-color: #F1F5F9;
}

QPushButton:disabled {
    background-color: #E2E8F0;
    color: #94A3B8;
    border-color: #CBD5E1;
}

QPushButton[role="primary"] {
    background-color: #0F766E;
    border-color: #0F766E;
    color: #FFFFFF;
}

QPushButton[role="primary"]:hover {
    background-color: #0D9488;
}

QPushButton[role="primary"]:disabled {
    background-color: #99F6E4;
    border-color: #99F6E4;
    color: #F8FAFC;
}

QPushButton[role="danger"] {
    background-color: #DC2626;
    border-color: #DC2626;
    color: #FFFFFF;
}

QPushButton[role="danger"]:hover {
    background-color: #B91C1C;
}

QPushButton[role="warning"] {
    background-color: #D97706;
    border-color: #D97706;
    color: #FFFFFF;
}

QPushButton[role="warning"]:hover {
    background-color: #B45309;
}

QPushButton[navStep="true"] {
    background-color: #F1F5F9;
    border: 1px solid #CBD5E1;
    border-radius: 6px;
    padding: 5px 9px;
    color: #334155;
    font-weight: 600;
}

QPushButton[navStep="true"]:checked {
    background-color: #0F766E;
    border-color: #0F766E;
    color: #FFFFFF;
}

QPushButton[navStep="true"]:disabled {
    color: #94A3B8;
    background-color: #F8FAFC;
}

QTableWidget {
    background-color: #FFFFFF;
    border: 1px solid #CBD5E1;
    border-radius: 6px;
    gridline-color: #E2E8F0;
    selection-background-color: #CCFBF1;
    selection-color: #0F172A;
}

QHeaderView::section {
    background-color: #F1F5F9;
    color: #0F172A;
    font-weight: 700;
    border: none;
    border-bottom: 1px solid #CBD5E1;
    border-right: 1px solid #E2E8F0;
    padding: 6px 8px;
}

QProgressBar {
    background-color: #E2E8F0;
    border: none;
    border-radius: 6px;
    height: 12px;
    text-align: center;
}

QProgressBar::chunk {
    background-color: #0F766E;
    border-radius: 6px;
}

QFrame#InterpretationBanner {
    background-color: #F8FAFC;
    border: 1px solid #CBD5E1;
    border-radius: 8px;
}
QFrame#InterpretationBanner[statusVariant="ok"] {
    background-color: #F0FDF4;
    border: 1px solid #86EFAC;
}
QFrame#InterpretationBanner[statusVariant="warn"] {
    background-color: #FFFBEB;
    border: 1px solid #FCD34D;
}
QFrame#InterpretationBanner[statusVariant="error"] {
    background-color: #FEF2F2;
    border: 1px solid #FCA5A5;
}

QLabel#MicroBadge {
    border-radius: 8px;
    padding: 2px 8px;
    font-size: 8.5pt;
    font-weight: 700;
    background-color: #E2E8F0;
    color: #334155;
}
QLabel#MicroBadge[statusVariant="ok"] { background-color: #DCFCE7; color: #166534; }
QLabel#MicroBadge[statusVariant="warn"] { background-color: #FEF3C7; color: #92400E; }
QLabel#MicroBadge[statusVariant="error"] { background-color: #FEE2E2; color: #991B1B; }

QTabWidget#ResultTabs::pane {
    border: 1px solid #CBD5E1;
    border-radius: 8px;
    background-color: #FFFFFF;
    top: -1px;
}
QTabWidget#ResultTabs QTabBar::tab {
    background-color: #E2E8F0;
    color: #334155;
    border: 1px solid #CBD5E1;
    border-bottom: none;
    border-top-left-radius: 6px;
    border-top-right-radius: 6px;
    padding: 5px 12px;
    margin-right: 3px;
    font-weight: 600;
}
QTabWidget#ResultTabs QTabBar::tab:selected {
    background-color: #FFFFFF;
    color: #0F766E;
    font-weight: 700;
}
"""


def set_status_variant(widget: QWidget, variant: str) -> None:
    """Apply a semantic status variant (ok, warn, error, info, neutral) and repolish."""
    if widget.property("statusVariant") == variant:
        return
    widget.setProperty("statusVariant", variant)
    style = widget.style()
    if style is not None:
        style.unpolish(widget)
        style.polish(widget)


def clinical_flag_variant(clinical_flag: str) -> str:
    """Map FST clinical_flag text to a semantic badge style variant."""
    if clinical_flag == "Normal":
        return "ok"
    if clinical_flag == "Deviasi Signifikan":
        return "error"
    if clinical_flag == "Perlu Perhatian (Pergeseran)":
        return "warn"
    return "warn"


def format_sensor_mode_id(sensor_mode: str) -> str:
    """Translate internal sensor_mode identifiers into clear Indonesian labels."""
    return format_sensor_mode_label(sensor_mode)


def format_completion_status_id(completion_status: str) -> str:
    """Translate internal completion_status identifiers into Indonesian labels."""
    return format_completion_status_label(completion_status)


def format_clinical_angle_deg(value_deg: float, *, threshold_deg: float = 30.0) -> str:
    """Format clinical angle with extra precision near 5 deg and threshold_deg boundaries."""
    val = float(value_deg)
    if not math.isfinite(val) or val == 0.0:
        return "+0.0°"
    abs_val = abs(val)
    th = abs(float(threshold_deg)) if math.isfinite(threshold_deg) else 30.0
    if (4.95 <= abs_val < 5.0) or ((th - 0.05) <= abs_val < th):
        trunc = math.copysign(math.floor(abs_val * 100.0) / 100.0, val)
        return f"{trunc:+.2f}°"
    return f"{val:+.1f}°"
