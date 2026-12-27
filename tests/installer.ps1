# Only on the disposable GitHub Windows runner.
[CmdletBinding()]
param([Parameter(Mandatory=$true)][string]$Folder, [Parameter(Mandatory=$true)][string]$Fixture)
Set-StrictMode -Version Latest
$ErrorActionPreference = 'Stop'
if ($env:GITHUB_ACTIONS -ne 'true' -or $env:RUNNER_ENVIRONMENT -ne 'github-hosted' -or
    $env:RUNNER_OS -ne 'Windows') { throw 'Requires a hosted Windows Actions runner.' }
$assets = (Resolve-Path -LiteralPath $Folder).Path
$setup = Join-Path $assets 'Unsplit-Setup.exe'
$digest = (Get-FileHash -Algorithm SHA256 -LiteralPath $setup).Hash.ToLowerInvariant()
if ((Get-Content -LiteralPath (Join-Path $assets 'SHA256SUMS')) -cnotcontains ($digest + '  Unsplit-Setup.exe')) {
    throw 'Setup digest mismatch.'
}
$dir = Join-Path $env:ProgramFiles 'Unsplit'
$exe = Join-Path $dir 'Unsplit.exe'
$shortcut = Join-Path ([Environment]::GetFolderPath('CommonPrograms')) 'Unsplit\Unsplit.lnk'
if ((Test-Path -LiteralPath $dir) -or (Test-Path -LiteralPath $shortcut)) { throw 'Expected a clean runner.' }

function Invoke-CheckedProgram([string]$Path,[string]$Options) {
    $proc = Start-Process -FilePath $Path -ArgumentList $Options -PassThru -Wait
    if ($proc.ExitCode -ne 0) { throw "$Options returned $($proc.ExitCode)" }
}

function Test-WindowClose([string]$Path, [int]$Expected) {
    $proc = Start-Process -FilePath $Path -PassThru
    try {
        for ($i=0; $i -lt 120; $i++) {
            $proc.Refresh()
            if ($proc.HasExited) { throw 'Program exited before displaying a window.' }
            if ($proc.MainWindowHandle -ne [IntPtr]::Zero -and $proc.Responding) { break }
            Start-Sleep -Milliseconds 250
        }
        if (!$proc.CloseMainWindow() -or !$proc.WaitForExit(15000) -or $proc.ExitCode -ne $Expected) {
            throw "Failed to open and close $Path"
        }
    } finally {
        if (!$proc.HasExited) { $proc.Kill() }
        $proc.Dispose()
    }
}

$previous = Join-Path (Resolve-Path -LiteralPath $Fixture).Path 'previous.msi'
$old = 'HKLM:\SOFTWARE\Microsoft\Windows\CurrentVersion\Uninstall\{B081ACBA-5658-5DD0-8F9F-45827F16AC2B}'
if ((Get-FileHash -LiteralPath $previous).Hash -ne (Get-Content (Join-Path $Fixture 'previous.sha256') -Raw).Trim()) {
    throw 'Upgrade fixture digest mismatch.'
}
Test-WindowClose $setup 1602
if ((Test-Path $dir) -or (Test-Path $shortcut) -or (Test-Path $old)) { throw 'Cancel changed this machine.' }
# Verify a clean installation before exercising a major upgrade in the same runner.
Invoke-CheckedProgram $setup '/quiet'
$originalHash = (Get-FileHash -LiteralPath $exe).Hash
Test-WindowClose $exe 0
Invoke-CheckedProgram $setup '/uninstall /quiet'
if ((Test-Path $dir) -or (Test-Path $shortcut)) { throw 'Clean install removal failed.' }
Invoke-CheckedProgram (Join-Path $env:SystemRoot 'System32\msiexec.exe') ('/i "' + $previous + '" /qn /norestart')
if (!(Test-Path $old) -or (Get-Item $exe).VersionInfo.FileVersion -ne '0.1.31.0') { throw 'Fixture not installed.' }
Invoke-CheckedProgram $setup '/quiet'
if ((Test-Path $old) -or (Get-FileHash -LiteralPath $exe).Hash -ne $originalHash) { throw 'Upgrade failed.' }
$products = @(Get-ItemProperty 'HKLM:\SOFTWARE\Microsoft\Windows\CurrentVersion\Uninstall\*' |
    Where-Object { $_.PSObject.Properties['DisplayName'] -and $_.DisplayName -eq 'Unsplit' })
