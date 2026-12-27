# Load only pure inventory helpers. Never run inventory or access the host registry.
$ErrorActionPreference = 'Stop'
Set-StrictMode -Version Latest
$source = Get-Content -Raw "$PSScriptRoot/../qualification/ProtectedReadiness.ps1"
$ast = [scriptblock]::Create($source).Ast
foreach ($name in 'Get-ServicingRestart','Merge-RestartEvidence','Get-PowerFlag','Get-FastStartupState','Get-StandbySample','Get-HomeEdition','Get-XtsState','Get-HomePairingStatus','Get-ProtectorCount') {
    $fn = $ast.Find({ param($node)
        $node -is [System.Management.Automation.Language.FunctionDefinitionAst] -and $node.Name -eq $name
    }, $false)
    . ([scriptblock]::Create($fn.Extent.Text))
}
function Read-Protection($Method,$Arguments) {
    if ($Method -ne 'GetKeyProtectors' -or $Arguments.KeyProtectorType -ne 3) { throw 'Unexpected protector query' }
    [pscustomobject]@{VolumeKeyProtectorID=$testIds}
}
$testIds = $null
if ((Get-ProtectorCount 3) -ne 0) { throw 'Unexpected recovery protector' }
$testIds = @([guid]::NewGuid().ToString())
if ((Get-ProtectorCount 3) -ne 1) { throw 'Expected exactly one recovery protector' }
$testIds += [guid]::NewGuid().ToString()
if ((Get-ProtectorCount 3) -ne 2) { throw 'Ambiguous recovery protectors' }
$checks = [ordered]@{
    WindowsHomeEdition=$true; Windows11Client=$true; WindowsOnGPT=$true; HealthyNTFS=$true
    SecureBoot=$true; FirmwareSetupMode=$false; TpmReady=$true; ActiveTpm2=$true
    BitLockerProtected=$true; UsesXts=$true; TpmOnlyProtectorPresent=$true
    SingleRecoveryPasswordProtector=$true; HibernationConfigured=$false; UpdateRestartRequired=$false
}
$review = 'NeedsPairedKitAndRecoveryReview'
if ((Get-HomePairingStatus $checks) -ne $review) { throw 'Expected a Home kit review without USB' }
foreach ($name in @($checks.Keys)) {
    $expected = $checks[$name]
    foreach ($value in $null,(!$expected)) {
        $checks[$name] = $value
        if ((Get-HomePairingStatus $checks) -eq $review) { throw "Unconfirmed $name allowed" }
    }
    $checks[$name] = $expected
}
Write-Output 'PASS experimental Home inventory, ambiguous protectors and missing evidence'
foreach ($n in 0..7) {
    if (![object]::Equals((Get-XtsState ([uint32]$n)), ($n -ge 6))) { throw 'Invalid XTS method' }
}
foreach ($n in $null,'6',-1,8) {
    if ($null -ne (Get-XtsState $n)) { throw 'An unknown method must stay unknown' }
}
foreach ($sku in 98,99,100,101) {
    if (![object]::Equals((Get-HomeEdition ([uint32]$sku)), $true)) { throw 'Missed a Windows Home edition' }
}
foreach ($sku in 4,48,97,102) {
    if (![object]::Equals((Get-HomeEdition $sku), $false)) { throw 'Incorrect Windows Home detection' }
}
foreach ($sku in $null,0,-1,'101') {
    if ($null -ne (Get-HomeEdition $sku)) { throw 'Expected unknown edition' }
}
function New-StandbyEvent($Id, $Data) {
    $item = [pscustomobject]@{ Id=$Id; TimeCreated=[DateTime]::UtcNow; Data=$Data }
    $item | Add-Member -MemberType ScriptMethod -Name ToXml -Value {
        '<Event><EventData>' + $this.Data + '</EventData></Event>'
    }
    $item
}
$pair = '<Data Name="BootId">23</Data><Data Name="ScenarioInstanceIdV2">7</Data>'
$detail = '<Data Name="SleepEntered">true</Data><Data Name="IsCsSessionInProgressOnExit">false</Data>' +
          '<Data Name="SleepDurationInUs">19162157</Data><Data Name="DurationInUs">20204404</Data>'
$start = New-StandbyEvent 506 $pair
$wake = New-StandbyEvent 507 ($pair + $detail)
$sample = Get-StandbySample @($wake,$start)
if ($sample.SleepSeconds -ne 19.162157 -or $sample.SessionSeconds -ne 20.204404 -or
    ($sample | ConvertTo-Json) -match 'BootId|ScenarioInstance') { throw 'Wrong standby evidence' }
