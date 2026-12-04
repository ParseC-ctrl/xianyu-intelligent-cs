@echo off
setlocal EnableExtensions DisableDelayedExpansion
"%SystemRoot%\System32\WindowsPowerShell\v1.0\powershell.exe" -NoLogo -NoProfile -ExecutionPolicy Bypass -File "%~dp0Start-DockerDesktop.ps1" -Menu -NoPause
set "launcherExit=%errorlevel%"
echo(
if not "%launcherExit%"=="0" echo Exit code: %launcherExit%
"%SystemRoot%\System32\WindowsPowerShell\v1.0\powershell.exe" -NoLogo -NoProfile -Command "[Console]::WriteLine('Press Enter to close this window...'); if ($null -eq [Console]::ReadLine()) { exit 1 }"
if errorlevel 1 pause
exit /b %launcherExit%
