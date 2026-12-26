# Fylia Setup wizard for Windows (Windows PowerShell 5.1 or newer, nothing else to install first).
# Start it by double-clicking Install-Fylia.cmd in the unzipped Fylia folder.
#   -Silent        no window: install with the defaults (for scripts)
#   -Dir <folder>  install somewhere else
# Exit code 2 means the window could not be shown; Install-Fylia.cmd then falls back to the plain installer.
param([switch]$Silent, [string]$Dir = '')
$ErrorActionPreference = 'Stop'
$script:Root = Split-Path -Parent $PSScriptRoot
$script:Src = Join-Path $script:Root 'desktop'
if (-not (Test-Path (Join-Path $script:Src 'fylia'))) {
  if (-not $Silent) { try { Add-Type -AssemblyName System.Windows.Forms; [void][System.Windows.Forms.MessageBox]::Show("Run Install-Fylia.cmd from the unzipped Fylia folder.", "Fylia Setup") } catch { } }
  exit 1
}
$script:Version = '0.15.0'
try { $m = Select-String -Path (Join-Path $script:Src 'fylia\__init__.py') -Pattern '__version__\s*=\s*"([^"]+)"'; if ($m) { $script:Version = $m.Matches[0].Groups[1].Value } } catch { }
if (-not $Dir) { $Dir = Join-Path $env:LOCALAPPDATA 'Programs\Fylia' }
$script:ui = -not $Silent
$script:LogText = ''

# ---------------------------------------------------------------- the work (shared by the window and -Silent)
function Pump { if ($script:ui) { [System.Windows.Forms.Application]::DoEvents() } }
function Say($t) {
  $script:LogText += "$t`r`n"
  if ($script:ui) { $script:logBox.AppendText("$t`r`n") } else { Write-Host $t }
  Pump
}
function Prog($pct, $label) {
  if ($script:ui) { $script:bar.Value = [Math]::Min(100, [int]$pct); $script:stepLabel.Text = $label }
  Pump
}
function Run-Proc($file, $argList) {
  $p = Start-Process -FilePath $file -ArgumentList $argList -WindowStyle Hidden -PassThru
  $null = $p.Handle                      # keeps the exit code readable after the process ends
  while (-not $p.HasExited) { Pump; Start-Sleep -Milliseconds 100 }
  return $p.ExitCode
}
function Find-Python {
  foreach ($c in 'pythonw.exe', 'python.exe') {
    $g = Get-Command $c -ErrorAction SilentlyContinue
    if ($g -and $g.Source -notmatch 'WindowsApps') { return $g.Source }   # the Store stub only opens the Store
  }
  $roots = @("$env:LOCALAPPDATA\Programs\Python", "$env:ProgramFiles", "${env:ProgramFiles(x86)}")
  foreach ($r in $roots) {
    foreach ($d in Get-ChildItem $r -Directory -Filter 'Python3*' -ErrorAction SilentlyContinue | Sort-Object Name -Descending) {
      $p = Join-Path $d.FullName 'python.exe'; if (Test-Path $p) { return $p }
    }
  }
  return $null
}

