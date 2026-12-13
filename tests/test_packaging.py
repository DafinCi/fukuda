import os
import subprocess
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def test_patch_zip_is_under_150kb_and_excludes_data_and_heavy_assets():
    patch_zip = ROOT / "dist" / "FukudaFST-Patch.zip"
    assert patch_zip.exists(), "Run scripts/build_portable.ps1 first"
    assert patch_zip.stat().st_size < 150 * 1024
    with zipfile.ZipFile(patch_zip) as zf:
        names = zf.namelist()
        assert any(n.endswith("app/main.py") for n in names)
        assert "app/data/database.py" in names
        assert "app/data/settings_store.py" in names
        assert all(n.startswith("app/") for n in names)
        assert not any(
            n.startswith(("data/", "FukudaFST/data/", "runtime/", "FukudaFST/runtime/"))
            for n in names
        )
        assert not any(n.endswith((".db", ".log", ".csv", ".xlsx")) for n in names)
        assert not any(n.endswith(".task") or n.endswith(".wav") for n in names)
        assert not any("__pycache__" in n or n.endswith(".pyc") for n in names)


def test_portable_runtime_imports_all_phase1_and_phase2_deps_isolated(tmp_path: Path):
    runtime_dir = ROOT / "dist" / "FukudaFST" / "runtime"
    portable_python = runtime_dir / "python.exe"
    portable_pythonw = runtime_dir / "pythonw.exe"
    assert portable_python.exists()
    assert portable_pythonw.exists()
    assert not (runtime_dir / "pyvenv.cfg").exists()

    cmd = [
        str(portable_python),
        "-I",
        "-c",
        (
            "import PySide6, cv2, mediapipe, numpy, openpyxl, bleak, serial, app.main; "
            "print(PySide6.__file__); print(app.main.__file__); print('OK')"
        ),
    ]
    system_root = os.environ.get("SYSTEMROOT", r"C:\Windows")
    env = {
        "SYSTEMROOT": system_root,
        "PATH": f"{system_root}\\System32;{system_root}",
        "PYTHONPATH": str(ROOT / "dist" / "FukudaFST"),
        "TEMP": str(tmp_path),
        "TMP": str(tmp_path),
        "MPLCONFIGDIR": str(tmp_path / "mpl"),
    }
    res = subprocess.run(cmd, capture_output=True, text=True, env=env, timeout=30)
    assert res.returncode == 0, res.stderr
    assert "OK" in res.stdout
    lines = [line.strip() for line in res.stdout.splitlines() if line.strip()]
    assert Path(lines[0]).resolve().is_relative_to(runtime_dir.resolve())
    assert Path(lines[1]).resolve() == (ROOT / "dist" / "FukudaFST" / "app" / "main.py").resolve()


