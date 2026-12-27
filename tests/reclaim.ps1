# In-memory devices only. Refuse to run where the Windows disk tools exist.
$ErrorActionPreference='Stop'
Set-StrictMode -Version Latest
if ($env:OS -eq 'Windows_NT' -or (Get-Command Get-Partition -ErrorAction SilentlyContinue)) { throw 'Use the isolated Linux build environment.' }
. "$PSScriptRoot/../installer/Reclaim.ps1"
$types='c12a7328-f81f-11d2-ba4b-00a0c93ec93b','e3c9e316-0b5c-4db8-817d-f92df00215ae',
    'ebd0a0a2-b9e5-4433-87c0-68b6b72699c7','de94bba4-06d1-4d40-a16a-bfd50179d6ac',
    '0fc63daf-8483-4772-8e79-3d69d8477de4','ebd0a0a2-b9e5-4433-87c0-68b6b72699c7','de94bba4-06d1-4d40-a16a-bfd50179d6ac'
$diskId=[guid]::NewGuid().ToString()
$fields=@($diskId)
$position=1MB
$original=@(for ($i=0;$i -lt 7;$i++) {
    $size=@(260MB,16MB,600GB,1200MB,240GB,26GB,260MB)[$i]
    $p=[pscustomobject]@{DiskNumber=77; PartitionNumber=$i+1; Offset=$position; Size=$size;
        Guid=[guid]::NewGuid().ToString(); GptType=$types[$i]; DriveLetter=$(if ($i -eq 2) {'C'} else {''})}
    $fields+=@($p.Guid,$p.GptType,$position,$size)
    $position+=$size
    if ($i -eq 4) { $position+=1050MB }
    $p
})
$expected=[Convert]::ToHexString([Security.Cryptography.SHA256]::HashData([Text.Encoding]::ASCII.GetBytes(($fields -join ':')))).ToLowerInvariant()
$profile=Get-ReclaimProfile $original $diskId $expected
if ($profile.Size -ne (840GB-848MB) -or $profile.Length -ne 2GB -or $profile.Start -ne ($original[2].Offset+$profile.Size) -or ($profile.Start+$profile.Length+1050MB) -ne $original[5].Offset) { throw 'Wrong recovery boundary' }
foreach ($i in 0..6) {
    $original[$i].Offset++
    $rejected=$false
    try { Get-ReclaimProfile $original $diskId $expected } catch { $rejected=$true }
    if (!$rejected) { throw 'Accepted changed partition' }
    $original[$i].Offset--
}

