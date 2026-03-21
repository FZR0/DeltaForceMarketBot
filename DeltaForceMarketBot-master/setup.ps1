$ErrorActionPreference = "Stop"

Set-Location $PSScriptRoot

$requirements = Join-Path $PSScriptRoot "requirements.txt"
$venvPython = Join-Path $PSScriptRoot ".venv\Scripts\python.exe"
$pythonVersion = $null
$pythonExe = $null
$preferredVersions = @("3.13", "3.12")

if (-not (Test-Path $requirements)) {
    Write-Error "requirements.txt not found. Open the inner project folder first: $PSScriptRoot"
}

try {
    $launcherEntries = & py -0p 2>$null
}
catch {
    $launcherEntries = @()
}

foreach ($candidate in $preferredVersions) {
    $match = $launcherEntries | Select-String "^\s*-V:$candidate(?:\s+\*)?\s+(?<path>.+python\.exe)\s*$" | Select-Object -First 1
    if ($match) {
        $pythonVersion = $candidate
        $pythonExe = $match.Matches[0].Groups["path"].Value.Trim()
        break
    }
}

if (-not $pythonExe) {
    foreach ($candidate in $preferredVersions) {
        $candidateExe = Join-Path $env:LOCALAPPDATA "Programs\Python\Python$($candidate.Replace('.', ''))\python.exe"
        if (Test-Path $candidateExe) {
            $pythonVersion = $candidate
            $pythonExe = $candidateExe
            break
        }
    }
}

if (-not $pythonExe) {
    Write-Host "Python 3.12 or 3.13 is not installed." -ForegroundColor Yellow
    Write-Host "Install Python 3.13 x64 first, and enable 'Add Python to PATH' during installation." -ForegroundColor Yellow
    Write-Host "Download: https://www.python.org/downloads/windows/" -ForegroundColor Yellow
    exit 1
}

if (-not (Test-Path $venvPython)) {
    Write-Host "Creating .venv with Python $pythonVersion..."
    & $pythonExe -m venv .venv
}

Write-Host "Upgrading pip..."
& $venvPython -m pip install --upgrade pip

Write-Host "Installing project dependencies..."
& $venvPython -m pip install -r $requirements

Write-Host ""
Write-Host "Setup complete." -ForegroundColor Green
Write-Host "Next steps:" -ForegroundColor Green
Write-Host "1. In VS Code, open this folder:"
Write-Host "   $PSScriptRoot"
Write-Host "2. Select interpreter: .venv\Scripts\python.exe"
Write-Host "3. Install Tesseract OCR if needed."