function Do-Install($o) {
  $result = @{ ok = $false; message = ''; launch = ''; needPython = $false }
  try {
    Prog 3 'Checking the files'
    $app = $o.Dir
    Say "Installing to $app"

    Prog 8 'Looking for Python'
    $python = Find-Python
    if ($python) { Say "Found Python: $python" }
    if (-not $python -and $o.Python) {
      Prog 12 'Installing Python (about a minute)'
      $wg = Get-Command winget -ErrorAction SilentlyContinue
      if ($wg) {
        Say 'Python was not found. Installing Python 3.12 with winget...'
        $code = Run-Proc $wg.Source @('install', '--id', 'Python.Python.3.12', '-e', '--silent', '--scope', 'user', '--accept-package-agreements', '--accept-source-agreements')
        Say "winget finished (code $code)"
        $python = Find-Python
      } else {
        Say 'winget is not available on this PC.'
      }
    }
    if (-not $python) {
      $result.needPython = $true
      $result.message = 'Fylia needs Python. Install it from python.org (tick "Add python.exe to PATH"), then run Setup again.'
      return $result
    }
    $pyexe = Join-Path (Split-Path $python) 'python.exe'
    $pyw = Join-Path (Split-Path $python) 'pythonw.exe'
    if (-not (Test-Path $pyw)) { $pyw = $pyexe }

    if ($o.Extras) {
      $i = 0
      foreach ($pkg in 'cryptography', 'pillow') {
        $i++; Prog (35 + 12 * $i) "Adding $pkg"
        $code = Run-Proc $pyexe @('-m', 'pip', 'install', '--user', '--quiet', '--disable-pip-version-check', $pkg)
        if ($code -eq 0) { Say "  added $pkg" } else { Say "  skipped $pkg (Fylia still works; some features may need it)" }
      }
    }

    Prog 62 'Closing an older Fylia'
    Get-CimInstance Win32_Process -ErrorAction SilentlyContinue | Where-Object { $_.CommandLine -match '-m fylia|fylia\.pyw' } |
      ForEach-Object { Stop-Process -Id $_.ProcessId -Force -ErrorAction SilentlyContinue }
    Start-Sleep -Milliseconds 800

    Prog 68 'Copying Fylia'
    New-Item -ItemType Directory -Force $app | Out-Null
    Remove-Item -Recurse -Force (Join-Path $app 'fylia') -ErrorAction SilentlyContinue
    Copy-Item -Recurse (Join-Path $script:Src 'fylia') $app
    foreach ($f in 'icon.svg', 'icon.png', 'icon.ico') { Copy-Item (Join-Path $script:Src $f) $app -ErrorAction SilentlyContinue }
    Get-ChildItem $app -Recurse -Directory -Filter __pycache__ -ErrorAction SilentlyContinue | Remove-Item -Recurse -Force -ErrorAction SilentlyContinue
    foreach ($apk in 'Fylia.apk', 'android\out\Fylia.apk') {
      $p = Join-Path $script:Root $apk
      if (Test-Path $p) { Copy-Item $p (Join-Path $app 'Fylia.apk') -Force; Say 'Phone app copied: Fylia.apk'; break }
    }
    Copy-Item (Join-Path $PSScriptRoot 'uninstall.ps1') (Join-Path $app 'uninstall.ps1') -Force
    $cmd = Join-Path $app 'fylia.pyw'
    Set-Content -Path $cmd -Value "import sys, os`nsys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))`nfrom fylia.__main__ import main`nmain()" -Encoding ASCII
    $icon = Join-Path $app 'icon.ico'

    Prog 78 'Making shortcuts'
    $sh = New-Object -ComObject WScript.Shell
    function Shortcut2($path, $arguments) {
      $l = $sh.CreateShortcut($path)
      $l.TargetPath = $pyw; $l.Arguments = "`"$cmd`" $arguments"; $l.WorkingDirectory = $app
      $l.IconLocation = $icon; $l.Description = 'Fylia by Benzene Studios'; $l.Save()
    }
    if ($o.StartMenu) { Shortcut2 (Join-Path ([Environment]::GetFolderPath('Programs')) 'Fylia.lnk') ''; Say '  Start menu shortcut' }
    if ($o.Desktop)   { Shortcut2 (Join-Path ([Environment]::GetFolderPath('Desktop')) 'Fylia.lnk') ''; Say '  Desktop shortcut' }
    $startup = Join-Path ([Environment]::GetFolderPath('Startup')) 'Fylia.lnk'
    if ($o.Autostart) { Shortcut2 $startup '--background'; Say '  Starts with Windows' } else { Remove-Item $startup -Force -ErrorAction SilentlyContinue }
    if ($o.SendFolder) {
      $send = Join-Path $HOME 'Fylia Send'
      New-Item -ItemType Directory -Force $send | Out-Null
      try { $sa = New-Object -ComObject Shell.Application; $sa.Namespace($send).Self.InvokeVerb('pintohome') } catch { }
      Say '  "Fylia Send" folder in Quick access'
    }

    if ($o.Firewall) {
      Prog 86 'Allowing your phone (Windows will ask once)'
      $rule = 'netsh advfirewall firewall delete rule name="Fylia" >nul 2>&1 ; netsh advfirewall firewall delete rule name="Fylia discovery" >nul 2>&1 ; ' +
              'netsh advfirewall firewall add rule name="Fylia" dir=in action=allow protocol=TCP localport=47801,47803 profile=private ; ' +
              'netsh advfirewall firewall add rule name="Fylia discovery" dir=in action=allow protocol=UDP localport=47802 profile=private'
      try {
        $p = Start-Process powershell -Verb RunAs -WindowStyle Hidden -PassThru -ArgumentList '-NoProfile', '-Command', $rule
        $null = $p.Handle
        while (-not $p.HasExited) { Pump; Start-Sleep -Milliseconds 100 }
        Say '  Phone access allowed on home (Private) networks'
      } catch { Say '  Skipped the firewall step. Allow Fylia on Private networks if Windows asks.' }
    }

    Prog 94 'Registering with Windows'
    $key = 'HKCU:\Software\Microsoft\Windows\CurrentVersion\Uninstall\Fylia'
    New-Item -Path $key -Force | Out-Null
    $props = @{
      DisplayName = 'Fylia'; DisplayVersion = $script:Version; Publisher = 'Benzene Studios'; InstallLocation = $app
      DisplayIcon = $icon; URLInfoAbout = 'https://www.benzenestudio.com'; NoModify = 1; NoRepair = 1
      UninstallString = "powershell.exe -NoProfile -ExecutionPolicy Bypass -WindowStyle Hidden -File `"$(Join-Path $app 'uninstall.ps1')`""
    }
    foreach ($k in $props.Keys) { Set-ItemProperty -Path $key -Name $k -Value $props[$k] }
    Say '  Listed in Settings > Apps, so you can remove it there'

    Prog 100 'Done'
    $result.ok = $true; $result.launch = "`"$pyw`" `"$cmd`""; $result.pyw = $pyw; $result.cmd = $cmd
    $result.message = 'Fylia is installed.'
  } catch {
    Say "Something went wrong: $($_.Exception.Message)"
    $result.message = "Setup could not finish: $($_.Exception.Message)"
  }
  return $result
}

