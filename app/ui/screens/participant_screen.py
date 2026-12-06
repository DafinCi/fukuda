"""Screen 1: Participant NIM lookup, registration, and anthropometric validation."""

import math

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QComboBox,
    QFormLayout,
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPushButton,
    QSizePolicy,
    QVBoxLayout,
    QWidget,
)

from app.data.database import Database, ParticipantRepository, normalize_nim
from app.models.domain import Participant
from app.ui.styles import set_status_variant

_MIN_HEIGHT_CM = 50.0
_MAX_HEIGHT_CM = 250.0
_MIN_AGE_YEARS = 5
_MAX_AGE_YEARS = 120


class ParticipantScreen(QWidget):
    """Register or look up FST participants by normalized NIM."""

    participant_saved = Signal(object)
    participant_loaded = Signal(object)
    participant_cleared = Signal()
    continue_requested = Signal(object)

    def __init__(self, db: Database, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._db = db
        self._repo = ParticipantRepository(db)
        self._loaded_nim: str | None = None
        self.current_participant: Participant | None = None

        self._build_ui()
        self._connect_signals()

    def _build_ui(self) -> None:
        root = QVBoxLayout(self)
        root.setContentsMargins(24, 20, 24, 20)
        root.setSpacing(14)

        header = QLabel("1. Data & Registrasi Peserta")
        header.setObjectName("ScreenTitle")
        subtitle = QLabel(
            "Masukkan NIM untuk mencari peserta yang sudah terdaftar atau mendaftarkan peserta baru. "
            "Tinggi badan wajib diisi untuk kalibrasi skala otomatis."
        )
        subtitle.setObjectName("MutedLabel")
        subtitle.setWordWrap(True)
        root.addWidget(header)
        root.addWidget(subtitle)

        card = QFrame()
        card.setObjectName("Card")
        card_layout = QVBoxLayout(card)
        card_layout.setContentsMargins(20, 18, 20, 18)
        card_layout.setSpacing(14)

        # NIM lookup row
        nim_row = QHBoxLayout()
        nim_row.setSpacing(10)
        self.nim_input = QLineEdit()
        self.nim_input.setPlaceholderText("Contoh: 220101 atau FIS001")
        self.lookup_button = QPushButton("Cek NIM")
        self.session_badge_label = QLabel("Peserta Baru")
        self.session_badge_label.setProperty("pill", True)
        self.session_badge_label.setMinimumWidth(215)
        self.session_badge_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.session_badge_label.setSizePolicy(
            QSizePolicy.Policy.Fixed,
            QSizePolicy.Policy.Fixed,
        )
        set_status_variant(self.session_badge_label, "neutral")
        nim_row.addWidget(self.nim_input, stretch=1)
        nim_row.addWidget(self.lookup_button)
        nim_row.addWidget(self.session_badge_label)

        self.name_input = QLineEdit()
        self.name_input.setPlaceholderText("Nama lengkap peserta")

        self.age_input = QLineEdit()
        self.age_input.setPlaceholderText("Opsional (contoh: 21)")

        self.gender_combo = QComboBox()
        self.gender_combo.addItem("Tidak disebutkan", None)
        self.gender_combo.addItem("Laki-laki (L)", "L")
        self.gender_combo.addItem("Perempuan (P)", "P")
        self.gender_combo.addItem("Lainnya", "Lainnya")

        self.height_input = QLineEdit()
        self.height_input.setPlaceholderText("Wajib diisi, 50–250 cm (contoh: 165)")

        form = QFormLayout()
        form.setLabelAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        form.setHorizontalSpacing(14)
        form.setVerticalSpacing(12)
        form.addRow("NIM Peserta *", nim_row)
        form.addRow("Nama Lengkap *", self.name_input)
        form.addRow("Usia (Tahun)", self.age_input)
        form.addRow("Jenis Kelamin", self.gender_combo)
        form.addRow("Tinggi Badan (cm) *", self.height_input)
        card_layout.addLayout(form)

        self.error_label = QLabel()
        self.error_label.setObjectName("FieldError")
        self.error_label.setWordWrap(True)
        self.error_label.hide()
        card_layout.addWidget(self.error_label)

        actions = QHBoxLayout()
        actions.setSpacing(10)
        self.clear_button = QPushButton("Reset Form")
        self.continue_button = QPushButton("Simpan & Lanjut ke Persiapan")
        self.continue_button.setProperty("role", "primary")
        actions.addWidget(self.clear_button)
        actions.addStretch(1)
        actions.addWidget(self.continue_button)
        card_layout.addLayout(actions)

        root.addWidget(card)
        root.addStretch(1)

    def _connect_signals(self) -> None:
        self.lookup_button.clicked.connect(self.lookup_nim)
        self.nim_input.returnPressed.connect(self.lookup_nim)
        self.nim_input.textChanged.connect(self._on_nim_text_changed)
        self.clear_button.clicked.connect(self.reset_form)
        self.continue_button.clicked.connect(self._on_continue_clicked)

    def _on_nim_text_changed(self, raw_text: str) -> None:
        cleaned = raw_text.strip().upper()
        if not cleaned:
            if self._loaded_nim is not None:
                self._clear_profile_fields()
            self._loaded_nim = None
            self.current_participant = None
            self._set_badge("Peserta Baru", "neutral")
            self.participant_cleared.emit()
            return

        existing = self._repo.get_by_nim(cleaned)
        if existing is not None:
            self._populate_participant(existing)
            return

        if self._loaded_nim is not None and cleaned != self._loaded_nim:
            self._clear_profile_fields()
            self._loaded_nim = None
            self.current_participant = None
            self.participant_cleared.emit()
        self._set_badge("Peserta Baru", "neutral")

    def lookup_nim(self) -> bool:
        """Look up participant by normalized NIM and auto-fill existing profile."""
        raw_nim = self.nim_input.text()
        try:
            norm_nim = normalize_nim(raw_nim)
        except ValueError:
            self._show_error("NIM peserta wajib diisi sebelum melakukan pencarian.")
            self.nim_input.setFocus()
            return False

        self.error_label.hide()
        existing = self._repo.get_by_nim(norm_nim)
        if existing is None:
            if self._loaded_nim is not None:
                self._clear_profile_fields()
            self._loaded_nim = None
            self._set_badge("NIM Baru (Belum Terdaftar)", "info")
            return False

        self._populate_participant(existing)
        return True

    def refresh_session_badge(self) -> None:
        """Refresh the previous-sessions badge count for the active/loaded NIM."""
        target_nim = self._loaded_nim or (
            self.current_participant.nim if self.current_participant is not None else None
        )
        if not target_nim:
            return
        count = self._repo.count_sessions(target_nim)
        self._set_badge(f"Terdaftar — {count} sesi sebelumnya", "info")

    def reset_form(self) -> None:
        """Clear all fields and reset active participant state."""
        self.setUpdatesEnabled(False)
        try:
            self._loaded_nim = None
            self.current_participant = None
            self.nim_input.blockSignals(True)
            try:
                self.nim_input.clear()
            finally:
                self.nim_input.blockSignals(False)
            self._clear_profile_fields()
            self.error_label.hide()
            self._set_badge("Peserta Baru", "neutral")
        finally:
            self.setUpdatesEnabled(True)
        self.participant_cleared.emit()
        self.nim_input.setFocus()

    def validate_and_save(self) -> bool:
        """Validate form fields, upsert participant into SQLite, and return success."""
        try:
            norm_nim = normalize_nim(self.nim_input.text())
        except ValueError:
            self._show_error("NIM peserta wajib diisi.")
            self.nim_input.setFocus()
            return False

        full_name = self.name_input.text().strip()
        if not full_name:
            self._show_error("Nama lengkap peserta wajib diisi.")
            self.name_input.setFocus()
            return False

        age_val: int | None = None
        age_text = self.age_input.text().strip()
        if age_text:
            try:
                age_val = int(age_text)
            except ValueError:
                self._show_error(
                    f"Usia harus berupa angka bulat antara {_MIN_AGE_YEARS}–{_MAX_AGE_YEARS} tahun."
                )
                self.age_input.setFocus()
                return False
            if not (_MIN_AGE_YEARS <= age_val <= _MAX_AGE_YEARS):
                self._show_error(
                    f"Usia harus berada di antara {_MIN_AGE_YEARS}–{_MAX_AGE_YEARS} tahun."
                )
                self.age_input.setFocus()
                return False

        height_text = self.height_input.text().strip().replace(",", ".")
        if not height_text:
            self._show_error(
                f"Tinggi badan wajib diisi dengan angka antara {_MIN_HEIGHT_CM:.0f}–{_MAX_HEIGHT_CM:.0f} cm."
            )
            self.height_input.setFocus()
            return False

        try:
            height_cm = float(height_text)
        except ValueError:
            self._show_error(
                f"Tinggi badan harus berupa angka yang valid ({_MIN_HEIGHT_CM:.0f}–{_MAX_HEIGHT_CM:.0f} cm)."
            )
            self.height_input.setFocus()
            return False

        if not math.isfinite(height_cm) or not (_MIN_HEIGHT_CM <= height_cm <= _MAX_HEIGHT_CM):
            self._show_error(
                f"Tinggi badan harus berada dalam rentang {_MIN_HEIGHT_CM:.0f}–{_MAX_HEIGHT_CM:.0f} cm "
                "(untuk kalibrasi skala kamera yang akurat)."
            )
            self.height_input.setFocus()
            return False

        gender_val = self.gender_combo.currentData()
        saved = self._repo.upsert(
            Participant(
                nim=norm_nim,
                full_name=full_name,
                age=age_val,
                gender=gender_val,
                height_cm=height_cm,
            )
        )
        self.error_label.hide()
        self.current_participant = saved
        self._loaded_nim = saved.nim
        self.nim_input.blockSignals(True)
        try:
            self.nim_input.setText(saved.nim)
        finally:
            self.nim_input.blockSignals(False)
        count = self._repo.count_sessions(saved.nim)
        self._set_badge(f"Terdaftar — {count} sesi sebelumnya", "ok")
        self.participant_saved.emit(saved)
        return True

    def _on_continue_clicked(self) -> None:
        if self.validate_and_save() and self.current_participant is not None:
            self.continue_requested.emit(self.current_participant)

    def _populate_participant(self, participant: Participant) -> None:
        self.setUpdatesEnabled(False)
        try:
            self._loaded_nim = participant.nim
            self.current_participant = participant
            self.name_input.setText(participant.full_name)
            self.age_input.setText("" if participant.age is None else str(participant.age))
            gender_idx = self.gender_combo.findData(participant.gender)
            self.gender_combo.setCurrentIndex(gender_idx if gender_idx >= 0 else 0)
            self.height_input.setText(f"{participant.height_cm:g}")
            self.error_label.hide()
            count = self._repo.count_sessions(participant.nim)
            self._set_badge(f"Terdaftar — {count} sesi sebelumnya", "info")
        finally:
            self.setUpdatesEnabled(True)
        self.participant_loaded.emit(participant)

    def _clear_profile_fields(self) -> None:
        self.name_input.clear()
        self.age_input.clear()
        self.gender_combo.setCurrentIndex(0)
        self.height_input.clear()

    def _set_badge(self, text: str, variant: str) -> None:
        self.session_badge_label.setText(text)
        set_status_variant(self.session_badge_label, variant)

    def _show_error(self, message: str) -> None:
        self.error_label.setText(message)
        self.error_label.show()
