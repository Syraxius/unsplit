@echo off
setlocal
wpeinit
set "usb="
for %%L in (C D E F G H I J K) do if exist %%L:\OPTDPE.TAG set "usb=%%L:"
if not defined usb goto end
set "out=%usb%\pe.log"
echo select disk 0 >X:\id.txt
echo detail disk>>X:\id.txt
diskpart /s X:\id.txt >%out% 2>&1
set "safe="
for /f "tokens=1" %%R in (%out%) do if "%%R"=="UNSPLIT-AUTH-LAB" set "safe=1"
if not defined safe goto end
if exist W:\ goto end
if exist S:\ goto end
(
echo select disk 0
echo convert gpt
echo create partition efi size=512
echo format quick fs=fat32 label=ESPLAB
echo assign letter=S
echo create partition msr size=16
echo create partition primary
echo format quick fs=ntfs label=WINLAB
echo assign letter=W
echo list partition
)>X:\prepare.txt
diskpart /s X:\prepare.txt >>%out% 2>&1
if errorlevel 1 goto end
if exist W:\Windows goto end
mkdir W:\Scratch
if errorlevel 1 goto end
dism /Apply-Image /ImageFile:%usb%\install.swm /SWMFile:%usb%\install*.swm /Index:1 /ApplyDir:W:\ /ScratchDir:W:\Scratch >>%out% 2>&1
if errorlevel 1 goto end
if not exist W:\Windows\Panther mkdir W:\Windows\Panther
copy /y %usb%\audit.xml W:\Windows\Panther\Unattend.xml >>%out% 2>&1
if errorlevel 1 goto end
copy /y %usb%\probe.cmd "W:\ProgramData\Microsoft\Windows\Start Menu\Programs\Startup\LabProbe.cmd" >>%out% 2>&1
if errorlevel 1 goto end
mkdir W:\Unsplit
echo US-WIN-AUTH-LAB>W:\Unsplit\seed.txt
bcdboot W:\Windows /s S: /f UEFI >>%out% 2>&1
if errorlevel 1 goto end
echo PASS deploy>>%out%
:end
wpeutil shutdown