def test_patch_extract_preserves_data_and_models_and_launchers_use_relative_paths(
    tmp_path: Path,
):
    bundle_dir = ROOT / "dist" / "FukudaFST"
    full_zip = ROOT / "dist" / "FukudaFST-Full.zip"
    patch_zip = ROOT / "dist" / "FukudaFST-Patch.zip"
    assert full_zip.exists(), "Run scripts/build_portable.ps1 first"
    assert patch_zip.exists(), "Run scripts/build_portable.ps1 first"

    with zipfile.ZipFile(full_zip) as zf:
        full_names = zf.namelist()
        assert "FukudaFST/Mulai_Fukuda_FST.bat" in full_names
        assert "FukudaFST/Debug_Fukuda_FST.bat" in full_names
        assert "FukudaFST/PANDUAN_PENGGUNA.txt" in full_names
        assert "FukudaFST/app/main.py" in full_names
        assert "FukudaFST/app/data/settings_store.py" in full_names
        assert "FukudaFST/app/assets/models/pose_landmarker_full.task" in full_names
        assert "FukudaFST/app/assets/aruco_marker_14cm.pdf" in full_names
        assert "FukudaFST/app/assets/audio/gagal.wav" in full_names
        assert "FukudaFST/app/assets/audio/siap_beep.wav" in full_names
        assert "FukudaFST/runtime/pythonw.exe" in full_names
        assert "FukudaFST/data/exports/" in full_names
        assert "FukudaFST/data/logs/" in full_names
        assert not any(n.endswith("pyvenv.cfg") for n in full_names)
        assert not any(n.endswith("fukuda.db") for n in full_names)

    mock_install = tmp_path / "FukudaFST"
    (mock_install / "data" / "exports").mkdir(parents=True)
    (mock_install / "app" / "assets" / "models").mkdir(parents=True)
    (mock_install / "app" / "assets" / "audio").mkdir(parents=True)

    db_file = mock_install / "data" / "fukuda.db"
    export_file = mock_install / "data" / "exports" / "old.csv"
    model_file = mock_install / "app" / "assets" / "models" / "pose_landmarker_full.task"
    audio_file = mock_install / "app" / "assets" / "audio" / "mulai.wav"
    main_file = mock_install / "app" / "main.py"

    db_file.write_bytes(b"existing-sqlite-bytes")
    export_file.write_text("nim\n", encoding="utf-8")
    model_file.write_bytes(b"existing-task-model")
    audio_file.write_bytes(b"custom-indonesian-voice")
    main_file.write_text("# stale version\n", encoding="utf-8")

    with zipfile.ZipFile(patch_zip) as zf:
        zf.extractall(mock_install)

    assert db_file.read_bytes() == b"existing-sqlite-bytes"
    assert export_file.read_text(encoding="utf-8") == "nim\n"
    assert model_file.read_bytes() == b"existing-task-model"
    assert audio_file.read_bytes() == b"custom-indonesian-voice"
    assert main_file.read_text(encoding="utf-8") == (ROOT / "app" / "main.py").read_text(
        encoding="utf-8"
    )

    mulai_bat = bundle_dir / "Mulai_Fukuda_FST.bat"
    debug_bat = bundle_dir / "Debug_Fukuda_FST.bat"
    guide_txt = bundle_dir / "PANDUAN_PENGGUNA.txt"
    assert mulai_bat.exists()
    assert debug_bat.exists()
    assert guide_txt.exists()

    assert not mulai_bat.read_bytes().startswith(b"\xef\xbb\xbf")
    assert not debug_bat.read_bytes().startswith(b"\xef\xbb\xbf")

    mulai_text = mulai_bat.read_text(encoding="utf-8")
    assert "PYTHONPATH=%~dp0" in mulai_text
    assert "PYTHONNOUSERSITE=1" in mulai_text
    assert "PYTHONDONTWRITEBYTECODE=1" in mulai_text
    assert r"runtime\pythonw.exe" in mulai_text
    assert "-m app.main" in mulai_text
    assert str(ROOT) not in mulai_text

    debug_text = debug_bat.read_text(encoding="utf-8")
    assert "PYTHONPATH=%~dp0" in debug_text
    assert "PYTHONNOUSERSITE=1" in debug_text
    assert "PYTHONDONTWRITEBYTECODE=1" in debug_text
    assert r"runtime\python.exe" in debug_text
    assert "-m app.main" in debug_text
    assert "pause" in debug_text.lower()

    guide_text = guide_txt.read_text(encoding="utf-8")
    assert "FukudaFST-Full.zip" in guide_text
    assert "FukudaFST-Patch.zip" in guide_text
    assert "aruco_marker_14cm.pdf" in guide_text
    assert "Debug_Fukuda_FST.bat" in guide_text
    assert r"data\logs\app.log" in guide_text
    assert r"app\assets\audio\*.wav" in guide_text


def test_resolve_standalone_python_falls_back_when_managed_lookup_writes_stderr(
    tmp_path: Path,
):
    fallback_py = tmp_path / "standalone_py312"
    fallback_py.mkdir()
    (fallback_py / "python.exe").write_bytes(b"")
    (fallback_py / "pythonw.exe").write_bytes(b"")

    mock_bin = tmp_path / "mock_bin"
    mock_bin.mkdir()
    mock_uv = mock_bin / "uv.cmd"
    mock_uv.write_text(
        "@echo off\r\n"
        "echo %* | findstr /C:\"--managed-python\" >nul\r\n"
        "if %errorlevel%==0 (\r\n"
        "  >&2 echo error: No managed Python found for 3.12\r\n"
        "  exit /b 2\r\n"
        ")\r\n"
        f"echo {fallback_py / 'python.exe'}\r\n"
        "exit /b 0\r\n",
        encoding="ascii",
    )

    script_path = ROOT / "scripts" / "build_portable.ps1"
    env = os.environ.copy()
    env["PATH"] = f"{mock_bin};{env.get('PATH', '')}"

    res = subprocess.run(
        [
            "powershell",
            "-NoProfile",
            "-ExecutionPolicy",
            "Bypass",
            "-Command",
            f". '{script_path}'; $resolved = Resolve-StandalonePython312; Write-Output $resolved",
        ],
        capture_output=True,
        text=True,
        env=env,
        timeout=30,
    )
    assert res.returncode == 0, res.stderr
    assert res.stdout.strip().splitlines()[-1] == str(fallback_py)

    # Also verify custom throw is reached cleanly when both lookups fail with stderr.
    mock_uv.write_text(
        "@echo off\r\n"
        ">&2 echo error: No Python found for 3.12\r\n"
        "exit /b 2\r\n",
        encoding="ascii",
    )
    res_fail = subprocess.run(
        [
            "powershell",
            "-NoProfile",
            "-ExecutionPolicy",
            "Bypass",
            "-Command",
            f". '{script_path}'; Resolve-StandalonePython312",
        ],
        capture_output=True,
        text=True,
        env=env,
        timeout=30,
    )
    assert res_fail.returncode != 0
    assert "Could not find a standalone relocatable CPython 3.12 installation" in res_fail.stderr
    assert "NativeCommandError" not in res_fail.stderr
