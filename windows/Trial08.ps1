# Inline in PREP08.cmd. The caller supplies fixed digests and an attempt ID.
$admin = [Security.Principal.WindowsPrincipal]::new([Security.Principal.WindowsIdentity]::GetCurrent())
if (!$admin.IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)) { throw 'Run PREP08.cmd as administrator.' }
$d = $env:UnsplitDrive
if ($d -notmatch '^[A-Z]:$' -or $d -eq 'C:' -or $env:SystemDrive -ne 'C:') { throw 'Expected USB and C drive.' }
$u = Get-Volume -DriveLetter $d[0]
$usb = Get-Disk -Number (Get-Partition -DriveLetter $d[0]).DiskNumber
if ($usb.BusType -ne 'USB' -or $u.FileSystem -ne 'FAT32' -or $u.DriveType -ne 'Removable') { throw 'Expected removable FAT32 USB.' }
function Test-Pairing {
    if ((Get-FileHash -LiteralPath ($d+'\UNSPLIT6\PAIR.ID')).Hash -ne $pair -or (Get-FileHash -LiteralPath ($d+'\EFI\BOOT\BOOTX64.EFI')).Hash -ne $loader) { throw 'Wrong USB or loader.' }
}
Test-Pairing
$dest = $d+'\ARM08.TXT'
if (Test-Path -LiteralPath $dest) { throw 'This USB is already armed. Stop.' }
if (Test-Path -LiteralPath ('C:\Unsplit-'+$token)) { throw 'Destination exists. Stop.' }
$r = Get-UnsplitReport $pair
if ($r.disk_sha256 -ne $diskHash -or $r.os -ne 2 -or $r.filesystem -ne 'NTFS' -or !$r.healthy -or $false -ne $r.secure_boot) { throw 'Unexpected disk, health or firmware state.' }
if ($r.free -lt 168GB) { throw ('Free another ' + [Math]::Ceiling((168GB-$r.free)/1GB) + ' GiB on C drive.') }
if ($r.encryption -ne 'decrypted' -or $r.dirty -isnot [bool] -or $r.dirty -or $r.secure_boot -isnot [bool]) { throw 'Need fully decrypted, clean Windows volume.' }
if (!$r.hibernation_disabled) {
    & ($env:SystemRoot+'\System32\powercfg.exe') /hibernate off
    if ($LASTEXITCODE -ne 0 -or !(Get-UnsplitReport $pair).hibernation_disabled) { throw 'Cannot confirm hibernation off.' }
}
Test-Pairing
$data = $token + ' ' + [DateTimeOffset]::UtcNow.ToUnixTimeSeconds()
$stream = [IO.File]::Open($dest,'CreateNew','Write','None')
try {
    $bytes = [Text.Encoding]::ASCII.GetBytes($data)
    $stream.Write($bytes,0,$bytes.Length)
    $stream.Flush($true)
} finally { $stream.Dispose() }
if ([IO.File]::ReadAllText($dest) -cne $data) { throw 'USB readback failed.' }
Write-Host 'READY 08. Save work. Fully shut down Windows. Boot this USB once within 24 hours on AC power.'
