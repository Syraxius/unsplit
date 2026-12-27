@echo off
setlocal
wpeinit
set "out=%SystemDrive%\FIRST.TXT"
echo FLAT %SystemRoot%>%out%
%SystemRoot%\System32\check.exe readback >>%out% 2>&1
if errorlevel 1 goto done
type %SystemDrive%\UNSPLIT.TXT >>%out% 2>&1
if errorlevel 1 goto done
echo UNSPLIT-FLAT-OK>>%out%
:done
type %out%
wpeutil shutdown
