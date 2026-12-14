@echo off
REM =====================================================================
REM  SABv3 HTML GUI launcher  (new single-file HTML front-end)
REM
REM  Starts the Python backend (which owns the USB-CDC board), waits until
REM  it is listening, then opens http://127.0.0.1:8321/ in your browser.
REM
REM  The backend owns the serial port; the browser only talks over a
REM  WebSocket, so there is no "port already open" error -- the COM port
REM  is chosen HERE, not in the browser.
REM
REM  Usage:
REM      run_html_gui.bat            auto-detects the DSP by HELLO
REM      run_html_gui.bat COM7       override the COM port
REM      run_html_gui.bat mock       no hardware -- simulated device
REM
REM  The browser is the only supported GUI.
REM =====================================================================
setlocal
cd /d "%~dp0"

set "PYTHON=py -3.11"
set "HOST=127.0.0.1"
set "PORT_HTTP=8321"

set "PORT=%~1"
set "URL=http://%HOST%:%PORT_HTTP%/"

REM An existing server may be the simulator. Never open it as though this
REM invocation had started a board connection.
netstat -an | findstr /c:":%PORT_HTTP%" | findstr /c:"LISTENING" >nul 2>&1
if not errorlevel 1 (
    echo  Port %PORT_HTTP% is already in use. Close the existing GUI server first.
    pause
    exit /b 1
)

echo.
echo  SABv3 HTML GUI
echo  --------------
REM Start the backend in the background of this window (no new console).
if /I "%PORT%"=="mock" (
    echo  device : mock (simulated, no hardware)
    start /b %PYTHON% web\server.py --mock --host %HOST% --port %PORT_HTTP%
) else if "%PORT%"=="" (
    echo  device : auto-detect by HELLO
    start /b %PYTHON% web\server.py --host %HOST% --port %PORT_HTTP%
) else (
    echo  device : %PORT%
    start /b %PYTHON% web\server.py %PORT% --host %HOST% --port %PORT_HTTP%
)
echo  url    : %URL%

REM Wait until the HTTP port is actually listening (max ~15s).
set "TRIES=0"
:wait
timeout /t 1 /nobreak >nul
netstat -an | findstr /c:":%PORT_HTTP%" | findstr /c:"LISTENING" >nul 2>&1
if not errorlevel 1 goto :ready
set /a TRIES+=1
if %TRIES% LSS 15 goto :wait
echo.
echo  Backend did not start within 15s -- check the logs above.
pause
exit /b 1

:ready
echo.
echo  Backend is up. Opening %URL% in your browser...
start "" "%URL%"
echo.
echo  Running. Keep this window open; close it (or press Ctrl+C) to stop.
pause
endlocal
