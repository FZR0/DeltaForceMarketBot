param(
    [switch]$InstallPyInstaller
)

$ErrorActionPreference = "Stop"

$projectRoot = Split-Path -Parent $MyInvocation.MyCommand.Path
$pythonExe = Join-Path $projectRoot ".venv\Scripts\python.exe"
$releaseRoot = Join-Path $projectRoot "release"
$packageRoot = Join-Path $releaseRoot "DeltaForceMarketBot"
$distRoot = Join-Path $projectRoot "dist"
$buildRoot = Join-Path $projectRoot "build"

if (-not (Test-Path $pythonExe)) {
    throw "Missing .venv\\Scripts\\python.exe. Create the project venv first."
}

Set-Location $projectRoot

if ($InstallPyInstaller) {
    & $pythonExe -m pip install --upgrade pyinstaller
}

& $pythonExe -m PyInstaller --version | Out-Null

foreach ($path in @($releaseRoot, $distRoot, $buildRoot)) {
    if (Test-Path $path) {
        Remove-Item -Path $path -Recurse -Force
    }
}

New-Item -ItemType Directory -Path $packageRoot | Out-Null

& $pythonExe -m PyInstaller `
    --noconfirm `
    --clean `
    --onefile `
    --windowed `
    --uac-admin `
    --name DeltaForceMarketBot `
    launcher_gui.pyw

& $pythonExe -m PyInstaller `
    --noconfirm `
    --clean `
    --onefile `
    --console `
    --uac-admin `
    --name DeltaForceMarketBotCore `
    core_entry.py

Copy-Item -Path (Join-Path $distRoot "DeltaForceMarketBot.exe") -Destination $packageRoot
Copy-Item -Path (Join-Path $distRoot "DeltaForceMarketBotCore.exe") -Destination $packageRoot
Copy-Item -Path (Join-Path $projectRoot "config") -Destination (Join-Path $packageRoot "config") -Recurse
Copy-Item -Path (Join-Path $projectRoot "img") -Destination (Join-Path $packageRoot "img") -Recurse
if (Test-Path (Join-Path $projectRoot "models")) {
    Copy-Item -Path (Join-Path $projectRoot "models") -Destination (Join-Path $packageRoot "models") -Recurse
}

$logPath = Join-Path $packageRoot "log"
New-Item -ItemType Directory -Path $logPath | Out-Null

$readmePath = Join-Path $packageRoot "EXE-README.txt"
@"
Delta Force Market Bot EXE README

1. Start Garena Delta Force first.
2. Double-click DeltaForceMarketBot.exe and allow the UAC administrator prompt.
3. Keep config and img folders next to the exe files.
4. If you want YOLO mode, place your model under models\delta_force_market_best.pt or update config\sys_info.json.
5. If the GUI reports that the game window was not found, update strict_window_title in config\sys_info.json.
"@ | Set-Content -Path $readmePath -Encoding UTF8

Write-Host ""
Write-Host "EXE package created at:" -ForegroundColor Green
Write-Host $packageRoot -ForegroundColor Green
