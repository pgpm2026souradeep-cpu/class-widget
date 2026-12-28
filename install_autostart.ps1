# Makes ClassWidget start when you log in to Windows (Startup-folder shortcut).
# Run with -Remove to undo.
param([switch]$Remove)
$exe = Join-Path $PSScriptRoot "dist\ClassWidget.exe"
$lnk = Join-Path ([Environment]::GetFolderPath("Startup")) "ClassWidget.lnk"
if ($Remove) { Remove-Item $lnk -ErrorAction SilentlyContinue; "Removed auto-start."; return }
if (-not (Test-Path $exe)) { throw "Build first: .\build.ps1" }
$s = (New-Object -ComObject WScript.Shell).CreateShortcut($lnk)
$s.TargetPath = $exe; $s.WorkingDirectory = Split-Path $exe
$s.Save(); "Auto-start enabled: $lnk"
