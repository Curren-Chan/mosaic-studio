[CmdletBinding()]
param(
    [switch]$CleanVenv,
    [switch]$SkipBuild
)

$ErrorActionPreference = 'Stop'
$projectRoot = Split-Path -Parent $PSScriptRoot

function Find-Python311 {
    $launcher = Get-Command py.exe -ErrorAction SilentlyContinue
    if ($launcher) {
        try {
            $located = & $launcher.Source -3.11 -c "import sys; print(sys.executable)" 2>$null
            if ($LASTEXITCODE -eq 0 -and $located) {
                return [string]($located | Select-Object -Last 1)
            }
        } catch { }
    }
    if ($env:LOCALAPPDATA) {
        $cand = Join-Path $env:LOCALAPPDATA 'Programs\Python\Python311\python.exe'
        if (Test-Path -LiteralPath $cand) { return $cand }
    }
    $onPath = Get-Command python.exe -ErrorAction SilentlyContinue
    if ($onPath) { return $onPath.Source }
    throw 'Python 3.11 が見つかりませんでした。'
}

function Write-Utf8BomCopy {
    param([string]$SourcePath, [string]$DestPath)
    $text = [System.IO.File]::ReadAllText($SourcePath, [System.Text.Encoding]::UTF8)
    $utf8Bom = New-Object System.Text.UTF8Encoding($true)
    [System.IO.File]::WriteAllText($DestPath, $text, $utf8Bom)
}

