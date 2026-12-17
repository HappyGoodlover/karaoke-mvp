$ErrorActionPreference = "Stop"
$root = Split-Path -Parent $PSScriptRoot
$csc = "C:\Windows\Microsoft.NET\Framework64\v4.0.30319\csc.exe"
if (-not (Test-Path $csc)) {
    throw "csc.exe (.NET Framework 4.x) not found: $csc"
}
$source = Join-Path $PSScriptRoot "KaraokeLauncher.cs"
$icon = Join-Path $root "assets\logo.ico"
$name = (-join @(0x041A, 0x0430, 0x0440, 0x0430, 0x043E, 0x043A, 0x0435 | ForEach-Object { [char]$_ })) + ".exe"
$output = Join-Path $root $name
& $csc /nologo /target:winexe /optimize+ /codepage:65001 /r:System.Windows.Forms.dll "/win32icon:$icon" "/out:$output" $source
if ($LASTEXITCODE -ne 0) {
    throw "Launcher build failed with exit code $LASTEXITCODE"
}
if (-not (Test-Path $output)) {
    throw "Launcher was not created: $output"
}
Write-Host "Built: $output"
