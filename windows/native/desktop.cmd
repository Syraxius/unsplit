@echo off
setlocal
cd /d %SystemDrive%\Unsplit
if not exist "check.exe" exit /b 1
if not exist "%SystemDrive%\UNSPLIT.TXT" exit /b 1
set n=1
if exist W1.LOG set n=2
if exist W2.LOG set n=3
if exist W3.LOG set n=4
if exist W4.LOG exit /b
call :test >W%n%.LOG 2>&1
type W%n%.LOG
if not exist W%n%.OK exit /b 1
shutdown /s /t 5
exit /b
:test
ver
echo system=%SystemRoot%
whoami
tasklist /fi "IMAGENAME eq explorer.exe" | findstr /i explorer.exe
if errorlevel 1 exit /b 1
sc query unsplit
check.exe readback
if errorlevel 1 exit /b 1
powercfg /hibernate off
if errorlevel 1 exit /b 1
type %SystemDrive%\UNSPLIT.TXT
if "%n%"=="1" (
  fsutil file createnew RESCUE.BIN 1073741824
  if errorlevel 1 exit /b 1
)
meter.exe report
if errorlevel 1 exit /b 1
if "%n%"=="1" (
  fsutil file createnew WIN.BIN 67108864
  if errorlevel 1 exit /b 1
) else (
  type L%n%.TXT
  if errorlevel 1 exit /b 1
  if not exist linux.img exit /b 1
)
if "%n%"=="2" del WIN.BIN
if "%n%"=="4" if exist Pressure.bin exit /b 1
meter.exe report
if errorlevel 1 exit /b 1
echo PASS WINDOWS %n%
>W%n%.OK echo WINDOWS-%n%
exit /b
