param(
    [switch]$Overwrite
)

$ErrorActionPreference = "Stop"

$projectRoot = Split-Path -Parent $MyInvocation.MyCommand.Path
$datasetRoot = Join-Path $projectRoot "datasets\delta_force_market"
$imagesRoot = Join-Path $datasetRoot "images"
$labelsRoot = Join-Path $datasetRoot "labels"
$manifestPath = Join-Path $datasetRoot "import_manifest.json"
$classesPath = Join-Path $datasetRoot "classes.txt"
$predefinedClassesPath = Join-Path $datasetRoot "predefined_classes.txt"

$sourceMappings = @(
    @{ Source = "img\market_entry"; Prefix = "market_entry"; Purpose = "Top-level market entry screenshots" },
    @{ Source = "img\market_idle"; Prefix = "market_idle"; Purpose = "Market page screenshots before the buy tab is active" },
    @{ Source = "img\market_scene"; Prefix = "market_scene"; Purpose = "General market scenes with tabs, categories, and item panels" },
    @{ Source = "img\inventory_full"; Prefix = "inventory_full"; Purpose = "Inventory full dialog screenshots" },
    @{ Source = "img\inventory_screen"; Prefix = "inventory_screen"; Purpose = "Inventory screen screenshots including weapon, equipment, and collection boxes" }
)

$classes = @(
    "market_entry",
    "market_on",
    "buy_tab",
    "ammo_menu",
    "inventory_full",
    "category_9x19mm",
    "item_name_box",
    "price_box",
    "inventory_screen"
)

New-Item -ItemType Directory -Path $datasetRoot -Force | Out-Null
New-Item -ItemType Directory -Path $imagesRoot -Force | Out-Null
New-Item -ItemType Directory -Path $labelsRoot -Force | Out-Null

Set-Content -Path $classesPath -Value ($classes -join "`n") -Encoding UTF8
Set-Content -Path $predefinedClassesPath -Value ($classes -join "`n") -Encoding UTF8

$manifest = @()
$totalImported = 0

foreach ($mapping in $sourceMappings) {
    $sourcePath = Join-Path $projectRoot $mapping.Source
    if (-not (Test-Path $sourcePath)) {
        continue
    }

    $files = Get-ChildItem -Path $sourcePath -File | Sort-Object Name
    $index = 1
    foreach ($file in $files) {
        $destinationName = "{0}_{1:D4}{2}" -f $mapping.Prefix, $index, $file.Extension.ToLower()
        $destinationPath = Join-Path $imagesRoot $destinationName

        if ($Overwrite -or -not (Test-Path $destinationPath)) {
            Copy-Item -Path $file.FullName -Destination $destinationPath -Force
        }

        $manifest += [pscustomobject]@{
            source_folder = $mapping.Source
            purpose = $mapping.Purpose
            source_name = $file.Name
            imported_name = $destinationName
            imported_path = $destinationPath
        }

        $index += 1
        $totalImported += 1
    }
}

$manifest | ConvertTo-Json -Depth 4 | Set-Content -Path $manifestPath -Encoding UTF8

Write-Host ""
Write-Host "Prepared YOLO dataset root:" -ForegroundColor Green
Write-Host $datasetRoot -ForegroundColor Green
Write-Host ""
Write-Host "Imported image count: $totalImported" -ForegroundColor Green
Write-Host "Classes file: $classesPath" -ForegroundColor Green
Write-Host "Manifest: $manifestPath" -ForegroundColor Green