if ($products.Count -ne 1 -or $products[0].PSChildName -notmatch '^\{[0-9A-F-]{36}\}$') {
    throw 'Missing or ambiguous Windows Installer product.'
}
$product = $products[0].PSChildName
try {
    $registered = $products[0]
    $icon = ($registered.DisplayIcon -replace ',\s*-?\d+$','').Trim('"')
    $installer = New-Object -ComObject WindowsInstaller.Installer
    $cachedIcon = $installer.ProductInfo($product,'ProductIcon')
    if ($registered.Publisher -ne 'syraxius' -or $registered.NoModify -ne 1 -or
        $icon -ne $exe -or $registered.InstallLocation -ne $dir -or
        !(Test-Path -LiteralPath $cachedIcon -PathType Leaf) -or
        $registered.UninstallString -notmatch ('^msiexec\.exe\s+/x\s*' + [regex]::Escape($product) + '$')) {
        throw 'Installed apps must show the publisher, cached icon and direct uninstall command.'
    }
    foreach ($file in @($exe,$shortcut,(Join-Path $dir 'LICENSE.txt'))) {
        if (!(Test-Path -LiteralPath $file -PathType Leaf)) { throw 'Missing installed component.' }
    }
    if ((Get-Item -LiteralPath $exe).VersionInfo.FileVersion -ne ($products[0].DisplayVersion + '.0')) {
        throw 'Installed executable and product versions disagree.'
    }
    $link = (New-Object -ComObject WScript.Shell).CreateShortcut($shortcut)
    if ($link.TargetPath -ne $exe) { throw 'Incorrect Start menu target.' }
    if ($registered.DisplayVersion -ne ([version](Get-Item $setup).VersionInfo.FileVersion).ToString(3)) {
        throw 'Wrong setup version.'
    }
    Test-WindowClose $setup 1602
    Test-WindowClose $exe 0
    $hash = (Get-FileHash -LiteralPath $exe).Hash
    # Each invocation extracts to a different directory. Repair must work there
    # with both an intact payload and a missing application executable.
    Invoke-CheckedProgram $setup '/repair /quiet'
    if ((Get-FileHash -LiteralPath $exe).Hash -ne $hash) { throw 'Intact repair changed the app.' }
    Remove-Item -LiteralPath $exe
    Invoke-CheckedProgram $setup '/repair /quiet'
    if ((Get-FileHash -LiteralPath $exe).Hash -ne $hash) { throw 'Repair failed.' }
    Invoke-CheckedProgram $setup '/uninstall /quiet'
    if ((Test-Path -LiteralPath $dir) -or (Test-Path -LiteralPath $shortcut) -or (Test-Path -LiteralPath $cachedIcon) -or
        (Test-Path -LiteralPath "HKLM:\SOFTWARE\Microsoft\Windows\CurrentVersion\Uninstall\$product")) {
        throw 'Setup left components or registration behind.'
    }
    Invoke-CheckedProgram $setup '/quiet'
} finally {
    if (Test-Path -LiteralPath "HKLM:\SOFTWARE\Microsoft\Windows\CurrentVersion\Uninstall\$product") {
        Invoke-CheckedProgram (Join-Path $env:SystemRoot 'System32\msiexec.exe') "/x $product /qn /norestart"
    }
}
if ((Test-Path -LiteralPath $dir) -or (Test-Path -LiteralPath $shortcut) -or
    (Test-Path -LiteralPath "HKLM:\SOFTWARE\Microsoft\Windows\CurrentVersion\Uninstall\$product")) { throw 'Incomplete uninstall.' }
'PASS Windows native install, cancellation, upgrade, launch, registration, repair and uninstall'
