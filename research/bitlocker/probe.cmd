@echo off
setlocal
if not exist C:\Unsplit\seed.txt exit /b
set /p seed=<C:\Unsplit\seed.txt
if not "%seed%"=="US-WIN-AUTH-LAB" exit /b
powershell -NoProfile -Command "$d=Get-CimInstance Win32_DiskDrive -Filter 'Index=0'; if ($d.Model -notlike 'UNSPLIT-AUTH-LAB*' -or -not (Confirm-SecureBootUEFI)) {exit 1}"
if not "%errorlevel%"=="0" exit /b 1
set "usb="
for %%L in (D E F G H I J K) do if exist %%L:\OPTD.TAG set "usb=%%L:"
if not defined usb exit /b
set "log=%usb%\result.log"
call :run >%log% 2>&1
shutdown /s /t 3
exit /b
:run
ver
whoami
powershell -NoProfile -Command "Write-Host SecureBoot (Confirm-SecureBootUEFI); Get-Tpm | Select-Object TpmPresent,TpmReady,TpmEnabled,TpmActivated"
if exist %usb%\NEW.TAG goto provision
if exist %usb%\REMOVE.TAG goto remove
if exist %usb%\ABSENT.TAG goto absent
goto status
:provision
powercfg /hibernate off
powershell -NoProfile -Command "if (-not (Get-Tpm).TpmOwned) {Initialize-Tpm | Out-Null}; if (-not (Get-Tpm).TpmOwned) {exit 1}; Write-Host 'PASS virtual TPM owned'"
if not "%errorlevel%"=="0" exit /b 1
manage-bde -status C:
manage-bde -on C: -usedspaceonly -skiphardwaretest
if not "%errorlevel%"=="0" exit /b 1
for /l %%N in (1,1,90) do (
  manage-bde -status C: | findstr /l /c:"100.0" >nul && goto extra
  timeout /t 3 /nobreak >nul
)
exit /b 1
:extra
manage-bde -protectors -add C: -startupkey %usb%\ >nul 2>&1
if not "%errorlevel%"=="0" exit /b 1
echo PASS startup key
:status
manage-bde -status C:
if exist C:\Unsplit\linux.txt type C:\Unsplit\linux.txt
if exist %usb%\ONE.TAG goto single
if not exist %usb%\CHECK.TAG goto done
fsutil sparse queryflag C:\Unsplit\xa-root.img
if errorlevel 1 exit /b 1
fsutil sparse queryflag C:\Unsplit\xb-root.img
if errorlevel 1 exit /b 1
powershell -NoProfile -Command "$ErrorActionPreference='Stop'; foreach ($n in 'xa','xb') {$f=Get-Item ('C:\Unsplit\'+$n+'-root.img'); if ($f.Length -ne 80GB -or -not ($f.Attributes -band [IO.FileAttributes]::SparseFile)) {exit 1}}"
if not "%errorlevel%"=="0" exit /b 1
echo PASS Windows sparse images
chkdsk C:
if not "%errorlevel%"=="0" exit /b 1
echo PASS Windows read-only CHKDSK
goto done
:single
fsutil sparse queryflag C:\Unsplit\xb-root.img
if errorlevel 1 exit /b 1
powershell -NoProfile -Command "$ErrorActionPreference='Stop'; $f=Get-Item -LiteralPath 'C:\Unsplit\xb-root.img'; if ($f.Length -ne 80GB -or -not ($f.Attributes -band [IO.FileAttributes]::SparseFile)) {exit 1}"
if errorlevel 1 exit /b 1
echo PASS Windows Ubuntu sparse image
:done
echo PASS windows
exit /b 0
:remove
rem Only runs inside the synthetic Audit Mode VM after the disk model and seed checks.
if exist S:\ exit /b 1
mountvol S: /S
if errorlevel 1 exit /b 1
powershell -NoProfile -Command "$ErrorActionPreference='Stop'; $b=Get-BitLockerVolume C:; $e=@($b.KeyProtector | Where-Object KeyProtectorType -eq 'ExternalKey'); $t=@($b.KeyProtector | Where-Object KeyProtectorType -eq 'Tpm'); if ($e.Count -ne 1 -or $t.Count -ne 1 -or $b.ProtectionStatus -ne 'On') {exit 1}; $esp=[IO.DriveInfo]::new('S:\'); if ($esp.VolumeLabel -ne 'ESPLAB' -or $esp.DriveFormat -ne 'FAT32' -or !(Test-Path -LiteralPath 'S:\EFI\Microsoft\Boot\bootmgfw.efi' -PathType Leaf)) {exit 1}; $cred='S:\EFI\Unsplit\startup.cred'; if (!(Test-Path -LiteralPath $cred -PathType Leaf)) {exit 1}; $images=@('C:\Unsplit\xa-root.img','C:\Unsplit\xb-root.img'); $items=$images+'C:\Unsplit\emergency'; foreach($p in $items) { $i=Get-Item -LiteralPath $p; if ($i.Attributes -band [IO.FileAttributes]::ReparsePoint) {exit 1}; if ($p -in $images) {if ($i.Length -ne 80GB -or !($i.Attributes -band [IO.FileAttributes]::SparseFile)) {exit 1}} elseif ($i.Length -ne 64MB) {exit 1} }; Write-Host 'PASS removal identities'; Remove-BitLockerKeyProtector -MountPoint C: -KeyProtectorId $e[0].KeyProtectorId | Out-Null; Remove-Item -LiteralPath $cred; Remove-Item -LiteralPath $items; if (Test-Path -LiteralPath $cred) {exit 1}; Write-Host 'PASS removed sealed credential'"
if errorlevel 1 exit /b 1
mountvol S: /D
if errorlevel 1 exit /b 1
:absent
if exist C:\Unsplit\xa-root.img exit /b 1
if exist C:\Unsplit\xb-root.img exit /b 1
if exist C:\Unsplit\emergency exit /b 1
manage-bde -status C:
if errorlevel 1 exit /b 1
chkdsk C:
if errorlevel 1 exit /b 1
echo PASS clean Windows fixture
goto done
