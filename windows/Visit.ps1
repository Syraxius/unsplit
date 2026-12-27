# Appended to the collector by diagnostic/visit.py. Only the report goes to USB.
$admin = [Security.Principal.WindowsPrincipal]::new([Security.Principal.WindowsIdentity]::GetCurrent())
if (!$admin.IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)) { throw 'Run CHECK07.cmd as administrator.' }
$drive = $env:UnsplitDrive
if ($drive -notmatch '^[A-Z]:$' -or $drive -eq $env:SystemDrive) { throw 'Use the paired USB drive.' }
$u = Get-Volume -DriveLetter $drive[0]
$part = Get-Partition -DriveLetter $drive[0]
$usb = Get-Disk -Number $part.DiskNumber
if ($usb.BusType -ne 'USB' -or $u.FileSystem -ne 'FAT32' -or $u.DriveType -ne 'Removable') { throw 'Expected removable FAT32 USB.' }
$folder = $drive + '\UNSPLIT6\'
$dest = $folder + 'WINDOWS.JSON'
if ([IO.File]::Exists($dest)) { throw 'Report already present. Keep it for Mint.' }
function Read-Digest($name,$length) {
    $file = $folder + $name
    if ([IO.FileInfo]::new($file).Length -ne $length) { throw 'Wrong file size.' }
    (Get-FileHash -LiteralPath $file -Algorithm SHA256).Hash.ToLowerInvariant()
}
if ((Read-Digest 'PAIR.ID' 32) -cne $pair) { throw 'Wrong USB pairing.' }
Write-Host 'Reading Windows status and hashing the 512 MiB test image...'
$r = Get-UnsplitReport $pair
$r['pair_sha256'] = $pair
$r['captured_utc'] = [DateTimeOffset]::UtcNow.ToUnixTimeSeconds()
$r['dirty'] = $null
try {
    $v = @(Get-CimInstance Win32_Volume | Where-Object { $_.DriveLetter -eq $env:SystemDrive })
    if ($v.Count -eq 1 -and $v[0].DirtyBitSet -is [bool]) { $r['dirty'] = $v[0].DirtyBitSet }
} catch {}
if ($r.encryption -eq 'unknown' -and !(Get-Command Get-BitLockerVolume -ErrorAction SilentlyContinue)) {
    try {
        $b = @(Get-CimInstance -Namespace 'root\CIMV2\Security\MicrosoftVolumeEncryption' -ClassName Win32_EncryptableVolume | Where-Object { $_.DriveLetter -eq $env:SystemDrive })
        if ($b.Count -eq 1) {
            $s = Invoke-CimMethod -InputObject $b[0] -MethodName GetConversionStatus
            if ($s.ReturnValue -eq 0 -and $s.ConversionStatus -eq 0 -and $s.EncryptionPercentage -eq 0) { $r.encryption = 'decrypted' }
        }
    } catch {}
}
$r['pool_sha256'] = Read-Digest 'POOL.IMG' 536870912
$json = $r | ConvertTo-Json -Depth 5 -Compress
if ((Read-Digest 'PAIR.ID' 32) -cne $pair) { throw 'USB changed.' }
$stream = [IO.File]::Open($dest,'CreateNew','Write','None')
try {
    $bytes = [Text.Encoding]::UTF8.GetBytes($json)
    $stream.Write($bytes,0,$bytes.Length)
    $stream.Flush($true)
} finally { $stream.Dispose() }
if ([IO.File]::ReadAllText($dest) -cne $json) { throw 'Readback failed.' }
Write-Host 'Encryption' $r.encryption '  Dirty' $r.dirty '  Hibernation disabled' $r.hibernation_disabled
Write-Host 'Report verified on USB. Close this window, safely eject and restart into Mint.'
