@echo off
call "%~dp0Runtime\launch.cmd" worker
exit /b %errorlevel%
