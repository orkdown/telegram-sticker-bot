@echo off
title Telegram Sticker Bot
cd /d "%~dp0"

:: 1. If StickerBot.exe exists, run it directly
if exist "%~dp0StickerBot.exe" (
    "%~dp0StickerBot.exe" %*
    goto :end
)

:: 2. Otherwise run PowerShell launcher (native UTF-8 & full Cyrillic support)
if exist "%~dp0start.ps1" (
    powershell.exe -NoProfile -ExecutionPolicy Bypass -File "%~dp0start.ps1" %*
    goto :end
)

:: 3. Fallback to basic python launch
if exist "%~dp0bin\ffmpeg.exe" set "PATH=%~dp0bin;%PATH%"
python main.py
if errorlevel 1 pause

:end
exit /b %errorlevel%
