@echo off
rem ============================================================================
rem  Double-click this file to start Newsdesk.
rem  (Kept ASCII-only on purpose: cmd.exe reads .cmd files in the OEM codepage,
rem   so Chinese text here would come out as mojibake. The PowerShell scripts
rem   it calls are UTF-8 and print Chinese fine.)
rem ============================================================================
chcp 65001 >nul
set NEWSDESK_LAUNCHED_FROM_CMD=1
powershell.exe -NoProfile -ExecutionPolicy Bypass -File "%~dp0scripts\start.ps1" %*
if errorlevel 1 pause
