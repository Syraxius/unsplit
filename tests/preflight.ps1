# Test the JSON collector without reading firmware, registry, volumes or device IDs.
Set-StrictMode -Version Latest
$ErrorActionPreference = 'Stop'
$env:SystemDrive = 'Q:'
$items = @(0,1 | ForEach-Object {
    [pscustomobject]@{DiskNumber=1; PartitionNumber=$_+1; Offset=($_+1)*1GB
        Size=1GB; GptType='{EBD0A0A2-B9E5-4433-87C0-68B6B72699C7}'}
})
function Get-Partition($DriveLetter, $DiskNumber) {
    if ($DriveLetter -eq 'Q') { $items[1] } else { $items[1]; $items[0] }
}
function Get-Disk { @{Number=1; PartitionStyle='GPT'; Size=4GB; HealthStatus='Healthy'} }
function Get-Volume { @{SizeRemaining=500MB; FileSystem='NTFS'; HealthStatus='Healthy'} }
function Get-BitLockerVolume {
    if (!$state) { throw 'denied' }
    $state
}
function Confirm-SecureBootUEFI { $false }
function Get-ItemPropertyValue { 0 }
function Test-Path { $hiberfile }
. "$PSScriptRoot/../windows/Unsplit.ps1"
function Read-RecoveryLocation { $testlocation }
$testlocation = "\\?\GLOBALROOT\device\harddisk1\partition1\Recovery\WindowsRE"
function Read-Preview {
    Get-UnsplitReport | ConvertTo-Json -Depth 5 | ConvertFrom-Json
}
$state = @{VolumeStatus='FullyDecrypted'; EncryptionPercentage=0}
$hiberfile = $false
$r = Read-Preview
if ($r.winre_location_offset -ne 1GB -or $r.encryption -ne 'decrypted' -or $r.os -ne 1 -or $r.partitions[0].start -ne 1GB -or
    $r.partitions[1].type -cne 'ebd0a0a2-b9e5-4433-87c0-68b6b72699c7' -or
    !$r.healthy -or !$r.hibernation_disabled -or $r.secure_boot -or $r.free -ne 500MB) { throw 'bad report' }
$state = @{VolumeStatus='FullyEncrypted'; ProtectionStatus='On'}
if ((Read-Preview).encryption -ne 'protected') { throw 'missed BitLocker' }
$testlocation = "unknown"
if ($null -ne (Read-Preview).winre_location_offset) { throw "ambiguous WinRE" }
$state.ProtectionStatus = 'Off'
if ((Read-Preview).encryption -ne 'unknown') { throw 'suspended' }
$state = $null
$hiberfile = $true
$r = Read-Preview
if ($r.hibernation_disabled -or $r.encryption -ne 'unknown') { throw 'unsafe default' }
$env:SystemRoot = "Q:\Unsplit-Nonexistent"
$raw = & "$PSScriptRoot/../windows/Unsplit.ps1" -Json | ConvertFrom-Json
if ($raw.schema -ne 'unsplit.preflight.v1' -or $raw.encryption -ne 'unknown') { throw 'bad JSON' }
'PASS Windows collector with simulated storage and firmware cmdlets'
$parsed = 0
foreach ($line in (Get-Content -LiteralPath "$PSScriptRoot/../research/bitlocker/probe.cmd")) {
    if ($line -match '^powershell -NoProfile -Command "(.*)"$') {
        [void][scriptblock]::Create($Matches[1])
        $parsed++
    }
}
if ($parsed -lt 6) { throw 'Windows probe commands missing' }
'PASS Windows guest PowerShell syntax'
