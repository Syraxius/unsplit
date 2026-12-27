# Windows-only disk adapter, embedded only in the paired application.
# Loading these definitions performs no I/O. Entry requires the application's
# acceptance checks and separate authorization for qualified use or a paired trial.
function Assert-ReclaimCondition($Condition, [string] $Reason) {
    if (!$Condition) { throw $Reason }
}

function Get-ReclaimProfile([object[]] $Parts, [string] $DiskId, [string] $Expected) {
    $types = @('c12a7328-f81f-11d2-ba4b-00a0c93ec93b','e3c9e316-0b5c-4db8-817d-f92df00215ae',
        'ebd0a0a2-b9e5-4433-87c0-68b6b72699c7','de94bba4-06d1-4d40-a16a-bfd50179d6ac',
        '0fc63daf-8483-4772-8e79-3d69d8477de4','ebd0a0a2-b9e5-4433-87c0-68b6b72699c7','de94bba4-06d1-4d40-a16a-bfd50179d6ac')
    Assert-ReclaimCondition ($Parts.Count -eq 7) 'Unexpected partition count.'
    $fields = @(([guid]$DiskId).ToString('D'))
    for ($n=0; $n -lt 7; $n++) {
        $p = $Parts[$n]
        Assert-ReclaimCondition ($p.PartitionNumber -eq ($n+1) -and ([guid]$p.GptType).ToString('D') -eq $types[$n]) 'Unexpected GPT order.'
        $fields += @(([guid]$p.Guid).ToString('D'),$types[$n],[string]$p.Offset,[string]$p.Size)
    }
    $hasher = [Security.Cryptography.SHA256]::Create()
    try {
        $digest = [BitConverter]::ToString($hasher.ComputeHash([Text.Encoding]::ASCII.GetBytes(($fields -join ':')))).Replace('-','').ToLowerInvariant()
    } finally { $hasher.Dispose() }
    Assert-ReclaimCondition ($digest -ceq $Expected) 'Partition identities or sizes changed.'
    $c,$old,$mint = $Parts[2..4]
    Assert-ReclaimCondition ($c.DriveLetter -eq 'C' -and ($c.Offset+$c.Size) -eq $old.Offset -and
        ($old.Offset+$old.Size) -eq $mint.Offset -and $mint.Size -gt $old.Size -and
        ($mint.Offset+$mint.Size) -le $Parts[5].Offset -and $old.Size -ge 1GB -and
        ($old.Size % 1MB) -eq 0 -and ($mint.Size % 1MB) -eq 0) 'Cannot move recovery within the original Mint range.'
    # Matches the layout pinned by diagnostic/migration_kit.py in paired-v2.
    $length=[Math]::Max([int64]2GB,[int64]$old.Size)
    Assert-ReclaimCondition ($mint.Size -gt $length) 'Mint is too small for a replacement recovery volume.'
    $start=$mint.Offset+$mint.Size-$length
    [pscustomobject]@{ Size=$start-$c.Offset; Start=$start; Length=$length; Type=$types[3] }
}

