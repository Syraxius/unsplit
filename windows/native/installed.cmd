@echo off
setlocal
cd /d %SystemDrive%\Unsplit || exit /b 1
if not exist "%SystemDrive%\UNSPLIT.TXT" exit /b 1
check.exe readback || exit /b 1
if exist S:\ exit /b 1
mountvol S: /S || exit /b 1
if not exist S:\USBOOT.TXT goto end
call :test >LAST.LOG 2>&1
if errorlevel 1 goto failed
copy /b /y S:\USBOOT.TXT READY.OK || goto failed
copy /b /y READY.OK S:\USBOOT.OK || goto failed
if exist S:\US_AUTO.TAG goto stop
:end
mountvol S: /D
exit /b
:failed
type LAST.LOG
:stop
mountvol S: /D
shutdown /s /t 3
exit /b
:test
ver
whoami
tasklist /fi "IMAGENAME eq explorer.exe" | findstr /i explorer.exe
if errorlevel 1 exit /b 1
sc query unsplit | findstr RUNNING
if errorlevel 1 exit /b 1
powercfg /hibernate off || exit /b 1
if exist DETACHED.OK goto report
if not exist RESCUE.BIN fsutil file createnew RESCUE.BIN 1073741824
if not exist RESCUE.BIN exit /b 1
:report
meter.exe report || exit /b 1
echo PASS installed desktop
exit /b 0
