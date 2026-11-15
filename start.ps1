# Telegram Sticker Bot - PowerShell Launcher
$OutputEncoding = [System.Text.Encoding]::UTF8
[Console]::OutputEncoding = [System.Text.Encoding]::UTF8
[Console]::InputEncoding = [System.Text.Encoding]::UTF8
$Host.UI.RawUI.WindowTitle = "Telegram Sticker Bot"

$ScriptDir = Split-Path -Parent $MyInvocation.MyCommand.Path
Set-Location $ScriptDir

Write-Host "========================================================" -ForegroundColor Cyan
Write-Host "        🤖 Telegram Sticker Bot - Запуск" -ForegroundColor Cyan
Write-Host "========================================================" -ForegroundColor Cyan
Write-Host ""

# 1. Проверка Python
$pythonCmd = Get-Command python -ErrorAction SilentlyContinue
if (-not $pythonCmd) {
    $pythonCmd = Get-Command py -ErrorAction SilentlyContinue
}

if (-not $pythonCmd) {
    Write-Host "[ОШИБКА] Python не найден на вашем компьютере!" -ForegroundColor Red
    Write-Host "Пожалуйста, установите Python 3.10+ с сайта https://python.org"
    Write-Host "При установке обязательно отметьте галочку 'Add Python to PATH'."
    Write-Host ""
    Read-Host "Нажмите Enter для выхода..."
    exit 1
}

# 2. Подключение встроенного FFmpeg
$binDir = Join-Path $ScriptDir "bin"
if (Test-Path $binDir) {
    $env:PATH = "$binDir;$env:PATH"
}

# 3. Настройка и выбор токена
$defaultToken = "8927945768:AAHvANSgzjtvnQdjVCocr0knqDKCNym-SXo"
$currentToken = $defaultToken
$envPath = Join-Path $ScriptDir ".env"

if (Test-Path $envPath) {
    $lines = Get-Content $envPath
    foreach ($line in $lines) {
        if ($line -match "^\s*BOT_TOKEN\s*=\s*(.+)$") {
            $val = $matches[1].Trim()
            if ($val -and $val -ne "YOUR_TELEGRAM_BOT_TOKEN_HERE") {
                $currentToken = $val
            }
        }
    }
}

Write-Host "========================================================" -ForegroundColor Yellow
Write-Host "🔑 Текущий токен бота:" -ForegroundColor Yellow
Write-Host "   $currentToken" -ForegroundColor White
Write-Host "========================================================" -ForegroundColor Yellow
Write-Host "Нажмите Enter для запуска с этим токеном" -ForegroundColor Gray
Write-Host "или вставьте новый токен для смены:" -ForegroundColor Gray

$inputToken = Read-Host "Ввод"
if ($inputToken -and $inputToken.Trim() -ne "") {
    $currentToken = $inputToken.Trim()
    Set-Content -Path $envPath -Value "BOT_TOKEN=$currentToken" -Encoding utf8
    Write-Host "[OK] Новый токен сохранен в .env!" -ForegroundColor Green
    Write-Host ""
} else {
    Set-Content -Path $envPath -Value "BOT_TOKEN=$currentToken" -Encoding utf8
    Write-Host "[OK] Используется токен по умолчанию." -ForegroundColor Green
    Write-Host ""
}

# 4. Запуск бота
Write-Host "[СТАРТ] Запуск Telegram бота..." -ForegroundColor Green
Write-Host ""

$mainPy = Join-Path $ScriptDir "main.py"
& $pythonCmd.Source $mainPy

if ($LASTEXITCODE -ne 0) {
    Write-Host ""
    Write-Host "[ОШИБКА] Бот завершился с кодом ошибки $LASTEXITCODE." -ForegroundColor Red
    Read-Host "Нажмите Enter для выхода..."
}