function Assert-RecoveryLocation($Partition) {
    $result = & "$env:SystemRoot\System32\reagentc.exe" /info
    $locations = [regex]::Matches(($result -join [Environment]::NewLine),'(?i)harddisk(\d+)\\partition(\d+)\\Recovery\\WindowsRE(?=\s|$)')
    Assert-ReclaimCondition ($LASTEXITCODE -eq 0 -and $locations.Count -eq 1 -and
        [int]$locations[0].Groups[1].Value -eq $Partition.DiskNumber -and
        [int]$locations[0].Groups[2].Value -eq $Partition.PartitionNumber) 'Windows did not confirm the registered WinRE location.'
    # Disk partition numbers and \Device\HarddiskVolume numbers are unrelated.
    # Check both BCD ramdisk references against the NT volume name.
    $ids=[regex]::Matches(($result -join ' '),'(?i)[a-f0-9]{8}-(?:[a-f0-9]{4}-){3}[a-f0-9]{12}')
    Assert-ReclaimCondition ($ids.Count -eq 1 -and [guid]$ids[0].Value -ne [guid]::Empty) 'Missing or ambiguous WinRE boot identifier.'
    $rid='{'+$ids[0].Value+'}'
    $current=& "$env:SystemRoot\System32\bcdedit.exe" /enum '{current}'
    Assert-ReclaimCondition ($LASTEXITCODE -eq 0 -and ($current -join ' ').Contains($rid)) 'Windows boot configuration does not reference this recovery environment.'
    $boot=& "$env:SystemRoot\System32\bcdedit.exe" /enum $rid
    Assert-ReclaimCondition ($LASTEXITCODE -eq 0) 'Cannot read recovery boot configuration.'
    $vol=(Get-Volume -Partition $Partition).Path
    Assert-ReclaimCondition ($vol -match '^\\\\\?\\(Volume\{[0-9A-Fa-f-]{36}\})\\$') 'Cannot resolve recovery volume.'
    $name=$Matches[1]
    if (!('WinRE.UnsplitVolume' -as [type])) {
        Add-Type -Name UnsplitVolume -Namespace WinRE -MemberDefinition '[System.Runtime.InteropServices.DllImport("kernel32.dll",CharSet=System.Runtime.InteropServices.CharSet.Unicode)] public static extern uint QueryDosDevice(string name,System.Text.StringBuilder target,int length);'
    }
    $target=New-Object Text.StringBuilder 1024
    Assert-ReclaimCondition ([WinRE.UnsplitVolume]::QueryDosDevice($name,$target,$target.Capacity) -gt 0) 'Cannot resolve recovery device.'
    $path='['+$target.ToString()+']\Recovery\WindowsRE\Winre.wim'
    Assert-ReclaimCondition (@($boot | Where-Object { $_.IndexOf($path,[StringComparison]::OrdinalIgnoreCase) -ge 0 }).Count -eq 2) 'Recovery boot configuration points to another volume.'
}

function Get-ExactPartition($Original) {
    $p=Get-Partition -DiskNumber $Original.DiskNumber -PartitionNumber $Original.PartitionNumber
    Assert-ReclaimCondition ($p.Guid -eq $Original.Guid -and $p.GptType -eq $Original.GptType -and
        $p.Size -eq $Original.Size -and $p.Offset -eq $Original.Offset) 'Partition changed during reclamation.'
    $p
}

function Invoke-RecoveryDiskPart($Partition,[ValidateSet('protect','remove')]$Operation) {
    $p=Get-ExactPartition $Partition
    Assert-ReclaimCondition (([guid]$p.GptType).ToString('D') -eq 'de94bba4-06d1-4d40-a16a-bfd50179d6ac') 'Wrong recovery type.'
    $command = if ($Operation -eq 'protect') { 'gpt attributes=0x8000000000000001' } else { 'delete partition override' }
    $file = Join-Path ([Environment]::SystemDirectory) ('unsplit-'+[guid]::NewGuid().ToString('N')+'.txt')
    $stream = [IO.File]::Open($file,'CreateNew','Write','Read')
    try {
        $script = @("select disk $([int]$p.DiskNumber)","select partition $([int]$p.PartitionNumber)",$command,'exit','') -join [Environment]::NewLine
        $data = [Text.Encoding]::ASCII.GetBytes($script)
        $stream.Write($data,0,$data.Length)
        $stream.Flush($true)
        $stream.Dispose()
        & "$env:SystemRoot\System32\diskpart.exe" /s $file | Out-Null
        Assert-ReclaimCondition ($LASTEXITCODE -eq 0) 'Windows did not complete the recovery partition operation.'
    } finally {
        $stream.Dispose()
        [IO.File]::Delete($file)
    }
}

