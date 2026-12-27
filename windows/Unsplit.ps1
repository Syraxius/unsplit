# Read-only Windows preflight. It never mounts partitions or changes protectors.
[CmdletBinding()]
param([switch] $Json)
Set-StrictMode -Version Latest
$ErrorActionPreference = 'Stop'

function Read-RecoveryLocation {
    $output = & ($env:SystemRoot+'\System32\reagentc.exe') /info 2>$null
    if ($LASTEXITCODE -eq 0) { $output }
}

function Get-UnsplitReport([string]$PairHash) {
    $letter = $env:SystemDrive.TrimEnd(':')
    $os = Get-Partition -DriveLetter $letter
    $volume = Get-Volume -DriveLetter $letter
    $disk = Get-Disk -Number $os.DiskNumber
    if ($disk.PartitionStyle -ne 'GPT') { throw 'Only basic GPT layouts can be assessed.' }
    $parts = @(Get-Partition -DiskNumber $disk.Number | Sort-Object Offset)
    $target = -1
    $layout = @(for ($i = 0; $i -lt $parts.Count; $i++) {
        $p = $parts[$i]
        if ($p.PartitionNumber -eq $os.PartitionNumber) { $target = $i }
        [ordered]@{
            start = [long]$p.Offset
            size = [long]$p.Size
            type = ([guid]$p.GptType).ToString('D')
        }
    })
    if ($target -lt 0) { throw 'System partition was not found.' }
    $protection = 'unknown'
    try {
        $b = Get-BitLockerVolume -MountPoint $env:SystemDrive -ErrorAction Stop
        if ($b.VolumeStatus -eq 'FullyDecrypted' -and $null -ne $b.EncryptionPercentage -and $b.EncryptionPercentage -eq 0) {
            $protection = 'decrypted'
        } elseif ($b.VolumeStatus -eq 'FullyEncrypted' -and $b.ProtectionStatus -eq 'On') {
            $protection = 'protected'
        }
    } catch { $protection = 'unknown' }
    try { $secure = [bool](Confirm-SecureBootUEFI) } catch { $secure = $null }
    $off = $false
    try {
        $power = Get-ItemPropertyValue -Path 'HKLM:\SYSTEM\CurrentControlSet\Control\Power' -Name HibernateEnabled
        $off = ($power -eq 0 -and -not (Test-Path -LiteralPath ($env:SystemDrive+'\hiberfil.sys') -ErrorAction Stop))
    } catch { $off = $false }
    # A location hint only. Never infer ownership from a recovery-type GUID.
    $recovery = $null
    try {
        $locations = [regex]::Matches((Read-RecoveryLocation | Out-String),
            '(?im)\\\\\?\\GLOBALROOT\\device\\harddisk(\d+)\\partition(\d+)\\Recovery\\WindowsRE\\?\s*$')
        if ($locations.Count -eq 1 -and [int]$locations[0].Groups[1].Value -eq $disk.Number) {
            $number = [int]$locations[0].Groups[2].Value
            $entry = @($parts | Where-Object { $_.PartitionNumber -eq $number })
            if ($entry.Count -eq 1) { $recovery = [long]$entry[0].Offset }
        }
    } catch { $recovery = $null }
    $report = [ordered]@{
        schema = 'unsplit.preflight.v1'
        origin = 'windows'
        bytes = [long]$disk.Size
        partitions = $layout
        os = $target
        free = [long]$volume.SizeRemaining
        filesystem = [string]$volume.FileSystem
        healthy = ($volume.HealthStatus -eq 'Healthy' -and $disk.HealthStatus -eq 'Healthy')
        hibernation_disabled = $off
        encryption = $protection
        secure_boot = $secure
        winre_location_offset = $recovery
    }
    if ($PairHash) {
        $ids = @(@($disk) + $parts | ForEach-Object { ([guid]$_.Guid).ToString('D') })
        if ($ids -contains [guid]::Empty.ToString() -or @($ids | Sort-Object -Unique).Count -ne $ids.Count) { throw 'Invalid GPT identifiers' }
        $sha = [Security.Cryptography.SHA256]::Create()
        try {
            $data = [Text.Encoding]::ASCII.GetBytes($PairHash + ':' + ($ids -join ':'))
            $report['disk_sha256'] = [BitConverter]::ToString($sha.ComputeHash($data)).Replace('-','').ToLowerInvariant()
        } finally { $sha.Dispose() }
    }
    $report
}

if ($MyInvocation.InvocationName -eq ".") { return }
$report = Get-UnsplitReport
$text = $report | ConvertTo-Json -Depth 5
if ($Json) { $text; return }

Add-Type -AssemblyName System.Windows.Forms
Add-Type -AssemblyName System.Drawing
[Windows.Forms.Application]::EnableVisualStyles()
$form = New-Object Windows.Forms.Form
$form.Text = 'Unsplit   |   Compatibility preview'
$form.ClientSize = New-Object Drawing.Size(560,365)
$form.StartPosition = 'CenterScreen'
$form.FormBorderStyle = 'FixedDialog'
$form.MaximizeBox = $false
$form.BackColor = [Drawing.Color]::White
$form.Font = New-Object Drawing.Font('Segoe UI', 10)
$title = New-Object Windows.Forms.Label
$title.Text = 'Check this Windows installation'
$title.Font = New-Object Drawing.Font('Segoe UI Semibold', 17)
$title.SetBounds(24,20,515,42)
$info = New-Object Windows.Forms.Label
$info.SetBounds(28,78,505,210)
$info.Text = @"
Available on Windows    $([math]::Round($report.free / 1GB, 1)) GiB
Filesystem    $($report.filesystem)
BitLocker    $($report.encryption)
Secure Boot    $(if ($null -eq $report.secure_boot) { 'unknown' } else { $report.secure_boot })
Hibernation disabled    $($report.hibernation_disabled)
Windows RE location    $(if ($null -eq $report.winre_location_offset) { 'unknown' } else { 'reported on this disk' })

Read-only preview. Save the report to compare it with the Linux
inventory. Installation and partition changes are unavailable.
"@
$save = New-Object Windows.Forms.Button
$save.SetBounds(24,300,180,38)
$save.Text = 'Save report...'
$save.Add_Click({
    $dialog = New-Object Windows.Forms.SaveFileDialog
    $dialog.Filter = 'JSON report (*.json)|*.json'
    $dialog.FileName = 'unsplit-windows.json'
    if ($dialog.ShowDialog() -eq 'OK') {
        $handle = [IO.File]::Open($dialog.FileName, [IO.FileMode]::CreateNew)
        try {
            $bytes = [Text.Encoding]::UTF8.GetBytes($text)
            $handle.Write($bytes, 0, $bytes.Length)
        } finally { $handle.Dispose() }
    }
})
$form.Controls.AddRange(@($title,$info,$save))
[void]$form.ShowDialog()
