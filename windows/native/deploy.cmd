if exist %volume%\Windows goto report
if not exist %usb%\install.swm goto report
mkdir %volume%\Scratch
if errorlevel 1 goto report
dism /Apply-Image /ImageFile:%usb%\install.swm /SWMFile:%usb%\install*.swm /Index:1 /ApplyDir:%volume%\ /ScratchDir:%volume%\Scratch >>%out% 2>&1
if errorlevel 1 goto report
chkdsk %volume% >>%out% 2>&1
if errorlevel 1 goto report
echo PASS deployment>>%out%
