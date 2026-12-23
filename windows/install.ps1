# Installs Fylia for the current Windows user. Run it by double-clicking Install-Fylia.cmd in the unzipped Fylia folder.
# Not run on a real Windows PC by its author yet: please report anything odd to harsh@benzenestudio.com.
$ErrorActionPreference = 'Continue'
$root = Split-Path -Parent $PSScriptRoot
$src = Join-Path $root 'desktop'
if (-not (Test-Path (Join-Path $src 'fylia'))) { Write-Host "Run Install-Fylia.cmd from the unzipped Fylia folder."; Read-Host "Press Enter"; exit 1 }

function Find-Python {
  foreach ($c in 'pythonw.exe', 'python.exe') {
    $g = Get-Command $c -ErrorAction SilentlyContinue
    if ($g -and $g.Source -notmatch 'WindowsApps') { return $g.Source }   # skip the Store stub that only opens the Store
  }
  foreach ($dir in Get-ChildItem "$env:LOCALAPPDATA\Programs\Python" -Directory -ErrorAction SilentlyContinue | Sort-Object Name -Descending) {
    $p = Join-Path $dir.FullName 'python.exe'; if (Test-Path $p) { return $p }
  }
  return $null
}

$python = Find-Python
if (-not $python) {
  Write-Host "Python was not found. Installing it with winget (about 1 minute)..."
  winget install --id Python.Python.3.12 -e --silent --accept-package-agreements --accept-source-agreements | Out-Null
  $python = Find-Python
}
if (-not $python) {
  Write-Host "Could not install Python automatically. Install it from https://www.python.org/downloads/ (tick 'Add to PATH'), then run this again."
  Read-Host "Press Enter"; exit 1
}
$pyexe = Join-Path (Split-Path $python) 'python.exe'
$pyw = Join-Path (Split-Path $python) 'pythonw.exe'
if (-not (Test-Path $pyw)) { $pyw = $pyexe }

Write-Host "Installing components..."
foreach ($pkg in 'cryptography', 'pillow') {
  & $pyexe -m pip install --user --quiet --disable-pip-version-check $pkg 2>$null
  if ($LASTEXITCODE -eq 0) { Write-Host "  + $pkg" } else { Write-Host "  - $pkg (skipped; Fylia still works, some features may need it)" }
}

$app = Join-Path $env:APPDATA 'Fylia\app'
# stop an older Fylia that is still running
Get-CimInstance Win32_Process -ErrorAction SilentlyContinue | Where-Object { $_.CommandLine -match '-m fylia' } | ForEach-Object { Stop-Process -Id $_.ProcessId -Force -ErrorAction SilentlyContinue }
Start-Sleep -Seconds 1
New-Item -ItemType Directory -Force $app | Out-Null
Remove-Item -Recurse -Force (Join-Path $app 'fylia') -ErrorAction SilentlyContinue
Copy-Item -Recurse (Join-Path $src 'fylia') $app
foreach ($f in 'icon.svg', 'icon.png', 'icon.ico') { Copy-Item (Join-Path $src $f) $app -ErrorAction SilentlyContinue }
Get-ChildItem $app -Recurse -Directory -Filter __pycache__ | Remove-Item -Recurse -Force -ErrorAction SilentlyContinue
foreach ($apk in 'Fylia.apk', 'android\out\Fylia.apk') {
  $p = Join-Path $root $apk
  if (Test-Path $p) { Copy-Item $p (Join-Path $app 'Fylia.apk'); break }
}

$sh = New-Object -ComObject WScript.Shell
# PYTHONPATH is set through a tiny launcher so the shortcut needs no console
$cmd = Join-Path $app 'fylia.pyw'
Set-Content -Path $cmd -Value "import sys, os`nsys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))`nfrom fylia.__main__ import main`nmain()" -Encoding ASCII
function Shortcut2($path, $arguments) {
  $l = $sh.CreateShortcut($path)
  $l.TargetPath = $pyw; $l.Arguments = "`"$cmd`" $arguments"; $l.WorkingDirectory = $app
  $l.IconLocation = (Join-Path $app 'icon.ico'); $l.Description = 'Fylia by Benzene Studios'; $l.Save()
}
Shortcut2 (Join-Path ([Environment]::GetFolderPath('Programs')) 'Fylia.lnk') ''
Shortcut2 (Join-Path ([Environment]::GetFolderPath('Startup')) 'Fylia.lnk') '--background'
Shortcut2 (Join-Path ([Environment]::GetFolderPath('Desktop')) 'Fylia.lnk') ''

# One-drag sending: a folder whose contents go to the phone, pinned in Explorer's Quick access
$send = Join-Path $HOME 'Fylia Send'
New-Item -ItemType Directory -Force $send | Out-Null
try { $sh2 = New-Object -ComObject Shell.Application; $sh2.Namespace($send).Self.InvokeVerb('pintohome') } catch { }

# Let the phone reach this PC on home networks (needs one admin approval; skipped if declined)
$rule = "netsh advfirewall firewall add rule name=`"Fylia`" dir=in action=allow protocol=TCP localport=47801,47803 profile=private ; netsh advfirewall firewall add rule name=`"Fylia discovery`" dir=in action=allow protocol=UDP localport=47802 profile=private"
try { Start-Process powershell -Verb RunAs -Wait -WindowStyle Hidden -ArgumentList '-NoProfile', '-Command', $rule } catch { Write-Host "Skipped the firewall step. Allow Fylia on Private networks if Windows asks." }

Write-Host ""
Write-Host "Installed. Fylia is in your Start menu and on your desktop."
Start-Process $pyw -ArgumentList "`"$cmd`""