# ---------------------------------------------------------------- silent mode
if ($Silent) {
  $r = Do-Install @{ Dir = $Dir; Desktop = $true; StartMenu = $true; Autostart = $true; Firewall = $true; Python = $true; Extras = $true; SendFolder = $true }
  Write-Host $r.message
  if ($r.ok) { exit 0 } else { exit 1 }
}

# ---------------------------------------------------------------- the window
try {
  Add-Type -AssemblyName System.Windows.Forms
  Add-Type -AssemblyName System.Drawing
  [System.Windows.Forms.Application]::EnableVisualStyles()
  try { [System.Windows.Forms.Application]::SetCompatibleTextRenderingDefault($false) } catch { }

  $C = @{
    bg = [System.Drawing.Color]::FromArgb(9, 9, 11); panel = [System.Drawing.Color]::FromArgb(17, 17, 20); field = [System.Drawing.Color]::FromArgb(24, 24, 28)
    line = [System.Drawing.Color]::FromArgb(48, 48, 56); red = [System.Drawing.Color]::FromArgb(255, 59, 71); txt = [System.Drawing.Color]::FromArgb(244, 244, 246)
    dim = [System.Drawing.Color]::FromArgb(141, 141, 152); ok = [System.Drawing.Color]::FromArgb(52, 211, 153)
  }
  $font = New-Object System.Drawing.Font('Segoe UI', 9.5)
  $fontBig = New-Object System.Drawing.Font('Segoe UI Semibold', 19)
  $fontSmall = New-Object System.Drawing.Font('Segoe UI', 8.5)

  function New-Label($text, $x, $y, $w, $h, $f, $color) {
    $l = New-Object System.Windows.Forms.Label
    $l.Text = $text; $l.Location = New-Object System.Drawing.Point($x, $y); $l.Size = New-Object System.Drawing.Size($w, $h)
    $l.Font = $f; $l.ForeColor = $color; $l.BackColor = [System.Drawing.Color]::Transparent
    return $l
  }
  function New-Check($text, $x, $y, $w, $checked) {
    $chk = New-Object System.Windows.Forms.CheckBox
    $chk.Text = $text; $chk.Location = New-Object System.Drawing.Point($x, $y); $chk.Size = New-Object System.Drawing.Size($w, 26)
    $chk.Checked = $checked; $chk.Font = $font; $chk.ForeColor = $C.txt; $chk.BackColor = [System.Drawing.Color]::Transparent
    return $chk
  }
  function New-Btn($text, $x, $y, $w, $primary) {
    $b = New-Object System.Windows.Forms.Button
    $b.Text = $text; $b.Location = New-Object System.Drawing.Point($x, $y); $b.Size = New-Object System.Drawing.Size($w, 34)
    $b.FlatStyle = 'Flat'; $b.Font = $font; $b.Cursor = 'Hand'; $b.UseVisualStyleBackColor = $false
    $b.ForeColor = [System.Drawing.Color]::White
    if ($primary) { $b.BackColor = $C.red; $b.FlatAppearance.BorderColor = $C.red } else { $b.BackColor = $C.field; $b.FlatAppearance.BorderColor = $C.line }
    return $b
  }

  $form = New-Object System.Windows.Forms.Form
  $form.Text = 'Fylia Setup'; $form.ClientSize = New-Object System.Drawing.Size(700, 440)
  $form.StartPosition = 'CenterScreen'; $form.FormBorderStyle = 'FixedDialog'; $form.MaximizeBox = $false
  $form.BackColor = $C.bg; $form.ForeColor = $C.txt; $form.Font = $font
  $ico = Join-Path $script:Src 'icon.ico'
  if (Test-Path $ico) { try { $form.Icon = New-Object System.Drawing.Icon($ico) } catch { } }

  # brand panel on the left
  $side = New-Object System.Windows.Forms.Panel
  $side.Location = New-Object System.Drawing.Point(0, 0); $side.Size = New-Object System.Drawing.Size(210, 440); $side.BackColor = $C.panel
  $edge = New-Object System.Windows.Forms.Panel
  $edge.Location = New-Object System.Drawing.Point(209, 0); $edge.Size = New-Object System.Drawing.Size(1, 440); $edge.BackColor = $C.line
  $dot = New-Object System.Windows.Forms.Panel
  $dot.Location = New-Object System.Drawing.Point(28, 40); $dot.Size = New-Object System.Drawing.Size(12, 12); $dot.BackColor = $C.red
  $side.Controls.AddRange(@(
    $dot,
    (New-Label 'FYLIA' 26 58 170 34 (New-Object System.Drawing.Font('Segoe UI Semibold', 20)) $C.txt),
    (New-Label 'by Benzene Studios' 28 96 170 20 $fontSmall $C.dim),
    (New-Label "Version $($script:Version)" 28 398 170 18 $fontSmall $C.dim)
  ))
  $form.Controls.AddRange(@($side, $edge))

  $px = 236; $pw = 440
  function New-Page { $p = New-Object System.Windows.Forms.Panel; $p.Location = New-Object System.Drawing.Point($px, 0); $p.Size = New-Object System.Drawing.Size($pw, 376); $p.BackColor = $C.bg; $p.Visible = $false; $form.Controls.Add($p); return $p }

  # --- page 0: welcome
  $p0 = New-Page
  $p0.Controls.AddRange(@(
    (New-Label 'Welcome to Fylia' 0 40 $pw 44 $fontBig $C.txt),
    (New-Label "Your phone and your computer, working as one.`r`n`r`nSetup will install Fylia for your Windows account. It takes about a minute, and it adds Python for you if your computer does not have it yet." 0 96 $pw 120 $font $C.dim),
    (New-Label "Nothing here needs an account, and nothing leaves your home network." 0 240 $pw 40 $font $C.dim)
  ))

  # --- page 1: options
  $p1 = New-Page
  $p1.Controls.Add((New-Label 'Choose what to set up' 0 30 $pw 36 (New-Object System.Drawing.Font('Segoe UI Semibold', 15)) $C.txt))
  $p1.Controls.Add((New-Label 'Install in' 0 78 120 20 $fontSmall $C.dim))
  $dirBox = New-Object System.Windows.Forms.TextBox
  $dirBox.Location = New-Object System.Drawing.Point(0, 100); $dirBox.Size = New-Object System.Drawing.Size(340, 26); $dirBox.Text = $Dir
  $dirBox.BackColor = $C.field; $dirBox.ForeColor = $C.txt; $dirBox.BorderStyle = 'FixedSingle'; $dirBox.Font = $font
  $browse = New-Btn 'Browse...' 350 97 90 $false
  $browse.Add_Click({ $fb = New-Object System.Windows.Forms.FolderBrowserDialog; $fb.Description = 'Choose where to install Fylia'; if ($fb.ShowDialog() -eq 'OK') { $dirBox.Text = Join-Path $fb.SelectedPath 'Fylia' } })
  $cbStart = New-Check 'Add Fylia to the Start menu' 0 140 $pw $true
  $cbDesk = New-Check 'Put a shortcut on the desktop' 0 168 $pw $true
  $cbAuto = New-Check 'Start Fylia quietly when Windows starts' 0 196 $pw $true
  $cbFw = New-Check 'Let my phone reach this PC (Windows asks once)' 0 224 $pw $true
  $cbSend = New-Check 'Create a "Fylia Send" folder: drop files in it to send them' 0 252 $pw $true
  $cbPy = New-Check 'Install Python automatically if it is missing' 0 280 $pw $true
  $cbExtra = New-Check 'Add the optional components (pillow, cryptography)' 0 308 $pw $true
  $p1.Controls.AddRange(@($dirBox, $browse, $cbStart, $cbDesk, $cbAuto, $cbFw, $cbSend, $cbPy, $cbExtra))

  # --- page 2: installing
  $p2 = New-Page
  $p2.Controls.Add((New-Label 'Installing Fylia' 0 30 $pw 36 (New-Object System.Drawing.Font('Segoe UI Semibold', 15)) $C.txt))
  $script:stepLabel = New-Label 'Getting ready' 0 76 $pw 22 $font $C.dim
  $script:bar = New-Object System.Windows.Forms.ProgressBar
  $script:bar.Location = New-Object System.Drawing.Point(0, 104); $script:bar.Size = New-Object System.Drawing.Size($pw, 10); $script:bar.Style = 'Continuous'; $script:bar.Maximum = 100
  $script:logBox = New-Object System.Windows.Forms.TextBox
  $script:logBox.Location = New-Object System.Drawing.Point(0, 132); $script:logBox.Size = New-Object System.Drawing.Size($pw, 220)
  $script:logBox.Multiline = $true; $script:logBox.ReadOnly = $true; $script:logBox.ScrollBars = 'Vertical'
  $script:logBox.BackColor = $C.panel; $script:logBox.ForeColor = $C.dim; $script:logBox.BorderStyle = 'FixedSingle'; $script:logBox.Font = New-Object System.Drawing.Font('Consolas', 9)
  $p2.Controls.AddRange(@($script:stepLabel, $script:bar, $script:logBox))

  # --- page 3: finish
  $p3 = New-Page
  $finTitle = New-Label '' 0 40 $pw 44 $fontBig $C.txt
  $finText = New-Label '' 0 96 $pw 150 $font $C.dim
  $cbOpen = New-Check 'Open Fylia now' 0 260 $pw $true
  $copyLog = New-Btn 'Copy details' 0 300 130 $false
  $copyLog.Add_Click({ [System.Windows.Forms.Clipboard]::SetText($script:LogText); $copyLog.Text = 'Copied' })
  $getPy = New-Btn 'Open python.org' 140 300 150 $false
  $getPy.Add_Click({ Start-Process 'https://www.python.org/downloads/' })
  $p3.Controls.AddRange(@($finTitle, $finText, $cbOpen, $copyLog, $getPy))

  # --- bottom bar
  $barLine = New-Object System.Windows.Forms.Panel
  $barLine.Location = New-Object System.Drawing.Point(211, 384); $barLine.Size = New-Object System.Drawing.Size(489, 1); $barLine.BackColor = $C.line
  $back = New-Btn 'Back' 342 394 100 $false
  $next = New-Btn 'Next' 452 394 100 $true
  $cancel = New-Btn 'Cancel' 562 394 100 $false
  $form.Controls.AddRange(@($barLine, $back, $next, $cancel))

  $pages = @($p0, $p1, $p2, $p3); $script:page = 0; $script:done = $false; $script:result = $null; $script:busy = $false
  function Show-Page($n) {
    $script:page = $n
    for ($i = 0; $i -lt $pages.Count; $i++) { $pages[$i].Visible = ($i -eq $n) }
    $back.Visible = ($n -eq 1); $cancel.Visible = ($n -lt 3)
    $back.Enabled = $true; $next.Enabled = $true; $cancel.Enabled = $true
    switch ($n) { 0 { $next.Text = 'Next' } 1 { $next.Text = 'Install' } 2 { $next.Enabled = $false; $cancel.Enabled = $false } 3 { $next.Text = 'Finish' } }
  }
  function Start-Install {
    Show-Page 2
    $script:busy = $true
    $o = @{ Dir = $dirBox.Text.Trim(); Desktop = $cbDesk.Checked; StartMenu = $cbStart.Checked; Autostart = $cbAuto.Checked; Firewall = $cbFw.Checked
            Python = $cbPy.Checked; Extras = $cbExtra.Checked; SendFolder = $cbSend.Checked }
    if (-not $o.Dir) { $o.Dir = $Dir }
    $r = Do-Install $o
    $script:busy = $false; $script:result = $r
    if ($r.ok) {
      $finTitle.Text = 'Fylia is ready'; $finTitle.ForeColor = $C.txt
      $finText.Text = "It is in your Start menu" + $(if ($o.Desktop) { ' and on your desktop' } else { '' }) + ".`r`n`r`nNext: open Fylia, then install the phone app. In Fylia, the Home page shows a code to scan." +
        $(if (Test-Path (Join-Path $o.Dir 'Fylia.apk')) { "`r`n`r`nThe phone app (Fylia.apk) is in:`r`n$($o.Dir)" } else { '' })
      $cbOpen.Visible = $true; $copyLog.Visible = $false; $getPy.Visible = $false
    } else {
      $finTitle.Text = 'Setup did not finish'; $finTitle.ForeColor = $C.red
      $finText.Text = $r.message + "`r`n`r`nNothing was changed that needs undoing. You can run Setup again."
      $cbOpen.Visible = $false; $cbOpen.Checked = $false; $copyLog.Visible = $true; $getPy.Visible = [bool]$r.needPython
    }
    Show-Page 3
  }
  $next.Add_Click({
    if ($script:page -eq 0) { Show-Page 1 }
    elseif ($script:page -eq 1) {
      if (-not $dirBox.Text.Trim()) { [void][System.Windows.Forms.MessageBox]::Show('Choose a folder to install into.', 'Fylia Setup'); return }
      Start-Install
    }
    elseif ($script:page -eq 3) {
      if ($script:result -and $script:result.ok -and $cbOpen.Checked) { try { Start-Process -FilePath $script:result.pyw -ArgumentList "`"$($script:result.cmd)`"" } catch { } }
      $form.Close()
    }
  })
  $back.Add_Click({ if ($script:page -eq 1) { Show-Page 0 } })
  $cancel.Add_Click({ $form.Close() })
  $form.Add_FormClosing({ param($s, $e)
    if ($script:busy) { $e.Cancel = $true; return }
    if ($script:page -lt 3 -and -not $script:done) {
      if ([System.Windows.Forms.MessageBox]::Show('Stop setting up Fylia?', 'Fylia Setup', 'YesNo', 'Question') -ne 'Yes') { $e.Cancel = $true }
    }
  })
  $form.AcceptButton = $next
  Show-Page 0
  [void]$form.ShowDialog()
  exit 0
} catch {
  # the window could not be shown on this PC: let Install-Fylia.cmd run the plain installer instead
  exit 2
}
