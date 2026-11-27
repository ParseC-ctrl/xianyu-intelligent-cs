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
