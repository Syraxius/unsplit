# Offline QEMU lab template. Only the fresh, synthetic VHDX is a test target.
$ErrorActionPreference='Stop'
$ProgressPreference='SilentlyContinue'
try {
$d=Get-CimInstance Win32_DiskDrive -Filter 'Index=0'
if($d.Model -notlike 'UNSPLIT-AUTH-LAB*' -or $d.SerialNumber.Trim() -ne 'OPT-D-TEST' -or !(Confirm-SecureBootUEFI)){throw 'unexpected system'}
$os=Get-CimInstance Win32_OperatingSystem
"Edition $($os.Caption), SKU $($os.OperatingSystemSKU), Secure Boot on"
if($os.OperatingSystemSKU -ne 101){throw 'Not Home'}
if([IO.File]::ReadAllText('C:\Unsplit\seed.txt').Trim() -cne 'US-WIN-AUTH-LAB'){throw 'Unknown guest'}
$tpm=Get-Tpm
if(!$tpm.TpmOwned){$null=Initialize-Tpm; $tpm=Get-Tpm}
"TPM ready $($tpm.TpmReady) owned $($tpm.TpmOwned)"
$ns='root\CIMV2\Security\MicrosoftVolumeEncryption'
$v=Get-CimInstance -Namespace $ns -ClassName Win32_EncryptableVolume | Where-Object DriveLetter -eq 'C:'
if(@($v).Count -ne 1 -or $v.VolumeType -ne 0){throw 'Expected Windows volume'}
function Status($instance){
 $s=Invoke-CimMethod -InputObject $instance -MethodName GetConversionStatus
 $p=Invoke-CimMethod -InputObject $instance -MethodName GetKeyProtectors -Arguments @{KeyProtectorType=[uint32]0}
 $types=@(foreach($keyId in $p.VolumeKeyProtectorID){if($keyId){(Invoke-CimMethod -InputObject $instance -MethodName GetKeyProtectorType -Arguments @{VolumeKeyProtectorID=$keyId}).KeyProtectorType}})
 "status $($s.ConversionStatus) percent $($s.EncryptionPercentage) protection $($instance.ProtectionStatus) protector types $($types -join ',')"
}
Status $v

if(!$tpm.TpmReady -or !$tpm.TpmOwned){throw 'TPM not ready'}
$holder=Get-Volume -FileSystemLabel 'UNLABDATA'
if (@($holder).Count -ne 1 -or !$holder.DriveLetter -or $holder.DriveType -ne 'Removable'){throw 'Unknown virtual drive'}
$file="$($holder.DriveLetter):\Lab.vhdx"
if((Get-Item $file).Attributes -band [IO.FileAttributes]::ReparsePoint -or (Get-FileHash $file).Hash -ne '@SHA@'){throw 'Input disk hash'}
$labimage=Mount-DiskImage -ImagePath $file -StorageType VHDX -NoDriveLetter -PassThru
try {
$target=$labimage|Get-Disk|Where-Object { $_.Guid -eq '{@DRIVE@}' }
if(@($target).Count -ne 1 -or $target.IsBoot -or $target.IsSystem -or $target.Size -ne 22GB -or $target.BusType -ne 'File Backed Virtual'){throw 'Expected virtual disk'}
$part=$target|Get-Partition -PartitionNumber 3
if($part.Offset -ne 273MB -or $part.Size -ne 21GB -or $part.Guid -ne '{@PART@}' -or $part.IsBoot -or $part.IsSystem){throw 'Expected test partition'}
$vol=$part|Get-Volume
$path=$vol.Path
if(!$path -or $part.AccessPaths -notcontains $path -or $path -notmatch '^\\\\\?\\Volume\{[a-f0-9-]{36}\}\\$'){throw 'Data test path'}
$v=Get-CimInstance -Namespace $ns -ClassName Win32_EncryptableVolume|Where-Object DeviceID -eq $path
if(@($v).Count -ne 1 -or $v.VolumeType -ne 1){throw 'Expected virtual data volume'}
function Call($method,$arguments=@{}){
 $r=Invoke-CimMethod -InputObject $v -MethodName $method -Arguments $arguments
 if($r.ReturnValue -ne 0){throw ("{0} returned 0x{1:X8}" -f $method,$r.ReturnValue)}
 $r
}
function Confirm-Data {
 $test=Get-Volume -Path $path
 if($test.FileSystem -ne 'NTFS' -or $test.FileSystemLabel -ne 'LAB-@SHORT@' -or [IO.File]::ReadAllText($path+'UNSPLIT-DISPOSABLE.txt').Trim() -cne '@PART@'){throw 'Data test marker'}
}
function Check-Status {
 $s=Call GetConversionStatus
 if($s.EncryptionPercentage -ne 100 -or $s.ConversionStatus -ne 1 -or (Call GetProtectionStatus).ProtectionStatus -ne 1 -or (Call GetEncryptionMethod).EncryptionMethod -ne 6){throw 'Protection missing'}
}
function Ids {
 foreach($id in (Call GetKeyProtectors @{KeyProtectorType=[uint32]0}).VolumeKeyProtectorID){
  if($id){if((Call GetKeyProtectorType @{VolumeKeyProtectorID=$id}).KeyProtectorType -ne 3) {throw 'Non-test protector'}; $id}
 }
}
function LabText($name) { [IO.File]::ReadAllText((Join-Path $PSScriptRoot $name)).Trim() }
function Save($name,$value) {
 $p=Join-Path $PSScriptRoot $name
 if(Test-Path -LiteralPath $p){throw 'Output exists'}
 [IO.File]::WriteAllText($p,$value)
}
function Unlock($key) {
 if((Call GetLockStatus).LockStatus -ne 1){throw 'Expected locked test disk'}
 $null=Call UnlockWithNumericalPassword @{NumericalPassword=(LabText $key)}
 if((Call GetLockStatus).LockStatus -ne 0){throw 'Unlock failed'}
 Confirm-Data
 Check-Status
}
function New-TestId {
 $result=Call ProtectKeyWithNumericalPassword @{FriendlyName='Unsplit temporary LAB'}
 $id=$result.VolumeKeyProtectorID
 if(!$id){throw 'No new protector'}
 $secret=(Call GetKeyProtectorNumericalPassword @{VolumeKeyProtectorID=$id}).NumericalPassword
 if($secret -notmatch '^\d{6}(-\d{6}){7}$'){throw 'Missing temporary number'}
 Save 'fresh.txt' $secret
 Save 'fresh.id' $id
 'PASS new test protector'
}

function Require-Set([string[]]$Expected) {
 $found=@(Ids)
 if(!$Expected.Count -or $found.Count -ne $Expected.Count){throw 'Unexpected protector count'}
 foreach($id in $Expected){
  if($id -notmatch '^\{[0-9a-f]{8}(-[0-9a-f]{4}){3}-[0-9a-f]{12}\}$' -or [guid]$id -eq [guid]::Empty -or $found -notcontains $id){throw 'Unexpected protector'}
 }
 if(@($Expected|Sort-Object -Unique).Count -ne $Expected.Count){throw 'Repeated protector'}
}
function Check-Image {
 if($previous -cnotmatch '^[a-f0-9]{32}$' -or [IO.File]::ReadAllText($path+'desktop-ok').Trim() -cne $previous){throw 'Wrong desktop receipt'}
 foreach($name in 'active','approve-pairing'){
  if([IO.File]::Exists($path+$name)){throw 'Unfinished desktop session'}
 }
 if([IO.FileInfo]::new($path+'mint.ext4').Length -ne 15GB){throw 'Wrong desktop image'}
 $scan=Repair-Volume -Path $path -Scan -ErrorAction Stop
 if($scan -ne 'NoErrorsFound'){throw 'Windows scan failed'}
 'PASS Windows NTFS scan and Mint receipt'
}
$stage='@STAGE@'
$previous='@PREVIOUS@'
$next='@NEXT@'
if($stage -eq 'start'){

Confirm-Data
if((Call GetConversionStatus).ConversionStatus -ne 0 -or @(Ids).Count -ne 0){throw 'Unexpected data state'}
$null=Call PrepareVolume @{DiscoveryVolumeType='<default>';ForceEncryptionType=[uint32]0}
New-TestId
$null=Call Encrypt @{EncryptionMethod=[uint32]6; EncryptionFlags=[uint32]1}
for ($n=0;$n -lt 180;$n++){
 if((Call GetConversionStatus).ConversionStatus -eq 1){break}
 Start-Sleep 1
}
Check-Status
if(@(Ids).Count -ne 1){throw 'Invalid protector set'}
'PASS encrypted data volume'
} elseif($stage -in 'add','retire','release','verify'){
 $current=LabText 'previous.id'
 if($stage -in 'add','verify'){
  Unlock 'previous.txt'
  Require-Set @($current)
  Check-Image
  if($stage -eq 'add'){
   New-TestId
   $candidate=LabText 'fresh.id'
   Require-Set @($current,$candidate)
   Check-Status
   'PASS both protectors retained for independent unlock'
  } else {
   'PASS Windows recovery and Linux data retained'
  }
 } else {
  $candidate=LabText 'new.id'
  Unlock 'new.txt'
  Require-Set @($current,$candidate)
  Check-Image
  if($stage -eq 'retire' -and ($next -cnotmatch '^[a-f0-9]{32}$' -or $next -eq $previous)){throw 'Wrong next slot'}
  # Only this fixture's fresh protector may be used for independent verification.
  if((Call GetKeyProtectorNumericalPassword @{VolumeKeyProtectorID=$candidate}).NumericalPassword -cne (LabText 'new.txt')){throw 'Wrong replacement'}
  Check-Status
  Require-Set @($current,$candidate)
  $null=Call DeleteKeyProtector @{VolumeKeyProtectorID=$current}
  Check-Status
  Require-Set @($candidate)
  'PASS replacement unlocked alone and previous protector retired'
  if($stage -eq 'retire'){
   [IO.File]::WriteAllText($path+'approve-pairing',$next)
   if([IO.File]::ReadAllText($path+'approve-pairing') -cne $next){throw 'Missing re-pair approval'}
   'PASS approved one new pairing'
  }
 }
} else {throw 'Bad stage'}
}
finally {Dismount-DiskImage -ImagePath $file|Out-Null}

'PASS Windows fixture'
} catch {
 "Windows check stopped $($_.Exception.GetType().Name) line $($_.InvocationInfo.ScriptLineNumber)"
 if ($_.Exception.Message -match '^[-a-z0-9 ]{1,56}( returned 0x[A-F0-9]{8})?$'){$_.Exception.Message}
}
