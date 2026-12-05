@echo off
setlocal DisableDelayedExpansion
set "ROLE=%~1"
if "%ROLE%"=="manager" goto find_blender
if "%ROLE%"=="worker" goto find_blender
exit /b 2

:find_blender
title queuetie %ROLE%
set "BLENDER_EXE=%QUEUETIE_BLENDER%"
if not defined BLENDER_EXE for /f "delims=" %%I in ('where blender.exe 2^>nul') do if not defined BLENDER_EXE set "BLENDER_EXE=%%I"
if not defined BLENDER_EXE for /f "delims=" %%I in ('dir /ad /b /o-n "%ProgramFiles%\Blender Foundation\Blender *" 2^>nul') do if not defined BLENDER_EXE if exist "%ProgramFiles%\Blender Foundation\%%I\blender.exe" set "BLENDER_EXE=%ProgramFiles%\Blender Foundation\%%I\blender.exe"
if not defined BLENDER_EXE (
    echo Select blender.exe in the file picker.
    for /f "usebackq delims=" %%I in (`powershell -NoProfile -STA -Command "Add-Type -AssemblyName System.Windows.Forms; $d = New-Object System.Windows.Forms.OpenFileDialog; $d.Filter = 'Blender executable|blender.exe'; if ($d.ShowDialog() -eq 'OK') { $d.FileName }"`) do set "BLENDER_EXE=%%I"
)
if not defined BLENDER_EXE (
    echo No Blender executable selected. Install Blender and try again.
    pause
    exit /b 1
)
"%BLENDER_EXE%" --background --factory-startup --disable-autoexec --python-exit-code 1 --python "%~dp0%ROLE%_start.py"
if errorlevel 1 (
    echo queuetie stopped. Check the message above.
    pause
    exit /b 1
)
