# Smoke-test the existing Windows installer and portable ZIP in an isolated runner.
$ErrorActionPreference = 'Stop'
$env:PAC_SITE = 'http://127.0.0.1:1'
$env:PAC_BUILD_NONINTERACTIVE = '1'
$env:PAC_ACARS_PORT = '15070'

& cmd.exe /c acars_client\build\build_acars.bat
if ($LASTEXITCODE -ne 0) { throw "Windows build failed with exit code $LASTEXITCODE." }

$installer = Get-ChildItem 'static/downloads/PAC-ACARS-Setup-*.exe'
$portable = Get-ChildItem 'static/downloads/PAC-ACARS-*-portable.zip'
if (@($installer).Count -ne 1 -or @($portable).Count -ne 1) {
    throw 'Expected an installer and a portable ZIP.'
}
foreach ($package in @($installer, $portable)) {
    $manifest = Get-Content -Raw -LiteralPath ($package.FullName + '.json') | ConvertFrom-Json
    $checksum = (Get-FileHash -Algorithm SHA256 -LiteralPath $package.FullName).Hash.ToLowerInvariant()
    if ($manifest.platform -ne 'windows' -or $manifest.sha256 -ne $checksum) {
        throw "Checksum or platform mismatch for $package."
    }
}

$fixture = Join-Path $env:RUNNER_TEMP 'pac-windows-smoke'
$installed = Join-Path $fixture 'installed'
$extracted = Join-Path $fixture 'portable'
$env:APPDATA = Join-Path $fixture 'profile'

function Wait-PacEngine {
    param([string]$Target)

    $deadline = (Get-Date).AddSeconds(40)
    while ((Get-Date) -lt $deadline) {
        try {
            $reply = Invoke-RestMethod 'http://127.0.0.1:15070/api/ping' -TimeoutSec 1
            if ($reply.edition -eq 'pac' -and $reply.version -eq $manifest.version) {
                return
            }
        } catch {
            # The process may still be starting.
        }
        Start-Sleep -Milliseconds 250
    }
    Get-Content -LiteralPath (Join-Path $env:APPDATA 'PAC ACARS/acars.log') -ErrorAction SilentlyContinue
    throw "The Windows engine failed to start from $Target."
}

function Stop-PacEngine {
    param([string]$Target)

    $program = Join-Path $Target 'PAC ACARS.exe'
    foreach ($process in @(Get-Process -Name 'PAC ACARS' -ErrorAction SilentlyContinue)) {
        if ($process.Path -eq $program -and -not $process.HasExited) {
            Stop-Process -Id $process.Id
            if (-not $process.WaitForExit(10000)) { throw "PAC ACARS did not close." }
        }
    }
}

# Inno Setup starts PAC ACARS after a silent install. Wait for the installer
# process only, then check the running app. Start-Process -Wait would include
# the newly launched engine in its process tree.
$setup = Start-Process -FilePath $installer.FullName -PassThru -ArgumentList @(
    '/VERYSILENT', '/SUPPRESSMSGBOXES', '/SP-', '/NORESTART', ('/DIR="{0}"' -f $installed)
)
try {
    if (-not $setup.WaitForExit(120000)) {
        Stop-Process -Id $setup.Id
        throw 'The Windows installer did not exit within two minutes.'
    }
    if ($setup.ExitCode -ne 0) { throw "The Windows installer exited with code $($setup.ExitCode)." }
    if (-not (Test-Path (Join-Path $installed 'unins000.exe'))) { throw 'The Windows installer did not finish.' }
    Wait-PacEngine $installed
} finally {
    Stop-PacEngine $installed
}

Expand-Archive -LiteralPath $portable.FullName -DestinationPath $extracted
Start-Process -FilePath (Join-Path $extracted 'PAC ACARS.exe') -ArgumentList '--no-browser'
try {
    Wait-PacEngine $extracted
} finally {
    Stop-PacEngine $extracted
}
Write-Output 'Windows installer, portable ZIP, manifests and both engine launches passed.'
