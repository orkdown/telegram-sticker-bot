@echo off
title Install Dependencies - Telegram Sticker Bot
cd /d "%~dp0"

echo ========================================================
echo   Installing dependencies for Telegram Sticker Bot
echo ========================================================
echo.

python --version >nul 2>&1
if errorlevel 1 (
    echo [ERROR] Python not found in PATH!
    echo Please install Python 3.10+ from https://python.org
    pause
    exit /b 1
)

echo [1/2] Updating pip...
python -m pip install --upgrade pip

echo.
echo [2/2] Installing required packages from requirements.txt...
python -m pip install -r requirements.txt
if errorlevel 1 (
    echo.
    echo [ERROR] pip install failed.
    pause
    exit /b 1
)

echo.
echo ========================================================
echo   Installation completed successfully!
echo   You can now launch the bot via StickerBot.exe or start.bat
echo ========================================================
echo.
pause
