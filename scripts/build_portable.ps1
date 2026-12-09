[CmdletBinding()]
param(
    [switch]$PatchOnly,
    [switch]$IncludeAssets
)

Set-StrictMode -Version Latest
$ErrorActionPreference = "Stop"

Add-Type -AssemblyName System.IO.Compression
Add-Type -AssemblyName System.IO.Compression.FileSystem

$RepoRoot = (Resolve-Path (Join-Path $PSScriptRoot "..")).Path
$AppDir = Join-Path $RepoRoot "app"
$DistDir = Join-Path $RepoRoot "dist"
$BundleDir = Join-Path $DistDir "FukudaFST"
$FullZipPath = Join-Path $DistDir "FukudaFST-Full.zip"
$PatchZipPath = Join-Path $DistDir "FukudaFST-Patch.zip"
$TemplateGuide = Join-Path $PSScriptRoot "templates\PANDUAN_PENGGUNA.txt"

function Write-Utf8NoBomFile {
    param(
        [Parameter(Mandatory = $true)][string]$Path,
        [Parameter(Mandatory = $true)][string]$Content
    )
    $parent = Split-Path -Parent $Path
    if (-not [string]::IsNullOrWhiteSpace($parent)) {
        [void][System.IO.Directory]::CreateDirectory($parent)
    }
    $normalized = ($Content -replace "`r?`n", "`r`n")
    $utf8NoBom = New-Object System.Text.UTF8Encoding($false)
    [System.IO.File]::WriteAllText($Path, $normalized, $utf8NoBom)
}

function Get-RelativePathFast {
    param(
        [Parameter(Mandatory = $true)][string]$BaseDirWithSlash,
        [Parameter(Mandatory = $true)][string]$TargetPath
    )
    if (-not $TargetPath.StartsWith($BaseDirWithSlash, [System.StringComparison]::OrdinalIgnoreCase)) {
        throw "Path '$TargetPath' is outside base directory '$BaseDirWithSlash'."
    }
    return ($TargetPath.Substring($BaseDirWithSlash.Length) -replace '\\', '/')
}

