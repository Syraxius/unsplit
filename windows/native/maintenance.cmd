@echo off
setlocal
wpeinit
set "usb="
set "volume="
for %%L in (C D E F G H I J K) do (
  if exist %%L:\UNSPLIT.TAG set "usb=%%L:"
  if exist %%L:\UNSPLIT.TXT set "volume=%%L:"
)
if not defined usb goto end
set "out=X:\report.txt"
X:\Windows\System32\check.exe readback >%out% 2>&1
if errorlevel 1 goto report
if not defined volume goto report
if not exist %volume%\Unsplit\READY.OK goto report
type %volume%\Unsplit\LAST.LOG >>%out%
if not exist %usb%\REMOVE.TAG goto check
if not exist %volume%\Unsplit\linux.img goto report
del %volume%\Unsplit\linux.img
if exist %volume%\Unsplit\linux.img goto report
del %volume%\Unsplit\RESCUE.BIN
if exist %volume%\Unsplit\RESCUE.BIN goto report
echo Windows only>%volume%\Unsplit\DETACHED.OK
if errorlevel 1 goto report
echo PASS detached>>%out%
:check
chkdsk %volume% >>%out% 2>&1
if errorlevel 1 goto report
echo DONE maintenance>>%out%
:report
type %out%
copy /y %out% %usb%\report.txt
:end
wpeutil shutdown