function FakeInventory($Vendor) {
    [pscustomobject]@{Remaining=550MB; Files=@{
        'winre.wim'=@{Hash='correct';Path='winre.wim'}
        'ReCustomization.xml'=@{Hash=$Vendor;Path='ReCustomization.xml'}
        'ReAgent.xml'=@{Hash='registration';Path='ReAgent.xml'}
    }}
}
function Expect-Rejection($Action,$Pattern) {
    try { & $Action; throw 'Unexpected acceptance' } catch {
        if ($_.Exception.Message -notlike $Pattern) { throw }
    }
}
if ((Get-OemToolState '<WindowsRE><OemTool state="1"/></WindowsRE>') -ne 'enabled' -or
    (Get-OemToolState '<WindowsRE><OemTool state="0"/></WindowsRE>') -ne 'disabled' -or
    (Get-OemToolState '<WindowsRE/>') -ne 'unknown' -or
    (Get-OemToolState '<WindowsRE><OemTool state="1"/><OemTool state="0"/></WindowsRE>') -ne 'unknown') {
    throw 'Ambiguous OEM registration'
}
& {
    $journal=@{}
    $journal | Add-Member ScriptMethod SetValue { param($key,$value) $this[$key]=$value }
    $journal | Add-Member ScriptMethod Flush {}
    function Join-Path($Path,$ChildPath) { 'online' }
    function Get-Content($LiteralPath,[switch]$Raw,$ErrorAction) {
        if ($LiteralPath -eq 'online') { return '<WindowsRE><OemTool state="1"/></WindowsRE>' }
        if ($LiteralPath -ne 'test/ReAgent.xml') {throw 'wrong file'}
        return '<WindowsRE><OemTool state="0"/></WindowsRE>'
    }
    $files=FakeInventory 'vendor'
    $files | Add-Member NoteProperty Root 'test/'
    Write-OemRegistration $files Registered
    if ($journal.OemToolRegistered -ne 'enabled/disabled') { throw 'OEM registration change missed' }
}
$a=FakeInventory 'vendor'
$b=FakeInventory 'vendor'
$b.Files['ReAgent.xml'].Hash='new-registration'
Compare-RecoveryFiles $a $b
$b.Remaining=299MB
Expect-Rejection { Compare-RecoveryFiles $a $b } 'Replacement WinRE needs*'
$b.Remaining=750MB
$b.Files.Remove('ReCustomization.xml')
Expect-Rejection { Compare-RecoveryFiles $a $b } 'Recovery file set changed*'
# A volume with an OEM WIM and recognized companion files. No real volume or PS drive.
& {
    $rootPath='\\?\Volume{00000000-0000-0000-0000-000000000000}\'
    function Get-Volume($Partition) { @{ HealthStatus='Healthy';Path=$rootPath;FileSystem='NTFS';SizeRemaining=58MB } }
    function Get-ChildItem($LiteralPath,[switch]$Force,$ErrorAction) {
        if($LiteralPath -eq $rootPath) {
            @{Name='Recovery';PSIsContainer=$true;Attributes=16}
            @{Name='$WINRE_BACKUP_PARTITION.MARKER';PSIsContainer=$false;Attributes=2;Length=0}
        } elseif($LiteralPath -eq $rootPath+'Recovery\') {
            @{Name='WindowsRE';PSIsContainer=$true;Attributes=16}
            if ($haveLogs) { @{Name='Logs';PSIsContainer=$true;Attributes=$logFlags} }
        } elseif($LiteralPath -eq $rootPath+'Recovery\Logs\') {
            if (!$haveLogs) { throw 'Unexpected lookup of absent logs' }
            foreach ($name in $logNames) {
                @{Name=$name;PSIsContainer=$false;Attributes=32;Length=1354}
            }
        } else {
            foreach ($name in $names) {
                $size=if($name -eq 'winre.wim'){1096MB}else{100}
                @{Name=$name; PSIsContainer=$false; Attributes=$flags; Length=$size}
            }
        }
    }
    function Get-Item($LiteralPath,$Stream,[switch]$Force,$ErrorAction) { @{Stream=':$DATA'};if ($extra){@{Stream=':other'}} }
    function Get-FileHash($LiteralPath,$Algorithm,$ErrorAction) { @{Hash='A'*64} }
    $names=@('winre.wim','ReAgent.xml','boot.sdi','SrSettings.ini','ReCustomization.xml')
    $flags=2
    $extra=$false
    $haveLogs=$false
    $inventory=Get-RecoveryInventory $original[3] 2GB
    if ($inventory.Files.Count -ne 6) { throw 'Wrong inventory' }
    $haveLogs=$true
    $logFlags=16
    $logNames=@('Reload.xml')
    $withLogs=Get-RecoveryInventory $original[3] 2GB
    if ($withLogs.Files.Count -ne 7 -or $withLogs.Files['Reload.xml'].Path -ne 'Recovery\Logs\Reload.xml') { throw 'Missing recovery log' }
    $logFlags=1040
    Expect-Rejection { Get-RecoveryInventory $original[3] 2GB } 'A recovery path is redirected*'
    $logFlags=16
    $logNames=@('Reload.xml','Unknown.xml')
    Expect-Rejection { Get-RecoveryInventory $original[3] 2GB } 'Unknown or duplicate recovery file*'
    $logNames=@()
    Expect-Rejection { Get-RecoveryInventory $original[3] 2GB } 'Unrecognized recovery log folder*'
    $haveLogs=$false
    Expect-Rejection { Get-RecoveryInventory $original[3] 1171MB } 'Replacement recovery volume*'
    $flags=1024
    Expect-Rejection { Get-RecoveryInventory $original[3] 2GB } 'A recovery path is redirected*'
    $flags=0
    $extra=$true
    Expect-Rejection { Get-RecoveryInventory $original[3] 2GB } 'Unrecognized recovery data stream*'
    $extra=$false
    $names+='FactoryReset.bin'
    Expect-Rejection { Get-RecoveryInventory $original[3] 2GB } 'Unknown or duplicate recovery file*'
    $names=@('winre.wim','boot.sdi')
    Expect-Rejection { Get-RecoveryInventory $original[3] 2GB } 'Incomplete Windows Recovery*'
}

