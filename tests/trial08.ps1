# Run the flattened PowerShell in Linux. No Windows APIs or real device access.
param([string]$Mode)
$ErrorActionPreference = 'Stop'
if ([Environment]::OSVersion.Platform -ne 'Unix') { throw 'Linux fixtures only' }
$env:SystemDrive = 'C:'
$env:SystemRoot = 'C:\Missing'
$env:UnsplitDrive = 'U:'
$script:off = $false
function Get-Volume($DriveLetter) {
    if ($DriveLetter -eq 'U') { return @{FileSystem='FAT32'; DriveType='Removable'} }
    $size = if ($Mode -eq 'space') { 168GB - 1 } else { 168GB }
    @{FileSystem='NTFS'; HealthStatus='Healthy'; SizeRemaining=$size}
}
function Get-Partition($DriveLetter,$DiskNumber) {
    if ($DriveLetter -eq 'U') { return @{DiskNumber=9} }
    if ($DriveLetter -eq 'C') { return @{PartitionNumber=3; DiskNumber=0} }
    Get-Content -Raw layout.json | ConvertFrom-Json | Sort-Object Offset -Descending
}
function Get-Disk($Number) {
    if ($Number -eq 9) { return @{BusType='USB'} }
    $guid = if ($Mode -eq 'disk') { [guid]::NewGuid() } else { '{AAAAAAAA-DEAD-BEEF-0000-000000000001}' }
    @{Number=0;Guid=$guid;PartitionStyle='GPT';Size=1TB;HealthStatus='Healthy'}
}
function Confirm-SecureBootUEFI { $Mode -eq 'firmware' }
function Get-ItemPropertyValue { [int](!$script:off) }
function Test-Path($LiteralPath) {
    [IO.File]::Exists($LiteralPath) -or ($Mode -eq 'partial' -and $LiteralPath.StartsWith('C:\Unsplit-'))
}
function Get-CimInstance($ClassName,$Namespace) {
    if ($Mode -eq 'unknown') { throw 'unknown' }
    @{DriveLetter='C:'; DirtyBitSet=($Mode -eq 'dirty')}
}
function Get-BitLockerVolume {
    if ($Mode -eq 'protected') { return @{VolumeStatus='FullyEncrypted';ProtectionStatus='On'} }
    @{VolumeStatus='FullyDecrypted';EncryptionPercentage=0}
}
function Get-FileHash($LiteralPath) {
    @{Hash=[Convert]::ToHexString([Security.Cryptography.SHA256]::HashData([IO.File]::ReadAllBytes($LiteralPath)))}
}
$body = (Get-Content PREP08.cmd | Where-Object { $_ -match ' -Command "' }).Split([char]34)[3]
[void][scriptblock]::Create($body)
$body = $body.Remove($body.IndexOf('$admin ='), $body.IndexOf('$d = $env:UnsplitDrive') - $body.IndexOf('$admin ='))
$body = $body.Replace('& ($env:SystemRoot+''\System32\powercfg.exe'') /hibernate off',
    '[IO.File]::WriteAllText("power-called","yes");$script:off=($Mode -ne "hibernate");$LASTEXITCODE=0')
& ([scriptblock]::Create($body))
