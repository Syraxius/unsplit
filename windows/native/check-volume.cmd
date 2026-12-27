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
if not exist %volume%\Unsplit\W4.OK goto report
chkdsk %volume% >>%out% 2>&1
if errorlevel 1 goto report
echo DONE check-volume>>%out%
:report
type %out%
copy /y %out% %usb%\report.txt
:end
wpeutil shutdown
