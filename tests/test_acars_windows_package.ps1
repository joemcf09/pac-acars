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

$setup = Start-Process -FilePath $installer.FullName -Wait -PassThru -ArgumentList @(
    '/VERYSILENT', '/SUPPRESSMSGBOXES', '/SP-', '/NORESTART', ('/DIR="{0}"' -f $installed)
)
if ($setup.ExitCode -ne 0) { throw "The Windows installer exited with code $($setup.ExitCode)." }
if (-not (Test-Path (Join-Path $installed 'unins000.exe'))) { throw 'The Windows installer did not finish.' }
Expand-Archive -LiteralPath $portable.FullName -DestinationPath $extracted

foreach ($target in @($installed, $extracted)) {
    $engine = Start-Process -FilePath (Join-Path $target 'PAC ACARS.exe') -ArgumentList '--no-browser' -PassThru
    try {
        $reply = $null
        $deadline = (Get-Date).AddSeconds(35)
        while ((Get-Date) -lt $deadline -and -not $engine.HasExited) {
            try {
                $reply = Invoke-RestMethod 'http://127.0.0.1:15070/api/ping' -TimeoutSec 1
                break
            } catch {
                Start-Sleep -Milliseconds 250
            }
        }
        if ($reply.edition -ne 'pac' -or $reply.version -ne $manifest.version) {
            Get-Content -LiteralPath (Join-Path $env:APPDATA 'PAC ACARS/acars.log') -ErrorAction SilentlyContinue
            throw "The Windows engine failed to start from $target."
        }
    } finally {
        if (-not $engine.HasExited) {
            Stop-Process -Id $engine.Id
            $engine.WaitForExit()
        }
    }
}
Write-Output 'Windows installer, portable ZIP, manifests and both engine launches passed.'