Push-Location -LiteralPath $projectRoot
try {
    # 1. バージョン取得
    $initPy = Get-Content -LiteralPath (Join-Path $projectRoot 'mosaic_editor\__init__.py') -Raw -Encoding UTF8
    if ($initPy -match '__version__\s*=\s*"([^"]+)"') {
        $version = $Matches[1]
    } else {
        throw 'mosaic_editor/__init__.py から __version__ を読み取れませんでした。'
    }
    Write-Host "=== Mosaic Studio v$version リリースビルド ==="

    # 2. アニメ用モデルの存在とサイズ確認
    $modelSrc = Join-Path $projectRoot 'models\censor_detect_v1.0_s.onnx'
    $expectedModelSize = 44586353
    if (-not (Test-Path -LiteralPath $modelSrc)) {
        throw "アニメ・イラスト用モデルが見つかりません: $modelSrc`n先に 'python scripts\download_model.py' を実行してください。"
    }
    $actualModelSize = (Get-Item -LiteralPath $modelSrc).Length
    if ($actualModelSize -ne $expectedModelSize) {
        throw "モデルファイルサイズが一致しません: $actualModelSize (期待: $expectedModelSize)"
    }
    Write-Host "アニメ用モデル確認OK: $modelSrc ($actualModelSize bytes)"

    # 3. ビルド用仮想環境 (.venv-build) の準備
    $venvDir = Join-Path $projectRoot '.venv-build'
    $venvPython = Join-Path $venvDir 'Scripts\python.exe'
    $pyinstallerExe = Join-Path $venvDir 'Scripts\pyinstaller.exe'

    if ($CleanVenv -and (Test-Path -LiteralPath $venvDir)) {
        Write-Host '既存の .venv-build を削除しています...'
        Remove-Item -LiteralPath $venvDir -Recurse -Force
    }

    $needInstall = $false
    if (-not (Test-Path -LiteralPath $venvPython)) {
        $basePython = Find-Python311
        Write-Host "クリーンビルド環境を作成します (.venv-build / Python: $basePython)..."
        & $basePython -m venv $venvDir
        if ($LASTEXITCODE -ne 0) { throw 'venv の作成に失敗しました。' }
        $needInstall = $true
    } elseif (-not (Test-Path -LiteralPath $pyinstallerExe)) {
        $needInstall = $true
    } else {
        & $venvPython -c "import PySide6, numpy, cv2, onnxruntime, nudenet, PyInstaller" 2>$null
        if ($LASTEXITCODE -ne 0) { $needInstall = $true }
    }

    # 4. 最小依存関係のインストール（配布用は CPU 版 onnxruntime）
    if ($needInstall) {
        Write-Host 'ビルド用依存パッケージをインストールしています...'
        & $venvPython -m pip install --upgrade pip
        if ($LASTEXITCODE -ne 0) { throw 'pip の更新に失敗しました。' }

        & $venvPython -m pip install PySide6 numpy opencv-python onnxruntime pyinstaller
        if ($LASTEXITCODE -ne 0) { throw '主要パッケージのインストールに失敗しました。' }

        & $venvPython -m pip install --no-deps nudenet
        if ($LASTEXITCODE -ne 0) { throw 'nudenet (--no-deps) のインストールに失敗しました。' }
    } else {
        Write-Host '既存の .venv-build 依存関係を再利用します。'
    }

    # 5. PyInstaller ビルド
    $distDir = Join-Path $projectRoot 'dist\MosaicStudio'
    $specPath = Join-Path $projectRoot 'packaging\MosaicStudio.spec'
    if (-not $SkipBuild) {
        Write-Host 'PyInstaller でビルドしています...'
        & $pyinstallerExe --noconfirm --clean $specPath
        if ($LASTEXITCODE -ne 0) { throw 'PyInstaller ビルドに失敗しました。' }
    }

    $exePath = Join-Path $distDir 'MosaicStudio.exe'
    if (-not (Test-Path -LiteralPath $exePath)) {
        throw "ビルド成果物が見つかりません: $exePath"
    }

    # 6. モデル・説明書・ライセンスを配布フォルダへ配置
    $distModelsDir = Join-Path $distDir 'models'
    New-Item -ItemType Directory -Force -Path $distModelsDir | Out-Null
    Copy-Item -LiteralPath $modelSrc -Destination (Join-Path $distModelsDir 'censor_detect_v1.0_s.onnx') -Force
    Write-Utf8BomCopy -SourcePath (Join-Path $projectRoot 'docs\RELEASE_README.txt') -DestPath (Join-Path $distDir 'はじめに_使い方.txt')
    Copy-Item -LiteralPath (Join-Path $projectRoot 'LICENSE') -Destination (Join-Path $distDir 'LICENSE') -Force
    Copy-Item -LiteralPath (Join-Path $projectRoot 'THIRD_PARTY_LICENSES.txt') -Destination (Join-Path $distDir 'THIRD_PARTY_LICENSES.txt') -Force

    # 7. 実 exe スモークテスト（Qt GUI / PNG,JPG,WebP / アニメ・NudeNet 両モデル推論）
    Write-Host '配布用 exe のスモークテストを実行しています...'
    $smokeReport = Join-Path ([System.IO.Path]::GetTempPath()) ("mosaic_smoke_{0}.json" -f ([Guid]::NewGuid().ToString('N')))
    $savedSmoke = $env:MOSAIC_STUDIO_SMOKE_TEST
    $savedQt = $env:QT_QPA_PLATFORM
    try {
        $env:MOSAIC_STUDIO_SMOKE_TEST = $smokeReport
        $env:QT_QPA_PLATFORM = 'offscreen'
        $proc = Start-Process -FilePath $exePath -WorkingDirectory $distDir -Wait -PassThru
        if ($proc.ExitCode -ne 0) {
            $detail = if (Test-Path -LiteralPath $smokeReport) { Get-Content -LiteralPath $smokeReport -Raw -Encoding UTF8 } else { '(レポートなし)' }
            throw "スモークテストが異常終了しました (ExitCode=$($proc.ExitCode)):`n$detail"
        }
        if (-not (Test-Path -LiteralPath $smokeReport)) {
            throw 'スモークテストのレポートファイルが生成されませんでした。'
        }
        $reportJson = Get-Content -LiteralPath $smokeReport -Raw -Encoding UTF8 | ConvertFrom-Json
        if (-not $reportJson.ok) {
            throw "スモークテストに失敗しました:`n$(Get-Content -LiteralPath $smokeReport -Raw -Encoding UTF8)"
        }
        Write-Host "スモークテスト合格: formats=(png:$($reportJson.formats.png), jpg:$($reportJson.formats.jpg), webp:$($reportJson.formats.webp)), anime=$($reportJson.anime_detect), nudenet=$($reportJson.nudenet_detect)"
    } finally {
        $env:MOSAIC_STUDIO_SMOKE_TEST = $savedSmoke
        $env:QT_QPA_PLATFORM = $savedQt
        if (Test-Path -LiteralPath $smokeReport) {
            Remove-Item -LiteralPath $smokeReport -Force -ErrorAction SilentlyContinue
        }
    }

    # 8. 配布用 ZIP の作成
    $releaseDir = Join-Path $projectRoot 'release'
    New-Item -ItemType Directory -Force -Path $releaseDir | Out-Null
    $zipPath = Join-Path $releaseDir "MosaicStudio-v$version-win64.zip"
    if (Test-Path -LiteralPath $zipPath) {
        Remove-Item -LiteralPath $zipPath -Force
    }

    Write-Host "ZIP パッケージを作成しています: $zipPath"
    Compress-Archive -Path $distDir -DestinationPath $zipPath -CompressionLevel Optimal -Force

    $zipInfo = Get-Item -LiteralPath $zipPath
    $zipMb = [Math]::Round($zipInfo.Length / 1MB, 2)
    $zipHash = (Get-FileHash -LiteralPath $zipPath -Algorithm SHA256).Hash
    Write-Host "=== ビルド完了 ==="
    Write-Host "ZIP パス : $zipPath"
    Write-Host "サイズ   : $zipMb MB ($($zipInfo.Length) bytes)"
    Write-Host "SHA-256  : $zipHash"
} finally {
    Pop-Location
}
