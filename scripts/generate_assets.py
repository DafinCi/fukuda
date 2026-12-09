"""Generate offline Indonesian audio cues, 14 cm ArUco marker PDF, and fetch MediaPipe model."""

from __future__ import annotations

import argparse
from array import array
import base64
import io
import json
import math
from pathlib import Path
import shutil
import struct
import subprocess
import sys
import tempfile
import urllib.request
import wave

import cv2
from fpdf import FPDF

REPO_ROOT = Path(__file__).resolve().parent.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from app.config import load_config  # noqa: E402

POSE_LANDMARKER_URL = (
    "https://storage.googleapis.com/mediapipe-models/pose_landmarker/"
    "pose_landmarker_full/float16/latest/pose_landmarker_full.task"
)
_MIN_MODEL_SIZE_BYTES = 1_000_000
_SAMPLE_RATE_HZ = 22050
_NO_INDONESIAN_VOICE_EXIT = 3
_EDGE_TTS_VOICE_ID = "id-ID-GadisNeural"
_MIN_SPEECH_DURATION_S = 1.1

CUE_PHRASES_ID: dict[str, str] = {
    "kalibrasi": "Kalibrasi tiga detik, tetap diam.",
    "mulai": "Tutup mata. Tiga, dua, satu, mulai!",
    "setengah": "Setengah target langkah tercapai.",
    "selesai": "Selesai! Berhenti dan buka mata.",
    "gagal": "Tes terhenti, silakan buka mata.",
}

# Melodic chime definitions as tuples of (frequency_hz, duration_s, pause_after_s)
_CHIME_PATTERNS: dict[str, tuple[tuple[float, float, float], ...]] = {
    "kalibrasi": (
        (523.25, 0.18, 0.05),
        (659.25, 0.26, 0.0),
    ),
    "mulai": (
        (440.00, 0.11, 0.14),
        (440.00, 0.11, 0.14),
        (440.00, 0.11, 0.14),
        (659.25, 0.14, 0.03),
        (880.00, 0.28, 0.0),
    ),
    "setengah": (
        (587.33, 0.14, 0.05),
        (783.99, 0.24, 0.0),
    ),
    "selesai": (
        (523.25, 0.12, 0.03),
        (659.25, 0.12, 0.03),
        (783.99, 0.14, 0.03),
        (1046.50, 0.36, 0.0),
    ),
    "gagal": (
        (659.25, 0.16, 0.06),
        (440.00, 0.30, 0.0),
    ),
}


