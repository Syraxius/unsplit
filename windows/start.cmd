@echo off
setlocal
title Unsplit disk test
echo Starting WinPE
wpeinit
set "out=X:\report.txt"
set "usb="
for %%L in (C D E F G H I J K) do if exist %%L:\UNSPLIT.TAG set "usb=%%L:"
if not defined usb goto end
set "mode=@MODE@"
if "%mode%"=="control" goto start
if "%mode%"=="blank" goto start
if "%mode%"=="readback" goto start
goto end

:start
ver >%out%
echo Stage %mode% >>%out%
echo list disk>X:\list.txt
echo select disk 0 >>X:\list.txt
echo detail disk>>X:\list.txt
echo list partition>>X:\list.txt
diskpart /s X:\list.txt >>%out% 2>&1
type %out%
copy /y %out% %usb%\report.txt
X:\Windows\System32\check.exe %mode% >>%out% 2>&1
if errorlevel 1 goto report
if "%mode%"=="control" goto success
if "%mode%"=="readback" goto readback
if exist W:\ goto report
echo select disk 0 >X:\create.txt
echo convert gpt>>X:\create.txt
echo create partition efi size=128 >>X:\create.txt
echo format quick fs=fat32 label=SYSTEM>>X:\create.txt
echo create partition msr size=16 >>X:\create.txt
echo create partition primary>>X:\create.txt
echo format quick fs=ntfs label=UNSPLIT>>X:\create.txt
echo assign letter=W>>X:\create.txt
echo list partition>>X:\create.txt
diskpart /s X:\create.txt >>%out% 2>&1
if errorlevel 1 goto report
echo UNSPLIT-WINPE-MARKER>W:\UNSPLIT.TXT
if errorlevel 1 goto report
type W:\UNSPLIT.TXT >>%out% 2>&1
if errorlevel 1 goto report
goto success

:readback
for %%L in (C D E F G H I J K W) do if exist %%L:\UNSPLIT.TXT (
  set /p marker=<%%L:\UNSPLIT.TXT
  type %%L:\UNSPLIT.TXT >>%out%
)
if not "%marker%"=="UNSPLIT-WINPE-MARKER" goto report

:success
echo DONE %mode%>>%out%
:report
type %out%
copy /y %out% %usb%\report.txt
:end
wpeutil shutdown