foreach ($events in @(@($wake),@($start,$wake),@((New-StandbyEvent 187 ''),$wake),
    @($wake,(New-StandbyEvent 506 ($pair+$pair))),
    @($wake,(New-StandbyEvent 506 $pair.Replace('23','24'))),
    @($wake,(New-StandbyEvent 506 $pair.Replace('>7<','>8<'))))) {
    if ($null -ne (Get-StandbySample $events)) { throw 'Unpaired standby events' }
}
foreach ($invalid in $detail.Replace('true','false'),$detail.Replace('false','true'),
    $detail.Replace('19162157','0'),$detail.Replace('19162157','bad'),
    $detail.Replace('20204404','1'),$detail.Replace('SleepEntered','Unknown'),($detail + $pair)) {
    if ($null -ne (Get-StandbySample @((New-StandbyEvent 507 ($pair+$invalid)),$start))) {
        throw 'Unconfirmed sleep reported as successful'
    }
}
foreach ($x in $null,$false,$true) {
    foreach ($y in $null,$false,$true) {
        $pending = Merge-RestartEvidence $x $y
        $fast = Get-FastStartupState $x $y
        $expected = $null
        if ($x -or $y) { $expected = $true }
        elseif ($null -ne $x -and $null -ne $y) { $expected = $false }
        if (!([object]::Equals($pending,$expected))) { throw 'Wrong servicing decision' }
        $expected = $null
        if ($x -and $y) { $expected = $true }
        elseif (($null -ne $x -and !$x) -or ($null -ne $y -and !$y)) { $expected = $false }
        if (!([object]::Equals($fast,$expected))) { throw 'Wrong Fast Startup decision' }
    }
}
$mock = [pscustomobject]@{On=1;Off=0;Invalid=2}
foreach ($k in 'Invalid','Missing') {
    if ($null -ne (Get-PowerFlag $mock $k)) { throw 'Invalid flag value' }
}
if (![object]::Equals((Get-PowerFlag $mock 'Off'),$false) -or !(Get-PowerFlag $mock 'On')) { throw 'Power flags' }
function Test-Path {
    [CmdletBinding()]
    param([string] $LiteralPath)
    if ($LiteralPath.EndsWith("\$pendingKey")) { return $true }
    if ($blocked) { throw 'Unavailable' }
    return $false
}
$blocked = $true
$pendingKey = 'absent'
if ($null -ne (Get-ServicingRestart)) { throw 'Unknown servicing state' }
foreach ($pendingKey in 'RebootPending','RebootInProgress','PackagesPending','RebootRequired') {
    if (!(Get-ServicingRestart)) { throw 'Missed servicing restart' }
}
$blocked = $false
$pendingKey = 'absent'
if (![object]::Equals((Get-ServicingRestart),$false)) { throw 'Expected clear servicing state' }
# Load the observer without waiting for a real power transition.
$source = Get-Content -Raw "$PSScriptRoot/../qualification/PowerCycle.ps1"
$ast = [scriptblock]::Create($source).Ast
foreach ($name in 'Read-Resume','Get-ResumeSince','Watch-Hibernate') {
    $fn = $ast.Find({ param($node)
        $node -is [System.Management.Automation.Language.FunctionDefinitionAst] -and $node.Name -eq $name
    }, $false)
    . ([scriptblock]::Create($fn.Extent.Text))
}
$record = New-StandbyEvent 1 ''
$record | Add-Member -NotePropertyName ProviderName -NotePropertyValue 'Microsoft-Windows-Power-Troubleshooter'
$since = [datetime]::new(2026,1,1,1,0,0,[DateTimeKind]::Utc)
$now = $since.AddMinutes(10)
$sleep = '<Data Name="TargetState">5</Data><Data Name="EffectiveState">5</Data>' +
    '<Data Name="SleepTime">2026-01-01T01:01:00.1000000Z</Data><Data Name="WakeTime">2026-01-01T01:02:00.5000000Z</Data>' +
    '<Data Name="HiberPagesWritten">16</Data><Data Name="HiberReadDuration">50</Data><Data Name="WakeSourceText"/>'
$record.Data = $sleep
if ((Read-Resume $record $since $now).Kind -ne 'Hibernate') { throw 'Missed hibernation' }
if ($null -ne (Read-Resume $record $now $now) -or $null -ne (Read-Resume $record $since $since)) {
    throw 'Stale or future hibernation'
}
$record.Data = $sleep.Replace('TargetState">5','TargetState">6')
if ((Read-Resume $record $since $now).Kind -ne 'FastStartup') { throw 'Missed hybrid shutdown' }
function Get-WinEvent {
    param($FilterHashtable,$MaxEvents,$ErrorAction)
    if ($FilterHashtable.Count -ne 2 -or $FilterHashtable[1].ProviderName -ne 'Microsoft-Windows-Kernel-Boot' -or
        $FilterHashtable[1].Id -ne 27 -or $FilterHashtable[1].StartTime -ne $FilterHashtable[0].StartTime -or
        $MaxEvents -ne 1) { throw 'Expected the newest boot or resume record' }
    [pscustomobject]@{ Id=27; ProviderName='Microsoft-Windows-Kernel-Boot' }
}
if ($null -ne (Get-ResumeSince $since)) { throw 'Reused a resume from an earlier boot' }
foreach ($invalid in $sleep.Replace('State">5','State">4'),$sleep.Replace('01:02','01:00'),
    $sleep.Replace('>16<','>0<'),$sleep.Replace('>50<','><'),$sleep.Replace('WakeTime','Unknown'),
    $sleep.Replace('HiberReadDuration','Missing'),($sleep+$sleep)) {
    $record.Data = $invalid
    if ($null -ne (Read-Resume $record $since $now)) { throw 'Invalid resume accepted' }
}
function Start-Sleep { param($Seconds) }
function Get-ResumeSince {
    if ($damage) { (Get-Variable payload -Scope 1).Value[0] = (Get-Variable payload -Scope 1).Value[0] -bxor 1 }
    [pscustomobject]@{ Kind=$observed }
}
$observed = 'Hibernate'
$damage = $false
if (!(Watch-Hibernate).MemoryPreserved) { throw 'Memory witness' }
foreach ($observed in 'FastStartup','Hibernate') {
    $damage = $observed -eq 'Hibernate'
    $blocked = $false
    try { $null = Watch-Hibernate } catch {
        if ($_.Exception.Message -notmatch 'Expected a full hibernate|memory sample changed') { throw }
        $blocked = $true
    }
    if (!$blocked) { throw 'Accepted wrong cycle or corrupted memory' }
}
Write-Output 'PASS Windows restart, power inventory and simulated resume checks'
