# Read-only inventory for a spare Windows 11 PC. No enrollment, boot changes,
# secrets, IDs, serial numbers, network calls or writes to the selected volume.
#Requires -Version 5.1
#Requires -RunAsAdministrator
$ErrorActionPreference = 'Stop'
Set-StrictMode -Version Latest

function Read-Protection([string] $Method, [hashtable] $Arguments = @{}) {
    $value = Invoke-CimMethod -InputObject $volume -MethodName $Method -Arguments $Arguments
    if ($value.ReturnValue -ne 0) { throw "Could not verify $Method." }
    $value
}

function Get-ProtectorCount([uint32] $Kind) {
    $data = Read-Protection 'GetKeyProtectors' @{KeyProtectorType=$Kind}
    $ids = $data.VolumeKeyProtectorID
    if ($null -eq $ids) { return 0 }
    foreach ($id in $ids) {
        if ([guid]$id -eq [guid]::Empty) { throw 'Invalid protector identity.' }
    }
    @($ids).Count
}

# This is a read-only screen for the recovery-ID kit. It cannot authenticate
# the firmware boot order, the signed pairing or the operator's recovery copy.
function Get-HomePairingStatus($Checks) {
    if ($null -eq $Checks.WindowsHomeEdition) { return 'UnknownEdition' }
    if (!$Checks.WindowsHomeEdition) { return 'OtherEdition' }
    foreach ($name in 'Windows11Client','WindowsOnGPT','HealthyNTFS','SecureBoot',
                      'TpmReady','ActiveTpm2','BitLockerProtected','UsesXts','TpmOnlyProtectorPresent',
                      'SingleRecoveryPasswordProtector') {
        if (![object]::Equals($Checks[$name], $true)) { return "Check-$name" }
    }
    foreach ($name in 'FirmwareSetupMode','HibernationConfigured','UpdateRestartRequired') {
        if (![object]::Equals($Checks[$name], $false)) { return "Check-$name" }
    }
    'NeedsPairedKitAndRecoveryReview'
}

function Get-HomeEdition($Sku) {
    if (($Sku -isnot [uint32] -and $Sku -isnot [int]) -or $Sku -le 0) { return $null }
    # The four x64 Home variants. A different SKU does not prove entitlement.
    $Sku -in 98,99,100,101
}

function Get-XtsState($Method) {
    # Win32_EncryptableVolume. Unknown and unavailable stay distinct from AES-CBC.
    if (($Method -isnot [uint32] -and $Method -isnot [int]) -or $Method -notin (0..7)) { return $null }
    $Method -in 6,7
}

function Get-AgentRestart {
    # Local inventory can run in a remote logon where WUA COM is unavailable.
    # An unavailable probe never counts as a negative result.
    $update = $null
    try {
        $update = New-Object -ComObject Microsoft.Update.SystemInfo
        $required = $update.RebootRequired
        if ($required -is [bool]) { return $required }
    } catch {
        return $null
    } finally {
        if ($null -ne $update) { [void][Runtime.InteropServices.Marshal]::FinalReleaseComObject($update) }
    }
}

function Get-ServicingRestart {
    $root = 'HKLM:\SOFTWARE\Microsoft\Windows\CurrentVersion'
    $cbs = "$root\Component Based Servicing"
    $wu = 'HKLM:\SOFTWARE\Microsoft\Windows\CurrentVersion\WindowsUpdate\Auto Update'
    $known = $true
    foreach ($path in "$cbs\RebootPending","$cbs\RebootInProgress","$cbs\PackagesPending","$wu\RebootRequired") {
        try {
            if (Test-Path -LiteralPath $path -ErrorAction Stop) { return $true }
        } catch { $known = $false }
    }
    if ($known) { return $false }
}

function Merge-RestartEvidence($Agent, $Servicing) {
    if ($true -eq $Agent -or $true -eq $Servicing) { return $true }
    if ($Agent -is [bool] -and $Servicing -is [bool]) { return $false }
    return $null
}

function Get-PowerFlag($Settings, [string]$Name) {
    $value = $Settings.PSObject.Properties[$Name]
    if ($null -ne $value -and $value.Value -in 0,1) { return ($value.Value -eq 1) }
    return $null
}

function Get-FastStartupState($Hibernate, $Preference) {
    if ($false -eq $Hibernate -or $false -eq $Preference) { return $false }
    if ($true -eq $Hibernate -and $true -eq $Preference) { return $true }
    return $null
}

function Get-StandbySample($Events) {
    # Informational only. A request (187) or a screen-off interval alone
    # cannot establish sleep. Never search past a newer incomplete attempt.
    if ($Events.Count -ne 2 -or $Events[0].Id -ne 507 -or $Events[1].Id -ne 506) { return }
    $records = @()
    foreach ($eventRecord in $Events) {
        $fields = @{}
        foreach ($field in ([xml]$eventRecord.ToXml()).Event.EventData.Data) {
            if ($fields.ContainsKey($field.Name)) { return }
            $fields[$field.Name] = $field.InnerText
        }
        $records += $fields
    }
    $exit = $records[0]
    foreach ($key in 'BootId','ScenarioInstanceIdV2') {
        if ([string]$exit[$key] -notmatch '\A[1-9][0-9]*\z' -or $exit[$key] -cne $records[1][$key]) { return }
    }
    if ($exit['SleepEntered'] -ne 'true' -or $exit['IsCsSessionInProgressOnExit'] -ne 'false') { return }
    [long]$sleep = 0
    [long]$total = 0
    if (![long]::TryParse($exit['SleepDurationInUs'], [ref]$sleep) -or
        ![long]::TryParse($exit['DurationInUs'], [ref]$total) -or
        $sleep -le 0 -or $sleep -gt $total) { return }
    [pscustomobject]@{
        EndUtc = $Events[0].TimeCreated.ToUniversalTime().ToString('o')
        SessionSeconds = $total / 1000000.0
        SleepSeconds = $sleep / 1000000.0
    }
}