function Get-RecoveryInventory($Partition,[long]$TargetSize) {
    $volume=Get-Volume -Partition $Partition
    Assert-ReclaimCondition ($volume.FileSystem -eq 'NTFS' -and $volume.HealthStatus -eq 'Healthy' -and
        $volume.Path -match '^\\\\\?\\Volume\{[0-9A-Fa-f-]{36}\}\\$') 'Unsupported or unhealthy Windows Recovery volume.'
    $root=$volume.Path
    $files=@{}
    $logs=$false
    $nodes=@(
        @{Prefix=''; Dirs=@('Recovery','System Volume Information','$RECYCLE.BIN'); Files=@('$WINRE_BACKUP_PARTITION.MARKER')},
        @{Prefix='Recovery\'; Dirs=@('WindowsRE','Logs'); Files=@()},
        @{Prefix='Recovery\WindowsRE\'; Dirs=@(); Files=@('Winre.wim','ReAgent.xml','boot.sdi','ReCustomization.xml','SrSettings.ini')},
        @{Prefix='Recovery\Logs\'; Dirs=@(); Files=@('Reload.xml')}
    )
    foreach ($node in $nodes) {
        # The first recovery boot can add this folder. Only descend after
        # inspecting the directory entry in its parent, including reparse flags.
        if ($node.Prefix -eq 'Recovery\Logs\' -and !$logs) { continue }
        foreach ($entry in Get-ChildItem -LiteralPath ($root+$node.Prefix) -Force -ErrorAction Stop) {
            Assert-ReclaimCondition (!($entry.Attributes -band [IO.FileAttributes]::ReparsePoint)) 'A recovery path is redirected. Keep this partition.'
            if ($entry.PSIsContainer) {
                Assert-ReclaimCondition ($entry.Name -in $node.Dirs) 'Unknown recovery folder. Keep this partition.'
                if ($entry.Name -eq 'Logs') { $logs=$true }
                continue
            }
            Assert-ReclaimCondition ($entry.Name -in $node.Files -and !$files.ContainsKey($entry.Name)) 'Unknown or duplicate recovery file. Keep this partition.'
            $relative=$node.Prefix+$entry.Name
            $streams=@(Get-Item -LiteralPath ($root+$relative) -Stream * -Force -ErrorAction Stop)
            Assert-ReclaimCondition ($streams.Count -eq 1 -and $streams[0].Stream -eq ':$DATA') 'Unrecognized recovery data stream. Keep this partition.'
            if ($entry.Name -eq '$WINRE_BACKUP_PARTITION.MARKER') {
                Assert-ReclaimCondition ($entry.Length -eq 0) 'Unexpected recovery marker contents.'
            } elseif ($entry.Name -ne 'winre.wim') {
                Assert-ReclaimCondition ($entry.Length -le 32MB) 'Unexpected recovery metadata size.'
            }
            $hash=(Get-FileHash -LiteralPath ($root+$relative) -Algorithm SHA256 -ErrorAction Stop).Hash
            Assert-ReclaimCondition ($hash -cmatch '^[0-9A-F]{64}$') 'Could not verify recovery file.'
            $files[$entry.Name]=[pscustomobject]@{Path=$relative; Size=$entry.Length; Hash=$hash}
        }
    }
    Assert-ReclaimCondition (!$logs -or $files.ContainsKey('Reload.xml')) 'Unrecognized recovery log folder. Keep this partition.'
    foreach ($required in 'winre.wim','boot.sdi','ReAgent.xml') {
        Assert-ReclaimCondition ($files.ContainsKey($required) -and $files[$required].Size -gt 0) 'Incomplete Windows Recovery files.'
    }
    $used=($files.Values | Measure-Object -Property Size -Sum).Sum
    Assert-ReclaimCondition ($files['winre.wim'].Size -gt 100MB -and $used+350MB -lt $TargetSize) 'Replacement recovery volume would have too little servicing space.'
    [pscustomobject]@{Root=$root; Files=$files; Remaining=$volume.SizeRemaining}
}

function Compare-RecoveryFiles($Original,$Replacement) {
    Assert-ReclaimCondition ($Replacement.Remaining -ge 300MB) 'Replacement WinRE needs at least 300 MiB free.'
    Assert-ReclaimCondition ($Original.Files.Count -eq $Replacement.Files.Count -and $Replacement.Files.ContainsKey('ReAgent.xml')) 'Recovery file set changed.'
    foreach ($key in $Original.Files.Keys) {
        # REAgentC registers the new GUID and offset. Never put the old registration back.
        if ($key -eq 'ReAgent.xml') { continue }
        $expected=$Original.Files[$key]
        Assert-ReclaimCondition ($Replacement.Files.ContainsKey($key) -and
            $Replacement.Files[$key].Path -eq $expected.Path -and $Replacement.Files[$key].Hash -ceq $expected.Hash) 'Recovery image or customization changed. Keep the previous recovery partition.'
    }
}

function Get-OemToolState([string]$Content) {
    $settings=New-Object System.Xml.XmlReaderSettings
    $settings.DtdProcessing=[System.Xml.DtdProcessing]::Prohibit
    $settings.MaxCharactersInDocument=1MB
    $inputText=New-Object System.IO.StringReader($Content)
    $reader=[System.Xml.XmlReader]::Create($inputText,$settings)
    try {
        $xml=New-Object System.Xml.XmlDocument
        $xml.XmlResolver=$null
        $xml.Load($reader)
        $nodes=$xml.SelectNodes('/*/OemTool')
        if ($nodes.Count -ne 1) { return 'unknown' }
        $state=$nodes[0].GetAttribute('state')
        if ($state -ceq '1') { return 'enabled' }
        if ($state -ceq '0') { return 'disabled' }
        return 'unknown'
    } finally { $reader.Dispose(); $inputText.Dispose() }
}

function Write-OemRegistration($Inventory,[string]$Stage) {
    if (!$Inventory.Files.ContainsKey('ReCustomization.xml')) { return }
    # This is a diagnostic for the OEM menu link. WinRE registration, boot
    # references and exact OEM payload checks are enforced separately.
    $offline=$Inventory.Root+$Inventory.Files['ReAgent.xml'].Path
    $online=Join-Path ([Environment]::SystemDirectory) 'Recovery\ReAgent.xml'
    $states=foreach ($file in @($online,$offline)) {
        try {
            Get-OemToolState (Get-Content -LiteralPath $file -Raw -ErrorAction Stop)
        } catch { 'unknown' }
    }
    $journal.SetValue('OemTool'+$Stage,($states -join '/'))
    $journal.Flush()
}

function Copy-RecoveryFiles($Inventory,[string]$Root,[bool]$Backup) {
    $dirs=@('Recovery','Recovery\WindowsRE')
    if ($Inventory.Files.ContainsKey('Reload.xml')) { $dirs+='Recovery\Logs' }
    foreach ($dir in $dirs) {
        $null=New-Item -Path ($Root+$dir) -ItemType Directory -ErrorAction Stop
    }
    foreach ($key in $Inventory.Files.Keys) {
        if (!$Backup -and $key -eq 'ReAgent.xml') { continue }
        $item=$Inventory.Files[$key]
        $target=$Root+$item.Path
        Assert-ReclaimCondition (!(Test-Path -LiteralPath $target)) 'Recovery destination is occupied.'
        Copy-Item -LiteralPath ($Inventory.Root+$item.Path) -Destination $target -ErrorAction Stop
        Assert-ReclaimCondition ((Get-FileHash -LiteralPath $target -Algorithm SHA256).Hash -ceq $item.Hash) 'Recovery backup or copy checksum mismatch.'
    }
    [array]::Reverse($dirs)
    foreach ($dir in $dirs) {
        $folder=Get-Item -LiteralPath ($Root+$dir) -Force
        $folder.Attributes=$folder.Attributes -bor [IO.FileAttributes]::Hidden -bor [IO.FileAttributes]::System
    }
}

function Save-RecoveryFiles($Inventory) {
    # Keep the original registration for inspection, outside the folder serviced by REAgentC.
    $base=Join-Path ([Environment]::SystemDirectory) ('Unsplit-WinRE-'+[guid]::NewGuid().ToString('N'))
    $null=New-Item -Path $base -ItemType Directory -ErrorAction Stop
    $journal.SetValue('WinREBackup',$base)
    $journal.Flush()
    Copy-RecoveryFiles $Inventory ($base+'\') $true
    [pscustomobject]@{Root=$base+'\';Files=$Inventory.Files}
}

function Write-ReclaimStep([string]$Step) {
    $journal.SetValue('ReclaimStep',$Step)
    $journal.Flush()
}

function Invoke-RecoveryCommand([string[]]$Arguments) {
    & "$env:SystemRoot\System32\reagentc.exe" @Arguments | Out-Null
    Assert-ReclaimCondition ($LASTEXITCODE -eq 0) 'Windows recovery configuration failed.'
}

function Invoke-ReclaimLayout($Parts,$Plan,$Inventory) {
    $c,$old,$mint=$Parts[2..4]
    $WimHash=$Inventory.Files['winre.wim'].Hash
    Write-ReclaimStep 'Saving recovery files'
    $backup=Save-RecoveryFiles $Inventory
    Write-OemRegistration $Inventory Before
    Assert-RecoveryLocation (Get-ExactPartition $old)
    $staged=Join-Path ([Environment]::SystemDirectory) 'Recovery\Winre.wim'
    Write-ReclaimStep 'Disabling WinRE'
    Invoke-RecoveryCommand @('/disable')
    Assert-ReclaimCondition ((Get-FileHash -LiteralPath $staged -Algorithm SHA256).Hash -eq $WimHash) 'WinRE staging failed. Inspect Windows recovery before continuing.'
    Write-ReclaimStep 'Removing verified original Mint'
    $source=Get-ExactPartition $mint
    Assert-ReclaimCondition (([guid]$source.GptType).ToString('D') -eq '0fc63daf-8483-4772-8e79-3d69d8477de4') 'Unexpected Linux partition type.'
    Remove-Partition -InputObject $source -Confirm:$false
    Write-ReclaimStep 'Creating replacement recovery'
    $new=New-Partition -DiskNumber $c.DiskNumber -Size $Plan.Length -Offset $Plan.Start -AssignDriveLetter
    Assert-ReclaimCondition ($new.Offset -eq $Plan.Start -and $new.Size -eq $Plan.Length -and $new.DiskNumber -eq $c.DiskNumber -and
        $new.DriveLetter -match '^[D-Z]$' -and $new.Guid -notin $Parts.Guid) 'Unexpected replacement partition.'
    $null=Get-ExactPartition $new
    Format-Volume -Partition $new -FileSystem NTFS -NewFileSystemLabel 'Windows RE tools' -Confirm:$false | Out-Null
    $drive=[string]$new.DriveLetter+':\'
    $folder=$drive+'Recovery\WindowsRE'
    $mounted=Get-Partition -DriveLetter $new.DriveLetter
    Assert-ReclaimCondition ($mounted.Guid -eq $new.Guid -and $mounted.DiskNumber -eq $new.DiskNumber) 'Replacement drive letter changed.'
    Copy-RecoveryFiles $backup $drive $false
    Write-ReclaimStep 'Registering replacement recovery'
    Invoke-RecoveryCommand @('/setreimage','/path',$folder)
    Remove-PartitionAccessPath -DiskNumber $new.DiskNumber -PartitionNumber $new.PartitionNumber -AccessPath $drive
    Set-Partition -DiskNumber $new.DiskNumber -PartitionNumber $new.PartitionNumber -GptType ('{'+$Plan.Type+'}')
    $registered=Get-Partition -DiskNumber $new.DiskNumber -PartitionNumber $new.PartitionNumber
    Assert-ReclaimCondition ($registered.Guid -eq $new.Guid -and $registered.Offset -eq $Plan.Start) 'Replacement identity changed.'
    Invoke-RecoveryDiskPart $registered protect
    $diskPartClock=[Diagnostics.Stopwatch]::StartNew()
    Invoke-RecoveryCommand @('/enable')
    Assert-RecoveryLocation $registered
    $newFiles=Get-RecoveryInventory (Get-ExactPartition $registered) $Plan.Length
    Compare-RecoveryFiles $Inventory $newFiles
    Write-OemRegistration $newFiles Registered
    # Give the first DiskPart script at least 15 seconds to finish shutting down.
    $delay=15000-$diskPartClock.ElapsedMilliseconds
    if ($delay -gt 0) { Start-Sleep -Milliseconds ([int]$delay) }
    Assert-RecoveryLocation (Get-ExactPartition $registered)
    foreach ($i in 0,1,2,3,5,6) { $null=Get-ExactPartition $Parts[$i] }
    Write-ReclaimStep 'Removing superseded recovery'
    Invoke-RecoveryDiskPart $old remove
    $null=Get-ExactPartition $c
    $limit=Get-PartitionSupportedSize -DriveLetter C
    Assert-ReclaimCondition ($limit.SizeMax -ge $Plan.Size -and ($c.Offset+$Plan.Size) -eq $registered.Offset) 'Windows cannot reach the requested boundary.'
    Write-ReclaimStep 'Extending Windows'
    Resize-Partition -DriveLetter C -Size $Plan.Size -Confirm:$false
    $final=@(Get-Partition -DiskNumber $c.DiskNumber | Sort-Object Offset)
    Assert-ReclaimCondition ($final.Count -eq 6 -and $final[2].Guid -eq $c.Guid -and $final[2].Size -eq $Plan.Size -and
        $final[3].Guid -eq $new.Guid -and (Get-Volume -DriveLetter C).HealthStatus -eq 'Healthy') 'Final layout needs inspection.'
    foreach ($i in 0,1,5,6) {
        $match=@($final | Where-Object Guid -eq $Parts[$i].Guid)
        Assert-ReclaimCondition ($match.Count -eq 1 -and $match[0].Offset -eq $Parts[$i].Offset -and
            $match[0].GptType -eq $Parts[$i].GptType -and $match[0].Size -eq $Parts[$i].Size) 'Protected partition metadata changed.'
    }
    Assert-RecoveryLocation $final[3]
    $finalFiles=Get-RecoveryInventory $final[3] $Plan.Length
    Compare-RecoveryFiles $Inventory $finalFiles
    Write-OemRegistration $finalFiles Final
    Write-ReclaimStep 'Completed'
}

function Invoke-UnsplitReclaim([string]$Expected,[string]$Pair,[bool]$Execute) {
    $ErrorActionPreference='Stop'
    Set-StrictMode -Version Latest
    Assert-ReclaimCondition ($Pair -cmatch '^[0-9a-f]{64}$' -and $env:SystemDrive -eq 'C:') 'Invalid pair.'
    $win=Get-Partition -DriveLetter C
    $disk=Get-Disk -Number $win.DiskNumber
    Assert-ReclaimCondition ($disk.PartitionStyle -eq 'GPT' -and $disk.BusType -eq 'NVMe' -and $disk.IsBoot -and $disk.IsSystem -and
        !$disk.IsReadOnly -and !$disk.IsOffline -and $disk.HealthStatus -eq 'Healthy' -and $disk.LogicalSectorSize -eq 512) 'Unsupported disk.'
    $parts=@(Get-Partition -DiskNumber $disk.Number | Sort-Object Offset)
    $plan=Get-ReclaimProfile $parts $disk.Guid $Expected
    Assert-RecoveryLocation $parts[3]
    $inventory=Get-RecoveryInventory $parts[3] $plan.Length
    if (!$Execute) {
        $extra=if ($inventory.Files.ContainsKey('ReCustomization.xml')) { 'Vendor configuration detected. ' } else { '' }
        Write-Output ("PLAN {0}WinRE on partition 4 has {1} MiB free. Preserve {2} recovery files, refresh Windows registration and reserve {3} MiB for WinRE. C: would gain {4:N1} GiB." -f $extra,[Math]::Floor($inventory.Remaining/1MB),($inventory.Files.Count-1),($plan.Length/1MB),(($plan.Size-$win.Size)/1GB))
        return
    }
    $journal=[Microsoft.Win32.Registry]::LocalMachine.OpenSubKey("SOFTWARE\Unsplit\Migration\$Pair",$true)
    try {
        Assert-ReclaimCondition ($journal.GetValue('Accepted',0) -eq 1 -and !$journal.GetValue('ReclaimStep','')) 'Acceptance missing or recovery operation has already started.'
        Invoke-ReclaimLayout $parts $plan $inventory
    } finally { $journal.Dispose() }
}
