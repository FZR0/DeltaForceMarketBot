param()

$ErrorActionPreference = "Stop"

$projectRoot = Split-Path -Parent $MyInvocation.MyCommand.Path
$imgRoot = Join-Path $projectRoot "img"
$manifestPath = Join-Path $imgRoot "training_source_rename_manifest.json"
$imageExtensions = @(".png", ".jpg", ".jpeg", ".bmp", ".webp")

$folderMappings = @(
    @{ Folder = "market_entry"; Prefix = "market_entry" },
    @{ Folder = "market_idle"; Prefix = "market_idle" },
    @{ Folder = "market_scene"; Prefix = "market_scene" },
    @{ Folder = "inventory_full"; Prefix = "inventory_full" },
    @{ Folder = "inventory_screen"; Prefix = "inventory_screen" }
)

$manifest = @()

foreach ($mapping in $folderMappings) {
    $folderPath = Join-Path $imgRoot $mapping.Folder
    if (-not (Test-Path $folderPath)) {
        continue
    }

    $files = Get-ChildItem -Path $folderPath -File |
        Where-Object { $imageExtensions -contains $_.Extension.ToLower() } |
        Sort-Object Name

    $tempEntries = @()
    $index = 1

    foreach ($file in $files) {
        $targetName = "{0}_{1:D4}{2}" -f $mapping.Prefix, $index, $file.Extension.ToLower()
        $tempName = "__rename_tmp__{0}{1}" -f ([guid]::NewGuid().ToString("N")), $file.Extension.ToLower()
        $tempPath = Join-Path $folderPath $tempName

        Rename-Item -Path $file.FullName -NewName $tempName

        $tempEntries += [pscustomobject]@{
            folder = $mapping.Folder
            original_name = $file.Name
            temp_name = $tempName
            final_name = $targetName
            original_path = $file.FullName
            final_path = (Join-Path $folderPath $targetName)
        }
        $index += 1
    }

    foreach ($entry in $tempEntries) {
        Rename-Item -Path (Join-Path $folderPath $entry.temp_name) -NewName $entry.final_name
        $manifest += [pscustomobject]@{
            folder = $entry.folder
            original_name = $entry.original_name
            renamed_name = $entry.final_name
            final_path = $entry.final_path
        }
    }
}

$manifest | ConvertTo-Json -Depth 4 | Set-Content -Path $manifestPath -Encoding UTF8

Write-Host ""
Write-Host "Renamed training source images." -ForegroundColor Green
Write-Host "Manifest:" -ForegroundColor Green
Write-Host $manifestPath -ForegroundColor Green