function Test-IsCachePath {
    param([Parameter(Mandatory = $true)][string]$FullPath)
    if ($FullPath.EndsWith(".pyc", [System.StringComparison]::OrdinalIgnoreCase) -or
        $FullPath.EndsWith(".pyo", [System.StringComparison]::OrdinalIgnoreCase)) {
        return $true
    }
    return ($FullPath.IndexOf("\__pycache__\", [System.StringComparison]::OrdinalIgnoreCase) -ge 0 -or
            $FullPath.IndexOf("/__pycache__/", [System.StringComparison]::OrdinalIgnoreCase) -ge 0)
}

function Invoke-UvPythonFind {
    param([string[]]$ExtraArgs = @())
    $prevPref = $ErrorActionPreference
    $ErrorActionPreference = "Continue"
    try {
        $out = & uv python find --directory $env:TEMP --no-project --resolve-links @ExtraArgs "3.12" 2>$null
        if ($LASTEXITCODE -ne 0) {
            return $null
        }
        $text = ($out | Out-String).Trim()
        if ([string]::IsNullOrWhiteSpace($text)) {
            return $null
        }
        return ($text -split "`r?`n" | Select-Object -Last 1).Trim()
    }
    finally {
        $ErrorActionPreference = $prevPref
    }
}

function Resolve-StandalonePython312 {
    $candidates = @()
    $managedExe = Invoke-UvPythonFind -ExtraArgs @("--managed-python")
    if ($null -ne $managedExe) {
        $candidates += $managedExe
    }
    $fallbackExe = Invoke-UvPythonFind
    if ($null -ne $fallbackExe) {
        $candidates += $fallbackExe
    }

    foreach ($exe in $candidates) {
        if (-not (Test-Path -LiteralPath $exe)) {
            continue
        }
        $root = Split-Path -Parent $exe
        if (Test-Path -LiteralPath (Join-Path $root "pyvenv.cfg")) {
            continue
        }
        if ((Test-Path -LiteralPath (Join-Path $root "python.exe")) -and (Test-Path -LiteralPath (Join-Path $root "pythonw.exe"))) {
            return $root
        }
    }

    throw "Could not find a standalone relocatable CPython 3.12 installation via 'uv python find'."
}

function New-ZipFromDirectory {
    param(
        [Parameter(Mandatory = $true)][string]$ZipPath,
        [Parameter(Mandatory = $true)][string]$SourceDir,
        [Parameter(Mandatory = $true)][string]$EntryPrefix,
        [string]$RequiredExtension = "",
        [string]$ExcludeRelPrefix = "",
        [string[]]$EmptyDirEntries = @(),
        [System.IO.Compression.CompressionLevel]$CompressionLevel = [System.IO.Compression.CompressionLevel]::Optimal
    )
    $parent = Split-Path -Parent $ZipPath
    if (-not [string]::IsNullOrWhiteSpace($parent)) {
        [void][System.IO.Directory]::CreateDirectory($parent)
    }
    if (Test-Path -LiteralPath $ZipPath) {
        Remove-Item -LiteralPath $ZipPath -Force
    }

    $sourceWithSlash = (Resolve-Path -LiteralPath $SourceDir).Path.TrimEnd('\', '/') + '\'
    $prefix = ($EntryPrefix -replace '\\', '/').Trim('/')
    $hasExtFilter = -not [string]::IsNullOrWhiteSpace($RequiredExtension)
    $hasExcludePrefix = -not [string]::IsNullOrWhiteSpace($ExcludeRelPrefix)
    $addedCount = 0

    $archive = [System.IO.Compression.ZipFile]::Open($ZipPath, [System.IO.Compression.ZipArchiveMode]::Create)
    try {
        foreach ($dirEntry in $EmptyDirEntries) {
            $normDir = ($dirEntry -replace '\\', '/').TrimEnd('/') + '/'
            [void]$archive.CreateEntry($normDir)
        }
        foreach ($fullPath in [System.IO.Directory]::EnumerateFiles($SourceDir, "*", [System.IO.SearchOption]::AllDirectories)) {
            if ($fullPath.EndsWith(".pyc", [System.StringComparison]::OrdinalIgnoreCase) -or
                $fullPath.EndsWith(".pyo", [System.StringComparison]::OrdinalIgnoreCase) -or
                $fullPath.IndexOf("\__pycache__\", [System.StringComparison]::OrdinalIgnoreCase) -ge 0) {
                continue
            }
            if ($hasExtFilter -and -not $fullPath.EndsWith($RequiredExtension, [System.StringComparison]::OrdinalIgnoreCase)) {
                continue
            }
            $rel = Get-RelativePathFast -BaseDirWithSlash $sourceWithSlash -TargetPath $fullPath
            if ($hasExcludePrefix -and $rel.StartsWith($ExcludeRelPrefix, [System.StringComparison]::OrdinalIgnoreCase)) {
                continue
            }
            $entryName = if ([string]::IsNullOrEmpty($prefix)) { $rel } else { "$prefix/$rel" }
            [void][System.IO.Compression.ZipFileExtensions]::CreateEntryFromFile(
                $archive,
                $fullPath,
                $entryName,
                $CompressionLevel
            )
            $addedCount++
        }
    }
    finally {
        $archive.Dispose()
    }

    return $addedCount
}

function Build-PatchArchive {
    param([switch]$WithAssets)

    $reqExt = if ($WithAssets) { "" } else { ".py" }
    $count = New-ZipFromDirectory `
        -ZipPath $PatchZipPath `
        -SourceDir $AppDir `
        -EntryPrefix "app" `
        -RequiredExtension $reqExt `
        -CompressionLevel ([System.IO.Compression.CompressionLevel]::Optimal)

    if ($count -eq 0) {
        throw "No files matched for FukudaFST-Patch.zip under '$AppDir'."
    }

    $patchSize = (Get-Item -LiteralPath $PatchZipPath).Length
    if (-not $WithAssets -and $patchSize -ge (100 * 1024)) {
        throw "FukudaFST-Patch.zip exceeded 100 KB code-only limit ($patchSize bytes)."
    }

    return $patchSize
}

function Build-FullBundle {
    $requiredAssets = @(
        (Join-Path $AppDir "assets\models\pose_landmarker_full.task"),
        (Join-Path $AppDir "assets\aruco_marker_14cm.pdf"),
        (Join-Path $AppDir "assets\audio\kalibrasi.wav"),
        (Join-Path $AppDir "assets\audio\mulai.wav"),
        (Join-Path $AppDir "assets\audio\setengah.wav"),
        (Join-Path $AppDir "assets\audio\selesai.wav"),
        (Join-Path $AppDir "assets\audio\gagal.wav"),
        (Join-Path $AppDir "assets\audio\siap_beep.wav")
    )
    foreach ($assetPath in $requiredAssets) {
        if (-not (Test-Path -LiteralPath $assetPath)) {
            throw "Missing offline asset '$assetPath'. Run 'uv run python scripts/generate_assets.py' first."
        }
    }
    if (-not (Test-Path -LiteralPath $TemplateGuide)) {
        throw "Missing user guide template: '$TemplateGuide'."
    }

    $standaloneRoot = Resolve-StandalonePython312
    Write-Host "Using standalone Python 3.12: $standaloneRoot"

    if (Test-Path -LiteralPath $BundleDir) {
        Remove-Item -LiteralPath $BundleDir -Recurse -Force
    }
    [void][System.IO.Directory]::CreateDirectory($BundleDir)

    $runtimeDir = Join-Path $BundleDir "runtime"
    Copy-Item -LiteralPath $standaloneRoot -Destination $runtimeDir -Recurse -Force

    $pyvenvCfg = Join-Path $runtimeDir "pyvenv.cfg"
    if (Test-Path -LiteralPath $pyvenvCfg) {
        Remove-Item -LiteralPath $pyvenvCfg -Force
    }
    $externallyManaged = Join-Path $runtimeDir "Lib\EXTERNALLY-MANAGED"
    if (Test-Path -LiteralPath $externallyManaged) {
        Remove-Item -LiteralPath $externallyManaged -Force
    }

    $portablePython = Join-Path $runtimeDir "python.exe"
    $portablePythonw = Join-Path $runtimeDir "pythonw.exe"
    if (-not (Test-Path -LiteralPath $portablePython) -or -not (Test-Path -LiteralPath $portablePythonw)) {
        throw "Copied runtime at '$runtimeDir' is missing python.exe or pythonw.exe."
    }

    $reqFile = [System.IO.Path]::Combine([System.IO.Path]::GetTempPath(), "fukuda_runtime_reqs_" + [System.Guid]::NewGuid().ToString("N") + ".txt")
    try {
        Push-Location $RepoRoot
        try {
            $exported = & uv export --frozen --no-dev --no-hashes --no-emit-project --no-progress
            if ($LASTEXITCODE -ne 0) {
                throw "uv export failed with exit code $LASTEXITCODE."
            }
            Write-Utf8NoBomFile -Path $reqFile -Content (($exported | Out-String))
        }
        finally {
            Pop-Location
        }

        Write-Host "Installing runtime dependencies into $runtimeDir\Lib\site-packages..."
        & uv pip install --python $portablePython --system --break-system-packages --link-mode copy --no-progress -r $reqFile
        if ($LASTEXITCODE -ne 0) {
            throw "uv pip install failed with exit code $LASTEXITCODE."
        }
    }
    finally {
        if (Test-Path -LiteralPath $reqFile) {
            Remove-Item -LiteralPath $reqFile -Force
        }
    }

    # Ensure relative root resolution works even when Python runs with -I (isolated mode).
    $pthPath = Join-Path $runtimeDir "Lib\site-packages\fukuda_root.pth"
    Write-Utf8NoBomFile -Path $pthPath -Content "..\..\..`r`n"

    # Copy application code + offline assets cleanly without __pycache__.
    $bundleAppDir = Join-Path $BundleDir "app"
    [void][System.IO.Directory]::CreateDirectory($bundleAppDir)
    $appDirWithSlash = (Resolve-Path -LiteralPath $AppDir).Path.TrimEnd('\', '/') + '\'
    foreach ($fullPath in [System.IO.Directory]::EnumerateFiles($AppDir, "*", [System.IO.SearchOption]::AllDirectories)) {
        if (Test-IsCachePath -FullPath $fullPath) {
            continue
        }
        $rel = Get-RelativePathFast -BaseDirWithSlash $appDirWithSlash -TargetPath $fullPath
        $destFile = Join-Path $bundleAppDir ($rel -replace '/', '\')
        $destParent = Split-Path -Parent $destFile
        [void][System.IO.Directory]::CreateDirectory($destParent)
        [System.IO.File]::Copy($fullPath, $destFile, $true)
    }

    # Create writable data subdirectories (empty in distribution).
    [void][System.IO.Directory]::CreateDirectory((Join-Path $BundleDir "data"))
    [void][System.IO.Directory]::CreateDirectory((Join-Path $BundleDir "data\exports"))
    [void][System.IO.Directory]::CreateDirectory((Join-Path $BundleDir "data\logs"))

    # Create non-dev launchers (UTF-8 without BOM / ASCII + CRLF for cmd.exe compatibility).
    $mulaiBatContent = @"
@echo off
setlocal
cd /d "%~dp0"
set "PYTHONPATH=%~dp0"
set "PYTHONNOUSERSITE=1"
set "PYTHONDONTWRITEBYTECODE=1"
start "" "%~dp0runtime\pythonw.exe" -m app.main
"@
    Write-Utf8NoBomFile -Path (Join-Path $BundleDir "Mulai_Fukuda_FST.bat") -Content $mulaiBatContent

    $debugBatContent = @"
@echo off
setlocal
cd /d "%~dp0"
set "PYTHONPATH=%~dp0"
set "PYTHONNOUSERSITE=1"
set "PYTHONDONTWRITEBYTECODE=1"
echo Memulai Fukuda Stepping Test dalam mode debug...
"%~dp0runtime\python.exe" -m app.main
echo.
echo Aplikasi berhenti dengan kode keluar: %ERRORLEVEL%
echo Jika terjadi error, kirim isi log di: %~dp0data\logs\app.log
pause
"@
    Write-Utf8NoBomFile -Path (Join-Path $BundleDir "Debug_Fukuda_FST.bat") -Content $debugBatContent

    $guideContent = [System.IO.File]::ReadAllText($TemplateGuide, (New-Object System.Text.UTF8Encoding($false)))
    Write-Utf8NoBomFile -Path (Join-Path $BundleDir "PANDUAN_PENGGUNA.txt") -Content $guideContent

    # Package full distribution archive with root folder FukudaFST/.
    $emptyDirs = @(
        "FukudaFST/data/",
        "FukudaFST/data/exports/",
        "FukudaFST/data/logs/"
    )
    Write-Host "Packaging $FullZipPath..."
    [void](New-ZipFromDirectory `
        -ZipPath $FullZipPath `
        -SourceDir $BundleDir `
        -EntryPrefix "FukudaFST" `
        -ExcludeRelPrefix "data/" `
        -EmptyDirEntries $emptyDirs `
        -CompressionLevel ([System.IO.Compression.CompressionLevel]::Optimal))

    return (Get-Item -LiteralPath $FullZipPath).Length
}

if ($MyInvocation.InvocationName -ne '.') {
    if (-not (Test-Path -LiteralPath (Join-Path $AppDir "main.py"))) {
        throw "Cannot locate '$AppDir\main.py'."
    }
    [void][System.IO.Directory]::CreateDirectory($DistDir)

    if (-not $PatchOnly) {
        $fullSize = Build-FullBundle
        $fullSizeMb = [math]::Round($fullSize / 1MB, 2)
        Write-Host "Built Full archive : $FullZipPath ($fullSize bytes / $fullSizeMb MB)"
    }

    $patchSize = Build-PatchArchive -WithAssets:$IncludeAssets
    $patchSizeKb = [math]::Round($patchSize / 1KB, 2)
    Write-Host "Built Patch archive: $PatchZipPath ($patchSize bytes / $patchSizeKb KB)"
}
