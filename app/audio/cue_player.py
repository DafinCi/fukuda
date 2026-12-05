"""Offline WAV cue player backed by PySide6 QSoundEffect."""

from pathlib import Path

from PySide6.QtCore import QObject, QUrl
from PySide6.QtMultimedia import QSoundEffect

DEFAULT_CUE_NAMES: tuple[str, ...] = (
    "kalibrasi",
    "mulai",
    "setengah",
    "selesai",
    "siap_beep",
)


class AudioCuePlayer(QObject):
    """Preload and play offline WAV voice/chime cues without blocking the UI."""

    def __init__(self, audio_dir: Path, parent: QObject | None = None) -> None:
        super().__init__(parent)
        self._audio_dir = Path(audio_dir)
        self._muted = False
        self._effects: dict[str, QSoundEffect] = {}
        self._load_effects()

    @property
    def is_muted(self) -> bool:
        """Whether cue playback is currently muted."""
        return self._muted

    def set_muted(self, muted: bool) -> None:
        """Mute or unmute all preloaded audio cues safely."""
        self._muted = bool(muted)
        for effect in self._effects.values():
            try:
                effect.setMuted(self._muted)
                if self._muted and effect.isPlaying():
                    effect.stop()
            except Exception:
                continue

    def play(self, cue_name: str) -> bool:
        """Play a preloaded cue by name, returning True if playback started."""
        if self._muted or not isinstance(cue_name, str):
            return False

        effect = self._effects.get(cue_name.strip().lower())
        if effect is None:
            return False

        try:
            if effect.status() == QSoundEffect.Status.Error:
                return False
            self.stop_all()
            effect.play()
            return True
        except Exception:
            return False

    def stop_all(self) -> None:
        """Stop any currently playing cue safely."""
        for effect in self._effects.values():
            try:
                if effect.isPlaying():
                    effect.stop()
            except Exception:
                continue

    def _load_effects(self) -> None:
        if not self._audio_dir.exists() or not self._audio_dir.is_dir():
            return

        wav_paths: dict[str, Path] = {}
        for name in DEFAULT_CUE_NAMES:
            candidate = self._audio_dir / f"{name}.wav"
            if candidate.exists():
                wav_paths[name] = candidate
        for candidate in sorted(self._audio_dir.glob("*.wav")):
            wav_paths.setdefault(candidate.stem.lower(), candidate)

        for key, wav_path in wav_paths.items():
            if not wav_path.is_file() or wav_path.stat().st_size == 0:
                continue
            try:
                effect = QSoundEffect(self)
                effect.setSource(QUrl.fromLocalFile(str(wav_path.resolve())))
                effect.setVolume(1.0)
                effect.setMuted(self._muted)
                self._effects[key] = effect
            except Exception:
                continue
