# Exercise the actual generated command in an isolated Linux tmpdir under pwsh.
param([string]$Mode)
$ErrorActionPreference = 'Stop'
if ([Environment]::OSVersion.Platform -ne 'Unix') { throw 'Linux fixtures only' }
$env:SystemDrive = 'Q:'
$env:SystemRoot = 'Q:\Missing'
$env:UnsplitDrive = 'U:'
if ($Mode -eq 'system') { $env:UnsplitDrive = 'Q:' }
function Get-Volume($DriveLetter) {
    if ($DriveLetter -eq 'U') { return @{FileSystem='FAT32';DriveType='Removable'} }
    @{FileSystem='NTFS';HealthStatus='Healthy';SizeRemaining=200GB}
}
function Get-Partition($DriveLetter,$DiskNumber) {
    if ($DriveLetter -eq 'U') { return @{DiskNumber=9} }
    if ($DriveLetter -eq 'Q') { return @{PartitionNumber=3; DiskNumber=0} }
    Get-Content -Raw layout.json | ConvertFrom-Json | Sort-Object Offset -Descending
}
function Get-Disk($Number) {
    if ($Number -eq 9) {
        if ($Mode -eq 'wrong_bus') { return @{BusType='SATA'} }
        return @{BusType='USB'}
    }
    @{Number=0;Guid='{AAAAAAAA-DEAD-BEEF-0000-000000000001}';PartitionStyle='GPT';Size=1TB;HealthStatus='Healthy'}
}
function Confirm-SecureBootUEFI { $false }
function Get-ItemPropertyValue { 0 }
function Test-Path { $Mode -eq 'hibernating' }
function Get-CimInstance($ClassName,$Namespace) {
    if ($Mode -eq 'missing') { throw 'unknown' }
    @{DriveLetter='Q:'; DirtyBitSet=($Mode -eq 'dirty')}
}
function Invoke-CimMethod { @{ReturnValue=0; ConversionStatus=0; EncryptionPercentage=0} }
if ($Mode -ne 'fallback') {
    function Get-BitLockerVolume { @{VolumeStatus='FullyDecrypted';EncryptionPercentage=0} }
}
# These ordinary Linux filenames contain literal backslashes.
function Get-FileHash($LiteralPath,$Algorithm) {
    $file = [IO.File]::OpenRead($LiteralPath)
    try { @{Hash=[Convert]::ToHexString([Security.Cryptography.SHA256]::HashData($file))} }
    finally { $file.Dispose() }
}
$body = (Get-Content CHECK07.cmd)[5].Split([char]34)[3]
[void][scriptblock]::Create($body)
# Only Windows token checks are unavailable here. Keep all storage guards.
$body = $body.Remove($body.IndexOf('$admin ='), $body.IndexOf('$drive =') - $body.IndexOf('$admin ='))
& ([scriptblock]::Create($body))
