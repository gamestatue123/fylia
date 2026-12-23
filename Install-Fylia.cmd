@echo off
rem Opens the Fylia Setup wizard. If the window cannot be shown on this PC, the plain installer runs instead.
powershell -NoProfile -ExecutionPolicy Bypass -STA -WindowStyle Hidden -File "%~dp0windows\Fylia-Setup.ps1"
if errorlevel 2 (
  title Installing Fylia
  powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0windows\install.ps1"
)
