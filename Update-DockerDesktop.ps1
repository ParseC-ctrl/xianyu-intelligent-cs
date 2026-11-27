#requires -Version 5.1
[CmdletBinding()]
param([string]$FaqSource = '', [string]$AccountKey = 'default', [switch]$NoBrowser, [switch]$NoPause)
$ErrorActionPreference = 'Stop'
& (Join-Path $PSScriptRoot 'Start-DockerDesktop.ps1') @PSBoundParameters -Update
exit $LASTEXITCODE