function Join-Path($Path,$ChildPath) { "simulated" }
function Record([string]$Name) {
    $script:log+=$Name
    if ($Name -eq $script:fail) { throw "injected $Name" }
}
function Get-Partition($DiskNumber,$PartitionNumber,$DriveLetter) {
    if ($DriveLetter) { return ($script:map | Where-Object DriveLetter -eq $DriveLetter) }
    if ($DiskNumber -ne 77) { throw 'Wrong disk' }
    if ($PartitionNumber) { $script:map | Where-Object PartitionNumber -eq $PartitionNumber }
    else { $script:map }
}
function Write-ReclaimStep($Step) { $script:last=$Step }
function Write-OemRegistration($Inventory,$Stage) { Record ('oem-'+$Stage) }
function Start-Sleep($Milliseconds) {
    if ($Milliseconds -le 0 -or $Milliseconds -gt 15000) { throw 'Invalid DiskPart delay' }
    Record 'wait'
}
function Invoke-RecoveryCommand($Arguments) { Record $Arguments[0] }
function Get-FileHash($LiteralPath,$Algorithm) {
    if ($script:fail -eq 'bad-hash') { return @{Hash='other'} }
    @{Hash='correct'}
}
function Remove-Partition($InputObject,$Confirm) {
    if ($InputObject.Guid -ne $original[4].Guid) { throw 'Wrong source' }
    Record 'delete-mint'
    $script:map=@($script:map | Where-Object Guid -ne $InputObject.Guid)
}
function New-Partition($DiskNumber,$Size,$Offset,[switch]$AssignDriveLetter) {
    Record 'create-winre'
    $p=[pscustomobject]@{DiskNumber=$DiskNumber;PartitionNumber=5;Offset=$Offset;Size=$Size;
        Guid=[guid]::NewGuid().ToString();GptType=$types[2];DriveLetter='T'}
    $script:map+=$p
    $p
}
function Format-Volume($Partition,$FileSystem,$NewFileSystemLabel,$Confirm) {
    if ($Partition.Guid -in $original.Guid) { throw 'Formatting an original partition' }
    Record 'format'
}
function Save-RecoveryFiles($Inventory) { Record 'backup'; $Inventory }
function Copy-RecoveryFiles($Inventory,$Root,$Backup) { Record 'copy' }
function Get-RecoveryInventory($Partition,$TargetSize) {
    Record 'read-back'
    if ($script:fail -eq 'wrong-xml') { return FakeInventory 'changed' }
    FakeInventory 'vendor'
}
function Remove-PartitionAccessPath($DiskNumber,$PartitionNumber,$AccessPath) {}
function Set-Partition($DiskNumber,$PartitionNumber,$GptType) { $script:map[-1].GptType=$GptType }
function Invoke-RecoveryDiskPart($Partition,$Operation) {
    Record $Operation
    if ($Operation -eq 'remove') {
        if ($Partition.Guid -ne $original[3].Guid) { throw 'Wrong WinRE' }
        $script:map=@($script:map | Where-Object Guid -ne $Partition.Guid)
    }
}
function Assert-RecoveryLocation($Partition) {
    if ($Partition.Guid -eq $original[3].Guid) { Record 'old-location';return }
    if ($Partition.Guid -in $original.Guid) { throw 'Wrong registered recovery' }
    Record 'location'
}
function Get-PartitionSupportedSize($DriveLetter) { @{SizeMax=840GB} }
function Resize-Partition($DriveLetter,$Size,$Confirm) {
    Record 'resize'
    $script:map[2].Size=$Size
}
function Get-Volume($DriveLetter) { @{HealthStatus='Healthy'} }
$sequence='backup','oem-Before','old-location','/disable','delete-mint','create-winre','format','copy','/setreimage','protect','/enable','location','read-back','oem-Registered','wait','location','remove','resize','location','read-back','oem-Final'
foreach ($failure in ($sequence + @('bad-hash','wrong-xml','none'))) {
    $script:map=@($original | ForEach-Object { $_.PSObject.Copy() })
    $script:log=@()
    $script:fail=$failure
    $script:last=''
    try {
        Invoke-ReclaimLayout $script:map $profile (FakeInventory 'vendor')
        if ($failure -ne 'none' -or $script:last -ne 'Completed' -or ($script:log -join ',') -ne ($sequence -join ',')) { throw 'Unexpected execution order' }
    } catch {
        if ($failure -eq 'bad-hash' -and $script:log.Count -eq 4 -and $_.Exception.Message -like 'WinRE staging failed*') { continue }
        if ($failure -eq 'wrong-xml' -and 'remove' -notin $script:log -and $_.Exception.Message -like 'Recovery image or customization changed*') { continue }
        if ($_.Exception.Message -ne "injected $failure" -or $script:log[-1] -ne $failure) { throw }
    }
}
'PASS recovery layout, protected offsets, action order, changed WIM and step failures using simulated storage'
