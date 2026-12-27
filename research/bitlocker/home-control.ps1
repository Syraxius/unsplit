# Runs from the private test USB only on a freshly deployed Home VM.
$ErrorActionPreference='Stop'
$ProgressPreference='SilentlyContinue'
try {
$d=Get-CimInstance Win32_DiskDrive -Filter 'Index=0'
if($d.Model -notlike 'UNSPLIT-AUTH-LAB*' -or $d.SerialNumber.Trim() -ne 'OPT-D-TEST' -or !(Confirm-SecureBootUEFI)){throw 'unexpected system'}
$os=Get-CimInstance Win32_OperatingSystem
"Edition $($os.Caption), SKU $($os.OperatingSystemSKU), Secure Boot on"
if($os.OperatingSystemSKU -ne 101){throw 'Not Home'}
if([IO.File]::ReadAllText('C:\Unsplit\seed.txt').Trim() -cne 'US-WIN-AUTH-LAB'){throw 'Unknown guest'}
powercfg.exe /hibernate off
if($LASTEXITCODE -ne 0){throw 'Power settings failed'}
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
reagentc /info
if($LASTEXITCODE -ne 0){throw 'Missing WinRE'}
$state=Invoke-CimMethod -InputObject $v -MethodName GetConversionStatus
if($state.ReturnValue -ne 0 -or $state.ConversionStatus -ne 0 -or $state.EncryptionPercentage -ne 0 -or $v.ProtectionStatus -ne 0){throw 'Expected empty test drive'}
$ids=Invoke-CimMethod -InputObject $v -MethodName GetKeyProtectors -Arguments @{KeyProtectorType=[uint32]0}
if($ids.ReturnValue -ne 0 -or $ids.VolumeKeyProtectorID){throw 'Unexpected protectors'}
if($tpm.TpmReady -and $v.ProtectionStatus -eq 0){
 $r=Invoke-CimMethod -InputObject $v -MethodName ProtectKeyWithTPM -Arguments @{FriendlyName='Home test TPM'}
 'Home test TPM protector 0x{0:X8}' -f $r.ReturnValue
}
'PASS Windows control'
} catch {"Windows check stopped $($_.Exception.GetType().Name) line $($_.InvocationInfo.ScriptLineNumber)"}
