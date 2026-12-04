#requires -Version 5.1
[CmdletBinding()]
param(
    [switch]$Menu,
    [switch]$Recover,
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
function Get-DesktopGit {
    $command = Get-Command git.exe -ErrorAction SilentlyContinue
    if (-not $command) { throw '未找到 git.exe。请安装 Git for Windows，重新打开终端后再试。' }
    return $command.Source
}
function Assert-CleanDiff([string]$Git, [string[]]$Arguments, [string]$ChangedMessage) {
    & $Git @Arguments
    $code = $LASTEXITCODE
    if ($code -eq 1) { throw $ChangedMessage }
    if ($code -ne 0) { throw "Git 无法读取当前仓库（退出码 $code）。若上方显示 inflate 或 unable to unpack，请在菜单选择 4 恢复到新目录。" }
}
function New-RecoveryCheckout {
    $git = Get-DesktopGit
    $config = Join-Path $Project 'config/customer.env'
    if (-not (Test-Path -LiteralPath $config -PathType Leaf)) { throw '缺少原部署的 config/customer.env。请先找到原部署目录及密钥。' }
    $parent = Join-Path $env:LOCALAPPDATA 'XianyuCS'
    $target = Join-Path $parent 'project'
    if (Test-Path -LiteralPath $target) { throw "恢复目录已存在：$target 。请从该目录打开启动器，或先核对其内容。" }
    New-Item -ItemType Directory -Path $parent -Force | Out-Null
    $stage = Join-Path $parent ('recover-' + [guid]::NewGuid().ToString('N'))
    New-Item -ItemType Directory -Path $stage | Out-Null
    try {
        Invoke-Checked $git @('clone','--branch','main','--single-branch','--','https://github.com/ParseC-ctrl/xianyu-intelligent-cs.git',$stage)
        Invoke-Checked $git @('-C',$stage,'fsck','--full','--no-dangling')
        if (-not (Test-Path -LiteralPath (Join-Path $stage 'Start-DockerDesktop.cmd') -PathType Leaf)) { throw '新目录缺少 Windows 启动器。' }
        Copy-Item -LiteralPath $config -Destination (Join-Path $stage 'config/customer.env')
        $private = New-Item -ItemType Directory -Path (Join-Path $stage '.local')
        foreach ($name in @('windows-admin.json','faq-sync.json')) {
            $source = Join-Path $Project ".local/$name"
            if (Test-Path -LiteralPath $source -PathType Leaf) { Copy-Item -LiteralPath $source -Destination $private.FullName }
        }
        $assets = Join-Path $Project 'deployment-assets'
        if (Test-Path -LiteralPath $assets -PathType Container) {
            Copy-Item -LiteralPath $assets -Destination (Join-Path $stage 'deployment-assets') -Recurse -Force
        }
        [IO.Directory]::Move($stage, $target)
    } finally {
        if (Test-Path -LiteralPath $stage) { Remove-Item -LiteralPath $stage -Recurse -Force }
    }
    Write-Host "恢复目录已准备好：$target"
    Write-Host '请在新目录双击 Start-DockerDesktop.cmd，选择 2 完成更新。请保留原目录，已有私有 FAQ 配置可能仍引用原路径。'
    if (-not $NoBrowser) { Start-Process explorer.exe -ArgumentList ('"{0}"' -f $target) }
}
function Invoke-DesktopAction {
    if ($Recover) { New-RecoveryCheckout; return }
    $script:Docker = (Get-Command docker.exe -ErrorAction Stop).Source
    if (-not $Stop) { $script:Python = Get-LocalPython }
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
        return
    }
    if ($Update) {
        $git = Get-DesktopGit
        $root = (& $git rev-parse --show-toplevel 2>$null)
        if ($LASTEXITCODE -ne 0 -or ([IO.Path]::GetFullPath($root.Trim()) -ne [IO.Path]::GetFullPath($Project))) { throw 'Update requires a Git checkout at the script location.' }
        $branch = (& $git symbolic-ref --quiet --short HEAD 2>$null)
        if ($LASTEXITCODE -ne 0 -or $branch -ne 'main') { throw 'Update requires the main branch.' }
        Assert-CleanDiff $git @('diff','--quiet') 'Tracked files have local changes; preserve and review them before updating.'
        Assert-CleanDiff $git @('diff','--cached','--quiet') 'Staged changes exist; preserve and review them before updating.'
        $remote = (& $git remote get-url origin)
        if ($LASTEXITCODE -ne 0 -or $remote -notin @('https://github.com/ParseC-ctrl/xianyu-intelligent-cs.git','https://github.com/ParseC-ctrl/xianyu-intelligent-cs','git@github.com:ParseC-ctrl/xianyu-intelligent-cs.git')) { throw 'Unexpected Git origin; review before updating.' }
        Invoke-Checked $git @('fetch','--no-tags','origin','refs/heads/main:refs/remotes/origin/main')
        & $git merge-base --is-ancestor HEAD refs/remotes/origin/main
        if ($LASTEXITCODE -eq 1) { throw 'Local branch diverges from origin/main; preserve it and resolve manually.' }
        if ($LASTEXITCODE -ne 0) { throw 'Git 无法读取提交历史，请核对上方错误。仓库损坏时请在菜单选择 4。' }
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
try {
    if ($Start -and $Update) { throw 'Choose either -Start or -Update.' }
    if ($Stop -and ($Start -or $Update -or $Build -or $Initialize -or $SeedKnowledge -or $FaqSource -or $PSBoundParameters.ContainsKey('AccountKey'))) { throw '-Stop cannot be combined with start, update, build or FAQ options.' }
    if ($PSBoundParameters.Count -eq 0 -or $Menu) {
        if (@($PSBoundParameters.Keys | Where-Object { $_ -notin @('Menu','NoPause','NoBrowser') }).Count) { throw '-Menu cannot be combined with explicit actions.' }
        Write-Host '1. 启动项目'
        Write-Host '2. 更新代码、重新构建并启动'
        Write-Host '3. 停止项目'
        Write-Host '4. 仓库损坏时，恢复到新的本地目录'
        $selection = Read-Host '请选择 1 到 4（回车选择 1）'
        if ($selection -eq '2') { $Update = $true }
        elseif ($selection -eq '3') { $Stop = $true }
        elseif ($selection -eq '4') { $Recover = $true }
        elseif ($selection -and $selection -ne '1') { throw '选择无效，请输入 1 到 4。' }
    }
    if ($Recover -and ($Start -or $Stop -or $Update -or $Build -or $Initialize -or $SeedKnowledge -or $FaqSource -or $PSBoundParameters.ContainsKey('AccountKey'))) { throw '-Recover cannot be combined with deployment actions.' }
    if ($SeedKnowledge -and -not $Initialize) { throw '-SeedKnowledge requires -Initialize.' }
    if ($AccountKey -notmatch '^[A-Za-z0-9_-]{1,80}$') { throw 'Invalid account key.' }
    Push-Location -LiteralPath $Project
    $LocationPushed = $true
    New-Item -ItemType Directory -Path '.local' -Force | Out-Null
    try { $Lock = [IO.File]::Open((Join-Path $Project '.local\desktop-update.lock'), [IO.FileMode]::OpenOrCreate, [IO.FileAccess]::ReadWrite, [IO.FileShare]::None) }
    catch { throw 'Another desktop deployment command is running.' }
    Invoke-DesktopAction
} catch {
    $ExitCode = 1
    Write-Host ("Deployment failed: " + $_.Exception.Message) -ForegroundColor Red
} finally {
    if ($Lock) { $Lock.Dispose() }
    if ($LocationPushed) { Pop-Location }
}
if (-not $NoPause) { [void](Read-Host '按回车键关闭窗口') }
exit $ExitCode
