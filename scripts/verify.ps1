[CmdletBinding()]
param(
    [string]$Python,
    [string[]]$TestPath = @('tests')
)

$ErrorActionPreference = 'Stop'
$projectRoot = Split-Path -Parent $PSScriptRoot
$candidates = [System.Collections.Generic.List[string]]::new()
if ($Python) {
    $candidates.Add($Python)
} else {
    $candidates.Add((Join-Path $projectRoot '.venv\Scripts\python.exe'))
    $launcher = Get-Command py.exe -ErrorAction SilentlyContinue
    if ($launcher) {
        try {
            $located = & $launcher.Source -3.11 -c 'import sys; print(sys.executable)' 2>$null
            if ($LASTEXITCODE -eq 0 -and $located) { $candidates.Add([string]($located | Select-Object -Last 1)) }
        } catch { }
    }
    if ($env:LOCALAPPDATA) {
        $candidates.Add((Join-Path $env:LOCALAPPDATA 'Programs\Python\Python311\python.exe'))
    }
    $onPath = Get-Command python.exe -ErrorAction SilentlyContinue
    if ($onPath) { $candidates.Add($onPath.Source) }
}

$selected = $null
$probe = "import sys,importlib.util; names=['pytest','pytestqt','PySide6','cv2','numpy','PIL']; missing=[n for n in names if importlib.util.find_spec(n) is None]; print('Missing: ' + ', '.join(missing) if missing else 'Dependencies available'); sys.exit(bool(missing))"
foreach ($candidate in ($candidates | Select-Object -Unique)) {
    $command = Get-Command $candidate -CommandType Application -ErrorAction SilentlyContinue
    if (-not $command) { continue }
    $probeResult = & $command.Source -c $probe 2>&1
    if ($LASTEXITCODE -eq 0) { $selected = $command.Source; break }
    Write-Warning "$candidate : $probeResult"
}
if (-not $selected) {
    Write-Error '必要な依存関係を持つPythonがありません。既存環境を -Python で指定してください。自動インストールは行っていません。' -ErrorAction Continue
    exit 2
}

$savedQt = $env:QT_QPA_PLATFORM
$savedBytecode = $env:PYTHONDONTWRITEBYTECODE
$exitCode = 1
Push-Location -LiteralPath $projectRoot
try {
    $env:QT_QPA_PLATFORM = 'offscreen'
    $env:PYTHONDONTWRITEBYTECODE = '1'
    Write-Host "Python: $selected"
    & $selected -m pytest -q -p no:cacheprovider @TestPath
    $exitCode = $LASTEXITCODE
} finally {
    $env:QT_QPA_PLATFORM = $savedQt
    $env:PYTHONDONTWRITEBYTECODE = $savedBytecode
    Pop-Location
}
exit $exitCode
