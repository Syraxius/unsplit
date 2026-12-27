# Local Windows observations only. No changes to power policy or boot selection.
#Requires -Version 5.1
[CmdletBinding()]
param([switch]$WatchHibernate)

$ErrorActionPreference = 'Stop'
Set-StrictMode -Version Latest

function Read-Resume($Record, [datetime]$SinceUtc, [datetime]$NowUtc) {
    # Sleep and wake times come from the same event. Never output requesters,
    # device names, process IDs or the memory sample.
    if ($null -eq $Record -or $Record.Id -ne 1 -or
        $Record.ProviderName -ne 'Microsoft-Windows-Power-Troubleshooter') { return }
    $data = @{}
    foreach ($field in ([xml]$Record.ToXml()).Event.EventData.Data) {
        if ($data.ContainsKey($field.Name)) { return }
        $data[$field.Name] = $field.InnerText
    }
    # SYSTEM_POWER_STATE 5 is hibernate. A shutdown request (6) that
    # enters state 5 is the Fast Startup case. S0 sleep is separate.
    if ($data['EffectiveState'] -ne '5') { return }
    if ($data['TargetState'] -eq '5') { $kind = 'Hibernate' }
    elseif ($data['TargetState'] -eq '6') { $kind = 'FastStartup' }
    else { return }
    foreach ($name in 'HiberPagesWritten','HiberReadDuration') {
        if ([string]$data[$name] -notmatch '\A[1-9][0-9]*\z') { return }
    }
    $times = @()
    foreach ($name in 'SleepTime','WakeTime') {
        $time = [datetime]::MinValue
        $format = "yyyy-MM-dd'T'HH:mm:ss.FFFFFFF'Z'"
        if (![datetime]::TryParseExact($data[$name], $format, [cultureinfo]::InvariantCulture,
                                      [Globalization.DateTimeStyles]'AssumeUniversal,AdjustToUniversal',
                                      [ref]$time)) { return }
        $times += $time
    }
    if ($times[0] -lt $SinceUtc -or $times[1] -le $times[0] -or $times[1] -gt $NowUtc) { return }
    [pscustomobject]@{
        Kind = $kind
        StartUtc = $times[0].ToString('o')
        WakeUtc = $times[1].ToString('o')
    }
}

function Get-ResumeSince([datetime]$SinceUtc) {
    $query = @{
        LogName = 'System'
        ProviderName = 'Microsoft-Windows-Power-Troubleshooter'
        Id = 1
        StartTime = $SinceUtc.ToLocalTime()
    }
    # A later boot can have no resume event at all. In that case do not
    # reuse the previous cycle's result, even within the same hour.
    $boot = @{
        LogName = 'System'
        ProviderName = 'Microsoft-Windows-Kernel-Boot'
        Id = 27
        StartTime = $query.StartTime
    }
    try {
        $eventRecord = Get-WinEvent -FilterHashtable $query,$boot -MaxEvents 1 -ErrorAction Stop
    } catch {
        if ($_.FullyQualifiedErrorId -like 'NoMatchingEventsFound,*') { return $null }
        throw
    }
    $observation = Read-Resume $eventRecord $SinceUtc ([DateTime]::UtcNow)
    if ($null -eq $observation) { return $null }
    $observation
}

function Watch-Hibernate {
    $payload = [byte[]]::new(1MB)
    $random = [Security.Cryptography.RandomNumberGenerator]::Create()
    $hash = [Security.Cryptography.SHA256]::Create()
    try {
        $random.GetBytes($payload)
        $expected = [Convert]::ToBase64String($hash.ComputeHash($payload))
        $process = $PID
        $start = [DateTime]::UtcNow
        $deadline = $start.AddMinutes(30)
        Write-Host 'Waiting for up to 30 minutes. Leave this window open. Resume directly into Windows.'
        do {
            Start-Sleep -Seconds 5
            $observation = Get-ResumeSince $start
            if ($null -ne $observation) {
                if ($observation.Kind -ne 'Hibernate') { throw 'Expected a full hibernate and resume cycle.' }
                if ($PID -ne $process -or [Convert]::ToBase64String($hash.ComputeHash($payload)) -cne $expected) {
                    throw 'The original process or its memory sample changed.'
                }
                $observation | Add-Member -NotePropertyName MemoryPreserved -NotePropertyValue $true
                return $observation
            }
        } while ([DateTime]::UtcNow -lt $deadline)
        throw 'No confirmed hibernate and resume cycle observed within 30 minutes.'
    } finally {
        $hash.Dispose()
        $random.Dispose()
    }
}

if ($WatchHibernate) {
    Watch-Hibernate | ConvertTo-Json
} else {
    $resume = Get-ResumeSince ([datetime]::UtcNow.AddHours(-1))
    [pscustomobject]@{ RecentResume = $resume } | ConvertTo-Json
}
