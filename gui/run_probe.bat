@echo off
rem End-to-end probe of the new DSP commands (preset up/down, mode A/B/C/D).
rem   no arg  -> auto-detect the DSP USB (VID 0483 PID 3042)
rem   COMx    -> use that port
rem   --mock  -> test the same logic against the in-process mock
setlocal
cd /d "%~dp0"
"C:\Users\pappr\AppData\Local\Programs\Python\Python311\python.exe" probe_new_cmds.py %*
echo.
pause
