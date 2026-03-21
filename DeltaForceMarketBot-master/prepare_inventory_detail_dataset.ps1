param(
    [switch]$Overwrite
)

$ErrorActionPreference = "Stop"

$projectRoot = Split-Path -Parent $MyInvocation.MyCommand.Path
$datasetRoot = Join-Path $projectRoot "datasets\delta_force_inventory_detail"
$imagesRoot = Join-Path $datasetRoot "images"
$labelsRoot = Join-Path $datasetRoot "labels"
$manifestPath = Join-Path $datasetRoot "import_manifest.json"
$classesPath = Join-Path $datasetRoot "classes.txt"
$predefinedClassesPath = Join-Path $datasetRoot "predefined_classes.txt"
$sourcePath = Join-Path $projectRoot "img\inventory_screen"

$classes = @(
    "inventory_screen",
    "inventory_grid_cell",
    "inventory_item_name_region",
    "hafu_coin_icon",
    "hafu_coin_value_region"
)

New-Item -ItemType Directory -Path $datasetRoot -Force | Out-Null
New-Item -ItemType Directory -Path $imagesRoot -Force | Out-Null
New-Item -ItemType Directory -Path $labelsRoot -Force | Out-Null

Set-Content -Path $classesPath -Value ($classes -join "`n") -Encoding UTF8
Set-Content -Path $predefinedClassesPath -Value ($classes -join "`n") -Encoding UTF8

$manifest = @()
$totalImported = 0

if (Test-Path $sourcePath) {
    $files = Get-ChildItem -Path $sourcePath -File | Sort-Object Name
    foreach ($file in $files) {
        $destinationPath = Join-Path $imagesRoot $file.Name
        if ($Overwrite -or -not (Test-Path $destinationPath)) {
            Copy-Item -Path $file.FullName -Destination $destinationPath -Force
        }

        $manifest += [pscustomobject]@{
            source_folder = "img\inventory_screen"
            source_name = $file.Name
            imported_name = $file.Name
            imported_path = $destinationPath
        }
        $totalImported += 1
    }
}

$manifest | ConvertTo-Json -Depth 4 | Set-Content -Path $manifestPath -Encoding UTF8

Write-Host ""
Write-Host "Prepared inventory detail dataset root:" -ForegroundColor Green
Write-Host $datasetRoot -ForegroundColor Green
Write-Host ""
Write-Host "Imported image count: $totalImported" -ForegroundColor Green
Write-Host "Classes file: $classesPath" -ForegroundColor Green
Write-Host "Manifest: $manifestPath" -ForegroundColor Green