def _write_pcm_wav(path: Path, samples: list[float], sample_rate: int = _SAMPLE_RATE_HZ) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    pcm = bytearray()
    for s in samples:
        clamped = max(-1.0, min(1.0, s))
        pcm.extend(struct.pack("<h", int(round(clamped * 32767.0))))

    with wave.open(str(path), "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(sample_rate)
        wf.writeframes(bytes(pcm))


def _synthesize_tone(
    freq_hz: float,
    duration_s: float,
    sample_rate: int = _SAMPLE_RATE_HZ,
    amplitude: float = 0.45,
) -> list[float]:
    total = max(1, int(round(duration_s * sample_rate)))
    fade_samples = max(1, min(total // 4, int(0.018 * sample_rate)))
    out: list[float] = []
    for i in range(total):
        t = i / sample_rate
        env = 1.0
        if i < fade_samples:
            env = 0.5 * (1.0 - math.cos(math.pi * i / fade_samples))
        elif i >= total - fade_samples:
            rem = total - 1 - i
            env = 0.5 * (1.0 - math.cos(math.pi * rem / fade_samples))
        wave_val = (
            0.80 * math.sin(2.0 * math.pi * freq_hz * t)
            + 0.20 * math.sin(2.0 * math.pi * (2.0 * freq_hz) * t)
        )
        out.append(amplitude * env * wave_val)
    return out


def _generate_chime_cues(audio_dir: Path) -> None:
    for name, pattern in _CHIME_PATTERNS.items():
        samples: list[float] = []
        for freq_hz, dur_s, pause_s in pattern:
            samples.extend(_synthesize_tone(freq_hz, dur_s))
            if pause_s > 0.0:
                samples.extend([0.0] * int(round(pause_s * _SAMPLE_RATE_HZ)))
        _write_pcm_wav(audio_dir / f"{name}.wav", samples)


def _trim_wav_silence(
    path: Path,
    *,
    threshold: int = 260,
    lead_pad_s: float = 0.04,
    tail_pad_s: float = 0.10,
) -> None:
    """Strip excess leading/trailing silence from a 16-bit mono PCM WAV with 15 ms fade."""
    if not path.exists() or not path.is_file():
        return
    with wave.open(str(path), "rb") as wf:
        if wf.getnchannels() != 1 or wf.getsampwidth() != 2:
            return
        rate = wf.getframerate()
        raw = wf.readframes(wf.getnframes())

    samples = array("h")
    samples.frombytes(raw)
    if sys.byteorder != "little":
        samples.byteswap()
    if not samples:
        return

    active = [i for i, val in enumerate(samples) if abs(val) > threshold]
    if not active:
        return

    start = max(0, active[0] - int(round(lead_pad_s * rate)))
    end = min(len(samples), active[-1] + 1 + int(round(tail_pad_s * rate)))
    trimmed = list(samples[start:end])
    fade_n = min(len(trimmed) // 4, max(1, int(round(0.015 * rate))))
    for i in range(fade_n):
        w_in = 0.5 * (1.0 - math.cos(math.pi * i / fade_n))
        trimmed[i] = int(round(trimmed[i] * w_in))
        j = len(trimmed) - 1 - i
        trimmed[j] = int(round(trimmed[j] * w_in))

    pcm = bytearray()
    for val in trimmed:
        pcm.extend(struct.pack("<h", max(-32768, min(32767, val))))
    tmp = path.with_suffix(".wav.trim")
    with wave.open(str(tmp), "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(rate)
        wf.writeframes(bytes(pcm))
    tmp.replace(path)


def _wav_stats(path: Path) -> tuple[int, float, int, float] | None:
    """Return ``(sample_rate, duration_s, peak, rms)`` for a valid non-silent mono 16-bit PCM WAV."""
    if not path.exists() or not path.is_file() or path.stat().st_size == 0:
        return None
    try:
        with wave.open(str(path), "rb") as wf:
            channels = wf.getnchannels()
            sampwidth = wf.getsampwidth()
            framerate = wf.getframerate()
            nframes = wf.getnframes()
            if channels != 1 or sampwidth != 2 or framerate <= 0 or nframes <= 0:
                return None
            raw = wf.readframes(nframes)
    except Exception:
        return None

    samples = array("h")
    samples.frombytes(raw)
    if sys.byteorder != "little":
        samples.byteswap()
    if not samples:
        return None

    peak = max(abs(s) for s in samples)
    if peak <= 0:
        return None
    mean_sq = sum(s * s for s in samples) / len(samples)
    rms = math.sqrt(mean_sq)
    duration_s = len(samples) / float(framerate)
    return framerate, duration_s, peak, rms


def _is_valid_wav(path: Path) -> bool:
    if not path.exists() or not path.is_file() or path.stat().st_size == 0:
        return False
    try:
        with wave.open(str(path), "rb") as wf:
            return wf.getnframes() > 0 and wf.getsampwidth() in (1, 2, 4)
    except Exception:
        return False


def _is_valid_speech_wav(path: Path) -> bool:
    stats = _wav_stats(path)
    if stats is None:
        return False
    _, duration_s, _, rms = stats
    return duration_s >= _MIN_SPEECH_DURATION_S and rms > 50.0


def _try_windows_winrt_indonesian(audio_dir: Path) -> bool:
    """Try Windows OneCore / WinRT SpeechSynthesizer with an Indonesian (id*) voice."""
    if sys.platform != "win32":
        return False

    ps_lines = [
        "Add-Type -AssemblyName System.Runtime.WindowsRuntime",
        "$null = [Windows.Media.SpeechSynthesis.SpeechSynthesizer, Windows.Media.SpeechSynthesis, ContentType=WindowsRuntime]",
        "$null = [Windows.Storage.Streams.DataReader, Windows.Storage.Streams, ContentType=WindowsRuntime]",
        "$asTaskGeneric = ([System.WindowsRuntimeSystemExtensions].GetMethods() | Where-Object {",
        "  $_.Name -eq 'AsTask' -and $_.GetParameters().Count -eq 1 -and $_.GetParameters()[0].ParameterType.Name -eq 'IAsyncOperation`1'",
        "})[0]",
        "function Await-WinRtOp($op, $resultType) {",
        "  $task = $asTaskGeneric.MakeGenericMethod($resultType).Invoke($null, @($op))",
        "  $task.Wait()",
        "  return $task.Result",
        "}",
        "$synth = New-Object Windows.Media.SpeechSynthesis.SpeechSynthesizer",
        "try {",
        "  $voice = [Windows.Media.SpeechSynthesis.SpeechSynthesizer]::AllVoices | Where-Object {",
        "    $_.Language -like 'id*'",
        "  } | Select-Object -First 1",
        f"  if ($null -eq $voice) {{ exit {_NO_INDONESIAN_VOICE_EXIT} }}",
        "  $synth.Voice = $voice",
    ]
    for name, phrase in CUE_PHRASES_ID.items():
        wav_path = str((audio_dir / f"{name}.wav").resolve()).replace("'", "''")
        safe_phrase = phrase.replace("'", "''")
        ps_lines.extend([
            f"  $stream = Await-WinRtOp ($synth.SynthesizeTextToStreamAsync('{safe_phrase}')) ([Windows.Media.SpeechSynthesis.SpeechSynthesisStream])",
            "  $size = [uint32]$stream.Size",
            "  $reader = New-Object Windows.Storage.Streams.DataReader($stream.GetInputStreamAt(0))",
            "  $null = Await-WinRtOp ($reader.LoadAsync($size)) ([uint32])",
            "  $bytes = New-Object byte[] $size",
            "  $reader.ReadBytes($bytes)",
            f"  [System.IO.File]::WriteAllBytes('{wav_path}', $bytes)",
            "  $reader.Dispose()",
            "  $stream.Dispose()",
        ])
    ps_lines.extend([
        "} finally {",
        "  $synth.Dispose()",
        "}",
    ])
    encoded = base64.b64encode("\n".join(ps_lines).encode("utf-16-le")).decode("ascii")

    try:
        proc = subprocess.run(
            ["powershell", "-NoProfile", "-NonInteractive", "-EncodedCommand", encoded],
            capture_output=True,
            text=True,
            timeout=30,
        )
    except Exception:
        return False

    if proc.returncode != 0:
        return False

    return all(_is_valid_speech_wav(audio_dir / f"{name}.wav") for name in CUE_PHRASES_ID)


def _try_windows_sapi_indonesian(audio_dir: Path) -> bool:
    if sys.platform != "win32":
        return False

    ps_lines = [
        "Add-Type -AssemblyName System.Speech",
        "$synth = New-Object System.Speech.Synthesis.SpeechSynthesizer",
        "try {",
        "  $voice = $synth.GetInstalledVoices() | Where-Object {",
        "    $_.Enabled -and ($_.VoiceInfo.Culture.Name -like 'id*' -or $_.VoiceInfo.Culture.TwoLetterISOLanguageName -eq 'id')",
        "  } | Select-Object -First 1",
        f"  if ($null -eq $voice) {{ exit {_NO_INDONESIAN_VOICE_EXIT} }}",
        "  $synth.SelectVoice($voice.VoiceInfo.Name)",
        "  $synth.Rate = 0",
    ]
    for name, phrase in CUE_PHRASES_ID.items():
        wav_path = str((audio_dir / f"{name}.wav").resolve()).replace("'", "''")
        safe_phrase = phrase.replace("'", "''")
        ps_lines.append(f"  $synth.SetOutputToWaveFile('{wav_path}')")
        ps_lines.append(f"  $synth.Speak('{safe_phrase}')")
    ps_lines.extend([
        "  $synth.SetOutputToNull()",
        "} finally {",
        "  $synth.Dispose()",
        "}",
    ])
    script_text = "\n".join(ps_lines)
    encoded = base64.b64encode(script_text.encode("utf-16-le")).decode("ascii")

    try:
        proc = subprocess.run(
            ["powershell", "-NoProfile", "-NonInteractive", "-EncodedCommand", encoded],
            capture_output=True,
            text=True,
            timeout=30,
        )
    except Exception:
        return False

    if proc.returncode != 0:
        return False

    return all(_is_valid_speech_wav(audio_dir / f"{name}.wav") for name in CUE_PHRASES_ID)


_AV_MP3_TO_WAV_SCRIPT = """
import json
import sys
import wave

import av

for mp3_path, wav_path, sample_rate in json.loads(sys.argv[1]):
    resampler = av.AudioResampler(format="s16", layout="mono", rate=int(sample_rate))
    pcm = bytearray()
    with av.open(mp3_path) as container:
        for frame in container.decode(audio=0):
            for resampled in resampler.resample(frame):
                nbytes = resampled.samples * 2
                pcm.extend(bytes(resampled.planes[0])[:nbytes])
        for resampled in resampler.resample(None):
            nbytes = resampled.samples * 2
            pcm.extend(bytes(resampled.planes[0])[:nbytes])
    with wave.open(wav_path, "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(int(sample_rate))
        wf.writeframes(bytes(pcm))
"""


def _decode_mp3_pairs_to_wav(
    pairs: list[tuple[str, str, int]],
    uvx_exe: str | None,
) -> bool:
    ffmpeg_exe = shutil.which("ffmpeg")
    if ffmpeg_exe is not None:
        try:
            for mp3_path, wav_path, sample_rate in pairs:
                proc = subprocess.run(
                    [
                        ffmpeg_exe,
                        "-y",
                        "-i",
                        mp3_path,
                        "-ac",
                        "1",
                        "-ar",
                        str(sample_rate),
                        "-sample_fmt",
                        "s16",
                        wav_path,
                    ],
                    capture_output=True,
                    text=True,
                    timeout=60,
                )
                if proc.returncode != 0:
                    return False
            return True
        except Exception:
            return False

    if uvx_exe is None:
        return False

    try:
        proc = subprocess.run(
            [uvx_exe, "--from", "av", "python", "-", json.dumps(pairs)],
            input=_AV_MP3_TO_WAV_SCRIPT,
            capture_output=True,
            text=True,
            timeout=120,
        )
        return proc.returncode == 0
    except Exception:
        return False


def _try_edge_tts_indonesian(audio_dir: Path) -> bool:
    """Synthesize spoken Indonesian neural cues via uvx edge-tts and decode to 16-bit mono PCM WAV."""
    uvx_exe = shutil.which("uvx")
    if uvx_exe is None:
        return False

    with tempfile.TemporaryDirectory(prefix="fukuda_tts_") as tmp_dir_str:
        tmp_dir = Path(tmp_dir_str)
        pairs: list[tuple[str, str, int]] = []
        for name, phrase in CUE_PHRASES_ID.items():
            mp3_path = tmp_dir / f"{name}.mp3"
            wav_tmp = tmp_dir / f"{name}.wav"
            cmd = [
                uvx_exe,
                "--from",
                "edge-tts",
                "edge-tts",
                "--voice",
                _EDGE_TTS_VOICE_ID,
            ]
            if name == "kalibrasi":
                cmd.append("--rate=+22%")
            cmd.extend(["--text", phrase, "--write-media", str(mp3_path)])
            try:
                proc = subprocess.run(
                    cmd,
                    capture_output=True,
                    text=True,
                    timeout=60,
                )
            except Exception:
                return False
            if proc.returncode != 0 or not mp3_path.exists() or mp3_path.stat().st_size == 0:
                return False
            pairs.append((str(mp3_path), str(wav_tmp), _SAMPLE_RATE_HZ))

        if not _decode_mp3_pairs_to_wav(pairs, uvx_exe):
            return False

        for name in CUE_PHRASES_ID:
            _trim_wav_silence(tmp_dir / f"{name}.wav")
            if not _is_valid_speech_wav(tmp_dir / f"{name}.wav"):
                return False

        for name in CUE_PHRASES_ID:
            src = tmp_dir / f"{name}.wav"
            dest = audio_dir / f"{name}.wav"
            staged = audio_dir / f".{name}.wav.tmp"
            shutil.copyfile(src, staged)
            staged.replace(dest)

    return all(_is_valid_speech_wav(audio_dir / f"{name}.wav") for name in CUE_PHRASES_ID)


def generate_audio_cues(audio_dir: Path, *, force: bool = False) -> str:
    """Generate all offline cue WAVs, preferring spoken Indonesian TTS over chime fallback."""
    audio_dir.mkdir(parents=True, exist_ok=True)
    if not force and all(_is_valid_speech_wav(audio_dir / f"{name}.wav") for name in CUE_PHRASES_ID):
        return "existing"
    if _try_windows_winrt_indonesian(audio_dir):
        for name in CUE_PHRASES_ID:
            _trim_wav_silence(audio_dir / f"{name}.wav")
        return "winrt_id"
    if _try_windows_sapi_indonesian(audio_dir):
        for name in CUE_PHRASES_ID:
            _trim_wav_silence(audio_dir / f"{name}.wav")
        return "sapi_id"
    if _try_edge_tts_indonesian(audio_dir):
        return "edge_tts_id"
    if not force and all(_is_valid_wav(audio_dir / f"{name}.wav") for name in CUE_PHRASES_ID):
        return "existing"
    _generate_chime_cues(audio_dir)
    return "chime"


def generate_beep_cue(audio_dir: Path, *, force: bool = False) -> Path:
    """Generate a short ~120 ms 880 Hz PCM WAV beep cue for auto-start countdown."""
    audio_dir.mkdir(parents=True, exist_ok=True)
    dest = audio_dir / "siap_beep.wav"
    if not force and _wav_stats(dest) is not None:
        return dest

    total = max(1, int(round(0.12 * _SAMPLE_RATE_HZ)))
    fade = max(1, min(total // 4, int(round(0.010 * _SAMPLE_RATE_HZ))))
    clean_samples: list[float] = []
    for i in range(total):
        t = i / _SAMPLE_RATE_HZ
        env = 1.0
        if i < fade:
            env = 0.5 * (1.0 - math.cos(math.pi * i / fade))
        elif i >= total - fade:
            rem = total - 1 - i
            env = 0.5 * (1.0 - math.cos(math.pi * rem / fade))
        clean_samples.append(0.45 * env * math.sin(2.0 * math.pi * 880.0 * t))

    staged = audio_dir / "siap_beep.wav.tmp"
    _write_pcm_wav(staged, clean_samples, sample_rate=_SAMPLE_RATE_HZ)
    staged.replace(dest)
    return dest


def generate_aruco_pdf(output_pdf: Path) -> Path:
    """Generate centered 140 mm x 140 mm DICT_4X4_50 ID 0 ArUco marker PDF with 5 cm ruler."""
    output_pdf.parent.mkdir(parents=True, exist_ok=True)

    aruco_dict = cv2.aruco.getPredefinedDictionary(cv2.aruco.DICT_4X4_50)
    marker_img = cv2.aruco.generateImageMarker(aruco_dict, 0, 1000)
    ok, png_bytes = cv2.imencode(".png", marker_img)
    if not ok:
        raise RuntimeError("Failed to encode generated ArUco marker image to PNG")

    pdf = FPDF(orientation="P", unit="mm", format="A4")
    pdf.set_auto_page_break(False)
    pdf.add_page()

    # Header
    pdf.set_font("Helvetica", style="B", size=15)
    pdf.set_xy(15.0, 11.0)
    pdf.cell(180.0, 7.5, "KARTU MARKER ArUco - FUKUDA STEPPING TEST", align="C")

    pdf.set_font("Helvetica", size=10)
    pdf.set_xy(15.0, 18.5)
    pdf.cell(
        180.0,
        5.5,
        "DICT_4X4_50 | ID: 0 | Ukuran Kotak Hitam: 140 mm x 140 mm (14,0 x 14,0 cm)",
        align="C",
    )

    # Outer quiet-zone guide (10 mm white border + 7 mm top header inside cut guide)
    marker_size_mm = 140.0
    marker_x = (210.0 - marker_size_mm) / 2.0  # 35.0 mm
    marker_y = 43.0
    quiet_margin_mm = 10.0
    top_header_mm = 7.0

    pdf.set_draw_color(170, 170, 170)
    pdf.set_line_width(0.3)
    pdf.rect(
        marker_x - quiet_margin_mm,
        marker_y - quiet_margin_mm - top_header_mm,
        marker_size_mm + 2.0 * quiet_margin_mm,
        marker_size_mm + 2.0 * quiet_margin_mm + top_header_mm,
    )

    pdf.set_text_color(15, 23, 42)
    pdf.set_font("Helvetica", style="B", size=10)
    pdf.set_xy(marker_x - quiet_margin_mm, marker_y - quiet_margin_mm - top_header_mm + 1.0)
    pdf.cell(
        marker_size_mm + 2.0 * quiet_margin_mm,
        5.5,
        "^ ATAS - TEMPEL TEGAK DI PINGGANG / PERUT ATAS ^",
        align="C",
    )

    # Exact 140 mm x 140 mm black marker centered horizontally on A4
    pdf.image(
        io.BytesIO(png_bytes.tobytes()),
        x=marker_x,
        y=marker_y,
        w=marker_size_mm,
        h=marker_size_mm,
    )

    pdf.set_text_color(70, 70, 70)
    pdf.set_font("Helvetica", size=8.5)
    pdf.set_xy(15.0, marker_y + marker_size_mm + quiet_margin_mm + 2.0)
    pdf.cell(
        180.0,
        5.0,
        "Garis abu-abu = batas potong (sisakan bingkai putih minimal 1 cm & label ATAS di bagian atas).",
        align="C",
    )

    # 5 cm (50.0 mm) verification ruler
    ruler_x = (210.0 - 50.0) / 2.0  # 80.0 mm
    ruler_y = 207.0
    pdf.set_draw_color(0, 0, 0)
    pdf.set_text_color(0, 0, 0)
    pdf.set_line_width(0.45)
    pdf.line(ruler_x, ruler_y, ruler_x + 50.0, ruler_y)

    pdf.set_font("Helvetica", size=8)
    for mm in range(0, 51, 5):
        tx = ruler_x + float(mm)
        is_cm = mm % 10 == 0
        tick_h = 4.5 if is_cm else 2.5
        pdf.set_line_width(0.4 if is_cm else 0.25)
        pdf.line(tx, ruler_y, tx, ruler_y + tick_h)
        if is_cm:
            label = f"{mm // 10} cm" if mm == 50 else f"{mm // 10}"
            pdf.set_xy(tx - 6.0, ruler_y + 5.2)
            pdf.cell(12.0, 4.0, label, align="C")

    pdf.set_font("Helvetica", style="B", size=9)
    pdf.set_xy(15.0, ruler_y + 10.5)
    pdf.cell(
        180.0,
        5.0,
        "Penggaris Verifikasi Skala (0 - 5 cm): Panjang garis di atas harus tepat 5,0 cm.",
        align="C",
    )

    # Wearing and printing instructions in Indonesian
    pdf.set_font("Helvetica", style="B", size=10)
    pdf.set_xy(20.0, 229.0)
    pdf.cell(170.0, 6.0, "Panduan Pencetakan & Pemakaian:")

    pdf.set_font("Helvetica", size=9.2)
    instructions = [
        "1. Cetak di kertas A4 (HVS/karton tipis) dengan skala 100% / Actual Size (jangan Fit to Page).",
        "2. Cek penggaris verifikasi di atas dengan penggaris fisik sebelum dipakai (wajib 5,0 cm).",
        "3. Tempelkan rata dan tegak di pinggang / perut atas (di bawah garis lengan lurus),",
        "   menghadap kamera dengan tinggi kamera sekitar 90 - 105 cm dari lantai.",
        "4. Pastikan dua lengan yang diluruskan ke depan tidak menutup kotak marker saat tes.",
        "   (Bila marker tertutup sesaat, sistem otomatis memakai fallback Pose & mencatat di laporan.)",
    ]
    y_cursor = 236.0
    for line in instructions:
        pdf.set_xy(20.0, y_cursor)
        pdf.cell(170.0, 5.2, line)
        y_cursor += 5.5

    tmp_pdf = output_pdf.with_suffix(".pdf.tmp")
    try:
        pdf.output(str(tmp_pdf))
        tmp_pdf.replace(output_pdf)
    finally:
        if tmp_pdf.exists():
            tmp_pdf.unlink()

    return output_pdf


def ensure_pose_landmarker_model(
    model_path: Path,
    url: str = POSE_LANDMARKER_URL,
) -> bool:
    """Download MediaPipe PoseLandmarker full `.task` bundle if missing locally."""
    if (
        model_path.exists()
        and model_path.is_file()
        and model_path.stat().st_size >= _MIN_MODEL_SIZE_BYTES
    ):
        return False

    model_path.parent.mkdir(parents=True, exist_ok=True)
    tmp_path = model_path.with_suffix(".task.tmp")
    request = urllib.request.Request(
        url,
        headers={"User-Agent": "FukudaFST-AssetSetup/1.0"},
    )
    try:
        with urllib.request.urlopen(request, timeout=90) as resp, tmp_path.open("wb") as out:
            while True:
                chunk = resp.read(65536)
                if not chunk:
                    break
                out.write(chunk)
        if not tmp_path.exists() or tmp_path.stat().st_size < _MIN_MODEL_SIZE_BYTES:
            raise RuntimeError(
                f"Downloaded pose landmarker model is unexpectedly small: {tmp_path}"
            )
        tmp_path.replace(model_path)
    finally:
        if tmp_path.exists():
            tmp_path.unlink()

    return True


def main(argv: list[str] | None = None) -> int:
    """Generate all offline assets required by Fukuda Stepping Test."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--force-audio",
        action="store_true",
        help="Force regenerating audio cue WAV files even if valid WAVs already exist.",
    )
    args = parser.parse_args(argv)

    cfg = load_config(REPO_ROOT)
    audio_mode = generate_audio_cues(cfg.audio_dir, force=args.force_audio)
    beep_path = generate_beep_cue(cfg.audio_dir, force=args.force_audio)
    pdf_path = generate_aruco_pdf(cfg.assets_dir / "aruco_marker_14cm.pdf")
    downloaded = ensure_pose_landmarker_model(cfg.model_path)

    print(f"Audio cues generated ({audio_mode}): {cfg.audio_dir}")
    for name in (*CUE_PHRASES_ID, "siap_beep"):
        wav_path = cfg.audio_dir / f"{name}.wav"
        stats = _wav_stats(wav_path)
        if stats is not None:
            rate, dur_s, peak, rms = stats
            print(
                f"  - {wav_path.name}: {wav_path.stat().st_size} bytes, "
                f"{rate} Hz mono 16-bit PCM, {dur_s:.2f}s (peak={peak}, rms={rms:.1f})"
            )
    print(f"Beep cue ready: {beep_path} ({beep_path.stat().st_size} bytes)")
    print(f"ArUco PDF generated: {pdf_path} ({pdf_path.stat().st_size} bytes)")
    model_status = "downloaded" if downloaded else "already present"
    print(f"Pose model ({model_status}): {cfg.model_path} ({cfg.model_path.stat().st_size} bytes)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
