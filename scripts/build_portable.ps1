param(
    [switch]$SkipTests,
    [switch]$Zip
)

$ErrorActionPreference = "Stop"
$root = Split-Path -Parent $PSScriptRoot
Set-Location -LiteralPath $root

$python = Join-Path $root ".venv\Scripts\python.exe"
if (-not (Test-Path -LiteralPath $python)) {
    throw "Missing .venv. Run uv venv and uv pip install -e '.[dev]' first."
}

if (-not $SkipTests) {
    & $python -m pytest -q
    if ($LASTEXITCODE -ne 0) {
        throw "Tests failed; refusing to build."
    }
}

$dist = Join-Path $root "dist\LocalInterpreter"
if (Test-Path -LiteralPath $dist) {
    $resolved = (Resolve-Path -LiteralPath $dist).Path
    $distRoot = (Join-Path $root "dist") + [IO.Path]::DirectorySeparatorChar
    if (-not $resolved.StartsWith($distRoot, [StringComparison]::OrdinalIgnoreCase)) {
        throw "Refusing to remove unexpected path: $resolved"
    }
    Remove-Item -LiteralPath $resolved -Recurse -Force
}

& $python -m PyInstaller `
    --noconfirm `
    --clean `
    --windowed `
    --onedir `
    --name LocalInterpreter `
    --distpath (Join-Path $root "dist") `
    --workpath (Join-Path $root "work\pyinstaller") `
    --specpath (Join-Path $root "work\spec") `
    --paths (Join-Path $root "src") `
    --hidden-import soundcard.mediafoundation `
    --hidden-import faster_whisper.assets `
    --hidden-import transformers.models.nllb `
    --hidden-import transformers.models.nllb.tokenization_nllb `
    --collect-data faster_whisper `
    --collect-binaries ctranslate2 `
    --collect-binaries onnxruntime `
    --collect-binaries tokenizers `
    --collect-binaries sentencepiece `
    --exclude-module pytest `
    --exclude-module _pytest `
    --exclude-module py `
    (Join-Path $root "src\translate_app\__main__.py")
if ($LASTEXITCODE -ne 0) {
    throw "PyInstaller failed."
}

Copy-Item -LiteralPath (Join-Path $root "config.example.json") -Destination $dist -Force
Copy-Item -LiteralPath (Join-Path $root "README.md") -Destination $dist -Force

$models = Join-Path $dist "models"
New-Item -ItemType Directory -Path $models -Force | Out-Null
Copy-Item -LiteralPath (Join-Path $root "models\faster-whisper-small.en") -Destination $models -Recurse -Force
Copy-Item -LiteralPath (Join-Path $root "models\nllb-200-distilled-600M-ct2-int8") -Destination $models -Recurse -Force

$size = (Get-ChildItem -LiteralPath $dist -Recurse -File | Measure-Object Length -Sum).Sum
Write-Host ("Portable build: {0} ({1:N1} MiB)" -f $dist, ($size / 1MB))

if ($Zip) {
    $outputs = Join-Path $root "outputs"
    New-Item -ItemType Directory -Path $outputs -Force | Out-Null
    $zip = Join-Path $outputs "LocalInterpreter-portable.zip"
    if (Test-Path -LiteralPath $zip) {
        Remove-Item -LiteralPath $zip -Force
    }
    Compress-Archive -Path (Join-Path $dist "*") -DestinationPath $zip -CompressionLevel Fastest
    Write-Host "Archive: $zip"
}
