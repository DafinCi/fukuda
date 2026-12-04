"""Generate offline Indonesian audio cues, 14 cm ArUco marker PDF, and fetch MediaPipe model."""

from __future__ import annotations

import base64
import io
import math
from pathlib import Path
import struct
import subprocess
import sys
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

CUE_PHRASES_ID: dict[str, str] = {
    "kalibrasi": "Berdiri tegak, luruskan tangan ke depan, tahan tiga detik.",
    "mulai": "Tutup mata. Tiga, dua, satu, mulai!",
    "setengah": "Setengah jalan, dua puluh lima langkah.",
    "selesai": "Selesai! Berhenti dan buka mata.",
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


def _is_valid_wav(path: Path) -> bool:
    if not path.exists() or not path.is_file() or path.stat().st_size == 0:
        return False
    try:
        with wave.open(str(path), "rb") as wf:
            return wf.getnframes() > 0 and wf.getsampwidth() in (1, 2, 4)
    except Exception:
        return False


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

    return all(_is_valid_wav(audio_dir / f"{name}.wav") for name in CUE_PHRASES_ID)


def generate_audio_cues(audio_dir: Path) -> str:
    """Generate all 4 offline cue WAVs, preferring Indonesian SAPI with chime fallback."""
    audio_dir.mkdir(parents=True, exist_ok=True)
    if _try_windows_sapi_indonesian(audio_dir):
        return "sapi_id"
    _generate_chime_cues(audio_dir)
    return "chime"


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
    pdf.set_xy(15.0, 14.0)
    pdf.cell(180.0, 8.0, "KARTU MARKER ArUco - FUKUDA STEPPING TEST", align="C")

    pdf.set_font("Helvetica", size=10)
    pdf.set_xy(15.0, 22.0)
    pdf.cell(
        180.0,
        6.0,
        "DICT_4X4_50 | ID: 0 | Ukuran Kotak Hitam: 140 mm x 140 mm (14,0 x 14,0 cm)",
        align="C",
    )

    # Outer quiet-zone guide (10 mm white border around the 140 mm x 140 mm marker)
    marker_size_mm = 140.0
    marker_x = (210.0 - marker_size_mm) / 2.0  # 35.0 mm
    marker_y = 38.0
    quiet_margin_mm = 10.0

    pdf.set_draw_color(170, 170, 170)
    pdf.set_line_width(0.3)
    pdf.rect(
        marker_x - quiet_margin_mm,
        marker_y - quiet_margin_mm,
        marker_size_mm + 2.0 * quiet_margin_mm,
        marker_size_mm + 2.0 * quiet_margin_mm,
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
        "Garis abu-abu = batas potong (sisakan bingkai putih minimal 1 cm di sekeliling kotak hitam).",
        align="C",
    )

    # 5 cm (50.0 mm) verification ruler
    ruler_x = (210.0 - 50.0) / 2.0  # 80.0 mm
    ruler_y = 205.0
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
    pdf.set_xy(20.0, 227.0)
    pdf.cell(170.0, 6.0, "Panduan Pencetakan & Pemakaian:")

    pdf.set_font("Helvetica", size=9.5)
    instructions = [
        "1. Cetak di kertas A4 (HVS/karton tipis) dengan skala 100% / Actual Size (jangan Fit to Page).",
        "2. Cek penggaris verifikasi di atas dengan penggaris fisik sebelum dipakai (wajib 5,0 cm).",
        "3. Tempelkan rata dan tegak di dada atau pinggang depan peserta menghadap langsung ke kamera.",
        "4. Pastikan dua lengan yang diluruskan ke depan tidak menutup seluruh kotak marker saat tes.",
        "   (Bila marker tertutup sesaat, sistem otomatis memakai fallback Pose & mencatat di laporan.)",
    ]
    y_cursor = 234.0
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


def main() -> int:
    """Generate all offline assets required by Fukuda Stepping Test."""
    cfg = load_config(REPO_ROOT)
    audio_mode = generate_audio_cues(cfg.audio_dir)
    pdf_path = generate_aruco_pdf(cfg.assets_dir / "aruco_marker_14cm.pdf")
    downloaded = ensure_pose_landmarker_model(cfg.model_path)

    print(f"Audio cues generated ({audio_mode}): {cfg.audio_dir}")
    print(f"ArUco PDF generated: {pdf_path} ({pdf_path.stat().st_size} bytes)")
    model_status = "downloaded" if downloaded else "already present"
    print(f"Pose model ({model_status}): {cfg.model_path} ({cfg.model_path.stat().st_size} bytes)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