function Get-RecentStandby {
    try {
        $query = @{
            LogName = 'System'
            ProviderName = 'Microsoft-Windows-Kernel-Power'
            Id = 41,187,506,507
            StartTime = (Get-Date).AddDays(-1)
        }
        $sample = Get-StandbySample @(Get-WinEvent -FilterHashtable $query -MaxEvents 2 -ErrorAction Stop)
        if ($null -eq $sample) { return $null }
        $sample
    } catch { return $null }
}

try {
    if ($env:SystemDrive -ne 'C:' -or -not [Environment]::Is64BitProcess) {
        throw 'Requires 64-bit Windows on C.'
    }
    $os = Get-CimInstance Win32_OperatingSystem -Property BuildNumber,ProductType,OperatingSystemSKU
    $disk = Get-Partition -DriveLetter C | Get-Disk
    $drive = Get-Volume -DriveLetter C
    $volume = Get-CimInstance -Namespace 'root/CIMV2/Security/MicrosoftVolumeEncryption' -ClassName Win32_EncryptableVolume -Filter "DriveLetter='C:'"
    if (@($volume).Count -ne 1) { throw 'Unknown Windows encryption state.' }
    $status = Read-Protection 'GetProtectionStatus'
    $conversion = Read-Protection 'GetConversionStatus'
    $xts = $null
    try { $xts = Get-XtsState (Read-Protection 'GetEncryptionMethod').EncryptionMethod }
    catch { $xts = $null }
    $power = Get-ItemProperty 'HKLM:\SYSTEM\CurrentControlSet\Control\Power'
    $startup = Get-ItemProperty 'HKLM:\SYSTEM\CurrentControlSet\Control\Session Manager\Power'
    $hibernate = Get-PowerFlag $power 'HibernateEnabled'
    $fast = Get-PowerFlag $startup 'HiberbootEnabled'
    $agent = Get-AgentRestart
    $servicing = Get-ServicingRestart
    $setup = $null
    try {
        $flag = (Get-SecureBootUEFI -Name SetupMode).Bytes
        if ($flag.Length -eq 1 -and $flag[0] -in 0,1) { $setup = $flag[0] -eq 1 }
    } catch { $setup = $null }
    $tpm = Get-Tpm
    $activeTpm2 = $null
    try {
        $device = Get-CimInstance -Namespace 'root/CIMV2/Security/MicrosoftTpm' -ClassName Win32_Tpm -Property SpecVersion,IsEnabled_InitialValue,IsActivated_InitialValue
        if (@($device).Count -eq 1) {
            $activeTpm2 = ($device.SpecVersion -split ',')[0].Trim() -eq '2.0' -and
                $device.IsEnabled_InitialValue -and $device.IsActivated_InitialValue
        }
    } catch { $activeTpm2 = $null }
    $recoveryCount = Get-ProtectorCount 3
    $checks = [ordered]@{
        WindowsBuild = [int]$os.BuildNumber
        Windows11Client = $os.ProductType -eq 1 -and [int]$os.BuildNumber -ge 22000
        WindowsHomeEdition = Get-HomeEdition $os.OperatingSystemSKU
        WindowsOnGPT = $disk.PartitionStyle -eq 'GPT' -and $disk.IsBoot -and $disk.IsSystem
        HealthyNTFS = $drive.FileSystem -eq 'NTFS' -and $drive.HealthStatus -eq 'Healthy'
        FreeGiB = [math]::Floor($drive.SizeRemaining / 1GB)
        SecureBoot = [bool](Confirm-SecureBootUEFI)
        FirmwareSetupMode = $setup
        TpmReady = $tpm.TpmPresent -and $tpm.TpmReady -and $tpm.TpmEnabled
        ActiveTpm2 = $activeTpm2
        BitLockerProtected = $status.ProtectionStatus -eq 1 -and $conversion.ConversionStatus -eq 1 -and $conversion.EncryptionPercentage -eq 100
        UsesXts = $xts
        TpmOnlyProtectorPresent = (Get-ProtectorCount 1) -gt 0
        ExternalKeyProtectorPresent = (Get-ProtectorCount 2) -gt 0
        RecoveryPasswordProtectorPresent = $recoveryCount -gt 0
        SingleRecoveryPasswordProtector = $recoveryCount -eq 1
        HibernationConfigured = $hibernate
        FastStartupConfigured = $fast
        FastStartupWithHibernation = Get-FastStartupState $hibernate $fast
        RecentModernStandby = Get-RecentStandby
        WindowsUpdateAgentRestartRequired = $agent
        ServicingRestartRequired = $servicing
        UpdateRestartRequired = Merge-RestartEvidence $agent $servicing
    }
    $checks['ExperimentalHomePairing'] = Get-HomePairingStatus $checks
    [pscustomobject]$checks | ConvertTo-Json
} catch {
    throw 'Inventory incomplete. Keep the current settings. Use elevated 64-bit Windows PowerShell on a Windows 11 test PC.'
}
