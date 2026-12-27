# Only on a new audit guest. No discovery or export of pre-existing passwords.
$ErrorActionPreference='Stop'
$ProgressPreference='SilentlyContinue'
try {
$d=Get-CimInstance Win32_DiskDrive -Filter 'Index=0'
$os=Get-CimInstance Win32_OperatingSystem
"Edition $($os.Caption), SKU $($os.OperatingSystemSKU)"
if($os.OperatingSystemSKU -ne 129 -or $d.Model -notlike 'UNSPLIT-AUTH-LAB*' -or $d.SerialNumber.Trim() -ne 'OPT-D-TEST' -or
   !$os.Caption.Contains('Enterprise') -or !(Confirm-SecureBootUEFI) -or
   [IO.File]::ReadAllText('C:\Unsplit\seed.txt').Trim() -cne 'US-WIN-AUTH-LAB'){throw 'identity'}
$disk=Get-Disk -Number 0
$c=Get-Partition -DriveLetter C
if($disk.Size -ne 68GB -or $disk.Guid -ne '{@DRIVE@}' -or $disk.PartitionStyle -ne 'GPT' -or
   $c.DiskNumber -ne 0 -or $c.PartitionNumber -ne 3 -or $c.Offset -ne 529MB -or !$c.IsBoot -or
   $c.Guid -ne '{@PART@}' -or ($c|Get-Volume).FileSystemLabel -ne 'WINLAB'){throw 'non-fixture disk'}
$t=Get-Tpm
if(!$t.TpmOwned){$null=Initialize-Tpm; $t=Get-Tpm}
if(!$t.TpmOwned -or !$t.TpmReady){throw 'virtual TPM'}
$v=Get-CimInstance -Namespace 'root\CIMV2\Security\MicrosoftVolumeEncryption' -ClassName Win32_EncryptableVolume -Filter "DriveLetter='C:'"
if(@($v).Count -ne 1 -or $v.VolumeType -ne 0){throw 'volume'}
function Call($method,$arguments=@{}){
 $r=Invoke-CimMethod -InputObject $v -MethodName $method -Arguments $arguments
 if($r.ReturnValue -ne 0){throw $method}
 $r
}
function Ids([uint32]$type) {
 foreach($id in (Call GetKeyProtectors @{KeyProtectorType=$type}).VolumeKeyProtectorID){if($id){[guid]$id}}
}
function Require-Set([guid[]]$expected) {
 $actual=@(Ids 3)
 if(@(Ids 1).Count -ne 1 -or @(Ids 0).Count -ne (1+$actual.Count) -or
    $actual.Count -ne $expected.Count -or @($expected|Sort-Object -Unique).Count -ne $expected.Count){throw 'unexpected protectors'}
 foreach($id in $expected){if(!$id -or $actual -notcontains $id){throw 'protector mismatch'}}
}
function Save($name,$value){
 $p=Join-Path $PSScriptRoot $name
 if(Test-Path -LiteralPath $p){throw 'existing file'}
 [IO.File]::WriteAllText($p,$value)
}
function New-Fixture([string]$label) {
 $new=Call ProtectKeyWithNumericalPassword @{FriendlyName="Unsplit disposable $label"}
 $id=[guid]$new.VolumeKeyProtectorID
 if($id -eq [guid]::Empty){throw 'new fixture ID'}
 # Only a newly generated synthetic test value on the disposable guest.
 $test=(Call GetKeyProtectorNumericalPassword @{VolumeKeyProtectorID=$new.VolumeKeyProtectorID}).NumericalPassword
 if($test -notmatch '^\d{6}(-\d{6}){7}$'){throw 'test format'}
 Save "$label.txt" $test
 Save "$label.id" $id.ToString('D')
 $id
}
function Check-Protection {
 $s=Call GetConversionStatus
 if($s.ConversionStatus -ne 1 -or $s.EncryptionPercentage -ne 100 -or
    (Call GetProtectionStatus).ProtectionStatus -ne 1 -or (Call GetEncryptionMethod).EncryptionMethod -notin 6,7){throw 'encryption state'}
 if(Test-Path -LiteralPath C:\hiberfil.sys){throw 'hibernation'}
 'PASS Secure Boot, active XTS protection and complete conversion'
}
function Check-Image {
 if([IO.File]::ReadAllText('C:\UNSPLIT-DISPOSABLE.txt') -cne '@PART@' -or
    [IO.File]::ReadAllText('C:\desktop-ok').Trim() -cne '@PREVIOUS@' -or
    [IO.File]::Exists('C:\active') -or [IO.File]::Exists('C:\approve-pairing') -or
    [IO.FileInfo]::new('C:\mint.ext4').Length -ne 15GB){throw 'Mint receipt'}
 if((Repair-Volume -DriveLetter C -Scan) -ne 'NoErrorsFound'){throw 'NTFS scan'}
 'PASS Windows NTFS scan and Mint receipt'
}
$stage='@STAGE@'
if($stage -eq 'create'){
 if(@(Ids 0).Count -or (Call GetConversionStatus).ConversionStatus -ne 0 -or
    (Test-Path C:\UNSPLIT-DISPOSABLE.txt) -or (Test-Path C:\mint.ext4)){throw 'expected new disk'}
 powercfg.exe /hibernate off
 if($LASTEXITCODE){throw 'power'}
 manage-bde.exe -on C: -usedspaceonly -skiphardwaretest >$null
 if($LASTEXITCODE){throw 'protect'}
 for($i=0;$i -lt 200 -and (Call GetConversionStatus).ConversionStatus -ne 1;$i++){Start-Sleep 2}
 Check-Protection
 Require-Set @()
 $reserve=New-Fixture 'reserve'
 $first=New-Fixture 'first'
 Require-Set @($reserve,$first)
 [IO.File]::WriteAllText('C:\UNSPLIT-DISPOSABLE.txt','@PART@')
} else {
 Check-Protection
 $reserve=[guid]'@RESERVE@'
 $first=[guid]'@FIRST@'
 $second=[guid]'@SECOND@'
 if($stage -ne 'stage'){Check-Image}
 switch($stage){
  'stage' {Require-Set @($reserve,$first)}
  'add' {
    Require-Set @($reserve,$first)
    $second=New-Fixture 'second'
    Require-Set @($reserve,$first,$second)
  }
  'upgrade' {
    Require-Set @($reserve,$first,$second)
    if('@NEXT@' -cnotmatch '^[0-9a-f]{32}$' -or '@NEXT@' -eq '@PREVIOUS@'){throw 'wrong replacement'}
  }
  'retire' {
    Require-Set @($reserve,$first,$second)
    $null=Call DeleteKeyProtector @{VolumeKeyProtectorID=$first.ToString('B')}
    Require-Set @($reserve,$second)
  }
  'confirm' {Require-Set @($reserve,$second)}
  'clean' {Require-Set @($reserve)}
  'recovery' {Require-Set @($reserve)}
  'remove' {
    Require-Set @($reserve,$second)
    $null=Call DeleteKeyProtector @{VolumeKeyProtectorID=$second.ToString('B')}
    Require-Set @($reserve)
  }
  'verify' {Require-Set @($reserve)}
  default {throw 'stage'}
 }
 if($stage -notin 'verify','recovery'){
    $exe=Join-Path $PSScriptRoot 'SystemTrial.exe'
    if((Get-FileHash -LiteralPath $exe).Hash -ne '@PROGRAM@'){throw 'fixture adapter'}
    & $exe $stage
    if($LASTEXITCODE){throw 'installer'}
 }
 if($stage -eq 'upgrade'){[IO.File]::WriteAllText('C:\approve-pairing','@NEXT@')}
}
Check-Protection
"PASS Windows system $stage"
} catch {"STOP Windows $($_.Exception.GetType().Name) line $($_.InvocationInfo.ScriptLineNumber)"}
