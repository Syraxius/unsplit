# Feed the installed collector synthetic Windows storage results for a Linux import.
param([Parameter(Mandatory=$true)][string]$App)
Set-StrictMode -Version Latest
$ErrorActionPreference = 'Stop'
$example = Get-Content -LiteralPath (Join-Path $App 'sample-windows.json') -Raw | ConvertFrom-Json
$env:SystemDrive = 'Q:'
$entries = @()
foreach ($p in $example.partitions) {
    $entries += [pscustomobject]@{
        Offset=$p.start; Size=$p.size; GptType=$p.type; PartitionNumber=$entries.Count+1; DiskNumber=0
    }
}
function Get-Partition($DriveLetter,$DiskNumber) {
    if ($DriveLetter -eq 'Q') { return $entries[$example.os] }
    $entries | Sort-Object Offset -Descending
}
function Get-Disk { @{ Number=0; PartitionStyle='GPT'; Size=$example.bytes; HealthStatus='Healthy' } }
function Get-Volume { @{ FileSystem='NTFS'; HealthStatus='Healthy'; SizeRemaining=$example.free } }
function Get-BitLockerVolume { @{ VolumeStatus='FullyDecrypted'; EncryptionPercentage=0 } }
function Get-ItemPropertyValue { 0 }
function Test-Path { $false }
function Confirm-SecureBootUEFI { $false }
. (Join-Path $App 'Unsplit.ps1')
function Read-RecoveryLocation { '\\?\GLOBALROOT\device\harddisk0\partition4\Recovery\WindowsRE' }
Get-UnsplitReport | ConvertTo-Json -Depth 5
