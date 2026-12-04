#requires -Version 5.1
$ErrorActionPreference = 'Stop'
$File = Join-Path (Split-Path -Parent $PSScriptRoot) 'Start-DockerDesktop.ps1'
$Tokens = $null
$Errors = $null
[System.Management.Automation.Language.Parser]::ParseFile($File, [ref]$Tokens, [ref]$Errors) | Out-Null
if ($Errors.Count -gt 0) { $Errors | ForEach-Object { Write-Error $_ }; exit 1 }
$Bytes = [IO.File]::ReadAllBytes($File)
if ($Bytes.Length -lt 3 -or $Bytes[0] -ne 0xEF -or $Bytes[1] -ne 0xBB -or $Bytes[2] -ne 0xBF) { throw 'UTF-8 BOM required for Windows PowerShell 5.1 Chinese menu.' }
Write-Host 'Windows PowerShell 5.1 parser and UTF-8 BOM passed.'

# A failing child must leave the outer CMD window open and propagate its exit code.
$Temp = Join-Path ([IO.Path]::GetTempPath()) ('desktop menu ' + [guid]::NewGuid().ToString('N'))
New-Item -ItemType Directory -Path $Temp | Out-Null
$Child = $null
try {
    Copy-Item -LiteralPath (Join-Path (Split-Path -Parent $File) 'Start-DockerDesktop.cmd') -Destination $Temp
    $Fixture = 'param([switch]$Menu,[switch]$NoPause)
if (-not ($Menu -and $NoPause)) { exit 8 }
exit 17'
    [IO.File]::WriteAllText((Join-Path $Temp 'Start-DockerDesktop.ps1'), $Fixture)
    $Info = New-Object Diagnostics.ProcessStartInfo
    $Info.FileName = $env:ComSpec
    $Info.Arguments = '/d /c Start-DockerDesktop.cmd'
    $Info.WorkingDirectory = $Temp
    $Info.UseShellExecute = $false
    $Info.RedirectStandardInput = $true
    $Info.RedirectStandardOutput = $true
    $Child = [Diagnostics.Process]::Start($Info)
    $SawExitCode = $false
    do {
        $Line = $Child.StandardOutput.ReadLineAsync()
        if (-not $Line.Wait(10000) -or $null -eq $Line.Result) { throw 'CMD did not reach its final prompt.' }
        if ($Line.Result -eq 'Exit code: 17') { $SawExitCode = $true }
    } until ($Line.Result -eq 'Press Enter to close this window...')
    if (-not $SawExitCode) { throw 'CMD did not report the child exit code.' }
    if ($Child.WaitForExit(250)) { throw 'CMD closed before the user pressed Enter.' }
    $Child.StandardInput.WriteLine()
    $Child.StandardInput.Flush()
    if (-not $Child.WaitForExit(10000) -or $Child.ExitCode -ne 17) { throw 'CMD did not return the child exit code after Enter.' }
    Write-Host 'Windows launcher waits for Enter after a PowerShell failure.'
} finally {
    if ($Child) { if (-not $Child.HasExited) { $Child.Kill(); $Child.WaitForExit() }; $Child.Dispose() }
    Remove-Item -LiteralPath $Temp -Force -Recurse
}
