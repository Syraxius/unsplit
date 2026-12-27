@echo off
setlocal
wpeinit
set "usb="
set "volume="
for %%L in (C D E F G H I J K) do if exist %%L:\UNSPLIT.TAG set "usb=%%L:"
if not defined usb goto end
set "out=X:\report.txt"
X:\Windows\System32\check.exe readback >%out% 2>&1
if errorlevel 1 goto report
for %%L in (C D E F G H I J K) do if exist %%L:\UNSPLIT.TXT set "volume=%%L:"
if not defined volume goto report
@DEPLOY@
if not exist %volume%\Windows\System32\drivers\unsplit.sys goto report
if exist S:\ goto report
mountvol S: /S >>%out% 2>&1
if exist S:\ goto make
echo select disk 0 >X:\esp.txt
echo select partition 1 >>X:\esp.txt
echo assign letter=S >>X:\esp.txt
diskpart /s X:\esp.txt >>%out% 2>&1
:make
if not exist S:\ goto report
if exist S:\UNSPLIT.TAG goto report
bcdboot %volume%\Windows /s S: /f UEFI >>%out% 2>&1
if errorlevel 1 goto report
bcdedit /store S:\EFI\Microsoft\Boot\BCD /set {default} testsigning on >>%out% 2>&1
if errorlevel 1 goto report
@WINPE_OPTIONS@
bcdedit /store S:\EFI\Microsoft\Boot\BCD /enum >>%out% 2>&1
echo DONE prepare>>%out%
:report
type %out%
copy /y %out% %usb%\report.txt
:end
wpeutil shutdown
