#requires -Version 5.1
[CmdletBinding()]
param(
    [switch]$Start,
    [switch]$Stop,
    [switch]$Build,
    [switch]$Update,
    [switch]$Initialize,
    [switch]$SeedKnowledge,
    [string]$FaqSource = '',
    [string]$AccountKey = 'default',
    [switch]$NoBrowser,
    [switch]$NoPause
)
Set-StrictMode -Version Latest
$ErrorActionPreference = 'Stop'
$Project = $PSScriptRoot
$ExitCode = 0
$Lock = $null
$LocationPushed = $false

function Invoke-Checked([string]$Program, [string[]]$Arguments) {
    & $Program @Arguments
    if ($LASTEXITCODE -ne 0) { throw "$Program failed (exit $LASTEXITCODE). See output above." }
}
function Get-LocalPython {
    $py = Get-Command py.exe -ErrorAction SilentlyContinue
    if ($py) {
        & $py.Source -3 -c 'import sys; assert sys.version_info >= (3, 9)' 2>$null
        if ($LASTEXITCODE -eq 0) { return @{ Program = $py.Source; Prefix = @('-3') } }
    }
    $python = Get-Command python.exe -ErrorAction SilentlyContinue
    if ($python) {
        & $python.Source -c 'import sys; assert sys.version_info >= (3, 9)' 2>$null
        if ($LASTEXITCODE -eq 0) { return @{ Program = $python.Source; Prefix = @() } }
    }
    throw 'Python 3.9+ for Windows is required. Install it and reopen PowerShell.'
}
function Run-Python([string[]]$Arguments) {
    Invoke-Checked $script:Python.Program ($script:Python.Prefix + $Arguments)
}
function Run-Docker([string[]]$Arguments) {
    Invoke-Checked $script:Docker (@('--context', 'desktop-linux') + $Arguments)
}
try {
    if ($Start -and $Update) { throw 'Choose either -Start or -Update.' }
    if ($Stop -and ($Start -or $Update -or $Build -or $Initialize -or $SeedKnowledge -or $FaqSource -or $PSBoundParameters.ContainsKey('AccountKey'))) { throw '-Stop cannot be combined with start, update, build or FAQ options.' }
    if ($PSBoundParameters.Count -eq 0) {
        Write-Host '1. 启动项目'
        Write-Host '2. 更新代码、重新构建并启动'
        Write-Host '3. 停止项目'
        $selection = Read-Host '请选择 1、2 或 3（回车选择 1）'
        if ($selection -eq '2') { $Update = $true }
        elseif ($selection -eq '3') { $Stop = $true }
        elseif ($selection -and $selection -ne '1') { throw '选择无效，请输入 1、2 或 3。' }
    }
    if ($SeedKnowledge -and -not $Initialize) { throw '-SeedKnowledge requires -Initialize.' }
    if ($AccountKey -notmatch '^[A-Za-z0-9_-]{1,80}$') { throw 'Invalid account key.' }
    $script:Docker = (Get-Command docker.exe -ErrorAction Stop).Source
    if (-not $Stop) { $script:Python = Get-LocalPython }
    Push-Location -LiteralPath $Project
    $LocationPushed = $true
    New-Item -ItemType Directory -Path '.local' -Force | Out-Null
    try { $Lock = [IO.File]::Open((Join-Path $Project '.local\desktop-update.lock'), [IO.FileMode]::OpenOrCreate, [IO.FileAccess]::ReadWrite, [IO.FileShare]::None) }
    catch { throw 'Another desktop deployment command is running.' }
    & $script:Docker context inspect desktop-linux *> $null
    if ($LASTEXITCODE -ne 0) { throw 'Docker Desktop Linux context not found. Install Docker Desktop and select Linux containers.' }
    $ready = $false
    for ($i = 0; $i -lt 60; $i++) {
        $osType = & $script:Docker --context desktop-linux info --format '{{.OSType}}' 2>$null
        if ($LASTEXITCODE -eq 0 -and ($osType -join '').Trim() -eq 'linux') { $ready = $true; break }
        if ($Stop) { throw 'Docker Desktop Linux engine is unavailable; cannot verify or stop the project.' }
        if ($i -eq 0) {
            $desktopCandidates = @(
                (Join-Path $env:ProgramFiles 'Docker\Docker\Docker Desktop.exe'),
                (Join-Path $env:LOCALAPPDATA 'Programs\DockerDesktop\Docker Desktop.exe')
            )
            $desktop = $desktopCandidates | Where-Object { Test-Path -LiteralPath $_ -PathType Leaf } | Select-Object -First 1
            if ($desktop -and -not (Get-Process 'Docker Desktop' -ErrorAction SilentlyContinue)) { Start-Process -FilePath $desktop }
            Write-Host 'Waiting for Docker Desktop Linux engine; complete any Desktop setup prompts if shown.'
        }
        Start-Sleep -Seconds 2
    }
    if (-not $ready) { throw 'Docker Desktop Linux engine is not ready. Start Docker Desktop and select Linux containers.' }
    Run-Docker @('compose', 'version')
    if ($Stop) {
        if (-not (Test-Path -LiteralPath 'config\customer.env' -PathType Leaf)) { throw 'Project configuration not found. Preserve existing data and check the deployment path.' }
        $files = @('--env-file','config/customer.env','-f','compose.customer.yml','-f','compose.desktop.yml')
        Run-Docker (@('compose') + $files + @('stop'))
        Run-Docker (@('compose') + $files + @('ps'))
        Write-Host '项目容器已停止，数据和配置已保留。Docker Desktop 仍在运行。'
    } else {
    if ($Update) {
        $git = (Get-Command git.exe -ErrorAction Stop).Source
        $root = (& $git rev-parse --show-toplevel 2>$null)
        if ($LASTEXITCODE -ne 0 -or ([IO.Path]::GetFullPath($root.Trim()) -ne [IO.Path]::GetFullPath($Project))) { throw 'Update requires a Git checkout at the script location.' }
        $branch = (& $git symbolic-ref --quiet --short HEAD 2>$null)
        if ($LASTEXITCODE -ne 0 -or $branch -ne 'main') { throw 'Update requires the main branch.' }
        & $git diff --quiet; if ($LASTEXITCODE -ne 0) { throw 'Tracked files have local changes; preserve and review them before updating.' }
        & $git diff --cached --quiet; if ($LASTEXITCODE -ne 0) { throw 'Staged changes exist; preserve and review them before updating.' }
        $remote = (& $git remote get-url origin)
        if ($LASTEXITCODE -ne 0 -or $remote -notin @('https://github.com/ParseC-ctrl/xianyu-intelligent-cs.git','https://github.com/ParseC-ctrl/xianyu-intelligent-cs','git@github.com:ParseC-ctrl/xianyu-intelligent-cs.git')) { throw 'Unexpected Git origin; review before updating.' }
        Invoke-Checked $git @('fetch','--no-tags','origin','refs/heads/main:refs/remotes/origin/main')
        & $git merge-base --is-ancestor HEAD refs/remotes/origin/main
        if ($LASTEXITCODE -ne 0) { throw 'Local branch diverges from origin/main; preserve it and resolve manually.' }
        Invoke-Checked $git @('merge','--ff-only','--no-edit','refs/remotes/origin/main')
        $Build = $true
    }
    & $script:Docker --context desktop-linux volume inspect 'xianyu-intelligent-cs_customer-data' *> $null
    $hasVolume = ($LASTEXITCODE -eq 0)
    $hasConfig = Test-Path -LiteralPath 'config\customer.env' -PathType Leaf
    if ($hasVolume -and -not $hasConfig) { throw 'Existing data volume found but config/customer.env is missing. Restore the original key; do not initialize.' }
    if (-not $hasVolume -and -not $Initialize) { throw 'No existing data volume in Docker Desktop. Use -Initialize for an intentional new deployment; see migration documentation for existing data.' }
    if (-not $hasConfig) { Run-Python @('scripts/setup-customer.py') }
    if ($Initialize -and $hasVolume -and -not (Test-Path -LiteralPath '.local\windows-admin.json' -PathType Leaf)) { throw 'Existing volume but local administrator credential file is missing. Preserve data and recover existing credentials.' }
    if ($Update -and -not $FaqSource -and -not (Test-Path -LiteralPath '.local\faq-sync.json')) {
        $defaultFaq = Join-Path $Project 'deployment-assets\customer-faq-updates.json'
        if (Test-Path -LiteralPath $defaultFaq -PathType Leaf) { $FaqSource = $defaultFaq }
    }
    if ($FaqSource -and -not (Test-Path -LiteralPath $FaqSource -PathType Leaf)) { throw 'Private FAQ source is not available; existing data was preserved.' }
    if (-not $FaqSource -and (Test-Path -LiteralPath '.local\faq-sync.json')) { Run-Python @('scripts/sync-local-faqs.py', '--validate') }
    $files = @('--env-file','config/customer.env','-f','compose.customer.yml','-f','compose.desktop.yml')
    if ($Build -or $Initialize) { Run-Docker (@('compose') + $files + @('up','-d','--build')) }
    else { Run-Docker (@('compose') + $files + @('up','-d','--no-build')) }
    $port = $env:SAAS_CUSTOMER_WEB_PORT
    if (-not $port) {
        $port = '4173'
        foreach ($line in Get-Content -LiteralPath 'config\customer.env') { if ($line -match '^\s*SAAS_CUSTOMER_WEB_PORT\s*=\s*(\d+)\s*$') { $port = $Matches[1] } }
    }
    if ($port -notmatch '^\d+$' -or [int]$port -lt 1 -or [int]$port -gt 65535) { throw 'Invalid local service port.' }
    $origin = "http://127.0.0.1:$port"
    $ready = $false
    for ($i = 0; $i -lt 60; $i++) {
        try { $reply = Invoke-WebRequest -UseBasicParsing -Uri "$origin/xianyu-intelligent-cs/api/auth/capabilities" -TimeoutSec 3; if ($reply.StatusCode -eq 200) { $ready = $true; break } } catch { }
        Start-Sleep -Seconds 2
    }
    if (-not $ready) { throw 'Local service did not become ready. Inspect customer container logs.' }
    if ($Initialize) {
        $initArgs = @('scripts/windows-initialize.py','--origin',$origin)
        if ($SeedKnowledge) { $initArgs += '--seed-knowledge' }
        Run-Python $initArgs
    }
    if ($FaqSource) {
        $absoluteFaq = (Resolve-Path -LiteralPath $FaqSource).Path
        Run-Python @('scripts/sync-local-faqs.py','--configure','--source',$absoluteFaq,'--account',$AccountKey,'--origin',$origin)
    }
    Run-Python @('scripts/sync-local-faqs.py')
    Run-Docker (@('compose') + $files + @('ps'))
    Write-Host "Workbench: $origin/xianyu-intelligent-cs/"
    Write-Host 'Docker Desktop deployment ready. Customer service remains stopped until manually started.'
    if (-not $NoBrowser) { Start-Process "$origin/xianyu-intelligent-cs/" }
    }
} catch {
    $ExitCode = 1
    Write-Host ("Deployment failed: " + $_.Exception.Message) -ForegroundColor Red
} finally {
    if ($Lock) { $Lock.Dispose() }
    if ($LocationPushed) { Pop-Location }
}
if (-not $NoPause) { [void](Read-Host 'Press Enter to close') }
exit $ExitCode
