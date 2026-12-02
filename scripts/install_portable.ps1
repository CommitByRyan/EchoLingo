param(
    [string]$Source = "",
    [string]$InstallDir = "$env:LOCALAPPDATA\Programs\LocalInterpreter",
    [switch]$NoDesktopShortcut
)

$ErrorActionPreference = "Stop"
$root = Split-Path -Parent $PSScriptRoot
if (-not $Source) {
    $Source = Join-Path $root "dist\LocalInterpreter"
}
$Source = (Resolve-Path -LiteralPath $Source).Path
$exeName = "LocalInterpreter.exe"
if (-not (Test-Path -LiteralPath (Join-Path $Source $exeName))) {
    throw "Portable build not found: $Source"
}

New-Item -ItemType Directory -Path $InstallDir -Force | Out-Null
$InstallDir = (Resolve-Path -LiteralPath $InstallDir).Path
$parent = Split-Path -Parent $InstallDir
if (-not $InstallDir.StartsWith($parent, [StringComparison]::OrdinalIgnoreCase)) {
    throw "Unexpected install path: $InstallDir"
}

Copy-Item -Path (Join-Path $Source "*") -Destination $InstallDir -Recurse -Force
$exe = Join-Path $InstallDir $exeName

if (-not $NoDesktopShortcut) {
    $desktop = [Environment]::GetFolderPath("Desktop")
    $shortcutPath = Join-Path $desktop "Local Interpreter.lnk"
    $shell = New-Object -ComObject WScript.Shell
    $shortcut = $shell.CreateShortcut($shortcutPath)
    $shortcut.TargetPath = $exe
    $shortcut.WorkingDirectory = $InstallDir
    $shortcut.Description = "Local offline English-to-Chinese lecture subtitles"
    $shortcut.Save()
    Write-Host "Desktop shortcut: $shortcutPath"
}

Write-Host "Installed: $exe"
