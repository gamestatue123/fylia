# Removes Fylia from this Windows account. Opened from Settings > Apps, or from the Fylia folder.
param([switch]$FromTemp, [string]$AppDir = '')
$ErrorActionPreference = 'Continue'
Add-Type -AssemblyName System.Windows.Forms
if (-not $AppDir) { $AppDir = $PSScriptRoot }
if (-not $FromTemp) {
  # run from a copy, so the install folder (which holds this script) can be deleted
  $tmp = Join-Path $env:TEMP 'fylia-uninstall.ps1'
  Copy-Item $PSCommandPath $tmp -Force
  Start-Process powershell -WindowStyle Hidden -ArgumentList '-NoProfile', '-ExecutionPolicy', 'Bypass', '-File', "`"$tmp`"", '-FromTemp', '-AppDir', "`"$AppDir`""
  exit 0
}
if ([System.Windows.Forms.MessageBox]::Show('Remove Fylia from this computer?', 'Fylia', 'YesNo', 'Question') -ne 'Yes') { exit 0 }
$data = Join-Path $env:APPDATA 'Fylia'
$wipe = $false
if (Test-Path $data) {
  $wipe = ([System.Windows.Forms.MessageBox]::Show("Also delete your Fylia settings, pairing and notes?`n`nChoose No to keep them in case you install Fylia again.", 'Fylia', 'YesNo', 'Question') -eq 'Yes')
}
Get-CimInstance Win32_Process -ErrorAction SilentlyContinue | Where-Object { $_.CommandLine -match '-m fylia|fylia\.pyw' } |
  ForEach-Object { Stop-Process -Id $_.ProcessId -Force -ErrorAction SilentlyContinue }
Start-Sleep -Seconds 1
foreach ($dir in [Environment]::GetFolderPath('Programs'), [Environment]::GetFolderPath('Desktop'), [Environment]::GetFolderPath('Startup')) {
  Remove-Item (Join-Path $dir 'Fylia.lnk') -Force -ErrorAction SilentlyContinue
}
if ($AppDir -and (Test-Path (Join-Path $AppDir 'fylia.pyw'))) { Remove-Item -Recurse -Force $AppDir -ErrorAction SilentlyContinue }
if ($wipe) { Remove-Item -Recurse -Force $data -ErrorAction SilentlyContinue }
Remove-Item 'HKCU:\Software\Microsoft\Windows\CurrentVersion\Uninstall\Fylia' -Recurse -Force -ErrorAction SilentlyContinue
$rule = 'netsh advfirewall firewall delete rule name="Fylia" >nul 2>&1 ; netsh advfirewall firewall delete rule name="Fylia discovery" >nul 2>&1'
try { Start-Process powershell -Verb RunAs -Wait -WindowStyle Hidden -ArgumentList '-NoProfile', '-Command', $rule } catch { }
[void][System.Windows.Forms.MessageBox]::Show('Fylia was removed.', 'Fylia')
