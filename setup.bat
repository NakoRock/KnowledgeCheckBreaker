@echo off
rem Keep this file ASCII only: with "chcp 65001", cmd misreads batch files that contain multi-byte characters.
rem SF6 is often under "Program Files (x86)": never use %~dp0 inside ( ) blocks, branch with goto instead.
chcp 65001 >nul
title Knowledge Check Breaker - setup
cd /d "%~dp0analyzer"
call :find_python
if not defined PY goto nopython
%PY% kcb_setup.py %*
pause
exit /b

:find_python
set "PY="
rem The bundled Python (python folder) comes first.
if exist "%~dp0python\python.exe" set PY="%~dp0python\python.exe"
if defined PY exit /b
python --version >nul 2>nul
if not errorlevel 1 set "PY=python"
if defined PY exit /b
py -3 --version >nul 2>nul
if not errorlevel 1 set "PY=py -3"
exit /b

:nopython
type "%~dp0analyzer\no_python.txt"
pause
exit /b 1
