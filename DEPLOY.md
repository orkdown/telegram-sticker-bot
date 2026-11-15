# 🚀 Инструкция по развертыванию на Ubuntu 22.04 LTS VPS

В этой инструкции подробно описано, как:
1. Безопасно опубликовать проект на GitHub (без токена бота).
2. Развернуть и запустить бота на сервере Ubuntu 22.04 LTS (через **systemd-службу** или **Docker**).
3. Обновлять бота одной командой.

---

## Часть 1. Публикация репозитория на GitHub

Файлы `.gitignore` уже настроены так, чтобы ваш личный токен (`config.json`, `.env`), временные файлы и локальные базы данных **никогда не попали в публичный доступ**.

### 1. Инициализация и первый коммит на локальном ПК:
Откройте терминал в папке проекта и выполните:

```bash
git init
git add .
git status
```
*(Убедитесь, что `config.json` и `.env` отсутствуют в списке индексированных файлов)*

```bash
git commit -m "Initial commit: Telegram Sticker & Video Bot v2.0"
```

### 2. Привязка к GitHub и отправка:
Создайте новый репозиторий на GitHub (например, `telegram-sticker-bot`) и выполните:

```bash
git branch -M main
git remote add origin https://github.com/ВАШ_ЛОГИН/telegram-sticker-bot.git
git push -u origin main
```

---

## Часть 2. Развертывание на Ubuntu 22.04 LTS

### Вариант А: Запуск через Systemd (Рекомендуется)

Этот способ обеспечивает работу бота 24/7 в фоне, автоматический перезапуск при сбоях и старт при перезагрузке сервера.

#### 1. Обновите пакеты сервера и установите зависимости:
```bash
sudo apt update && sudo apt upgrade -y
sudo apt install -y python3 python3-pip python3-venv ffmpeg git curl
```

Проверьте установку FFmpeg:
```bash
ffmpeg -version
```

#### 2. Клонируйте проект в `/opt/stickerbot`:
```bash
sudo git clone https://github.com/ВАШ_ЛОГИН/telegram-sticker-bot.git /opt/stickerbot
cd /opt/stickerbot
```

#### 3. Создайте виртуальное окружение и установите Python-зависимости:
```bash
sudo python3 -m venv venv
sudo ./venv/bin/pip install --upgrade pip
sudo ./venv/bin/pip install -r requirements.txt
```

#### 4. Настройте конфигурацию с токеном:
Скопируйте пример файла окружения:
```bash
sudo cp .env.example .env
```
Откройте `.env` в редакторе:
```bash
sudo nano .env
```
Укажите ваш токен бота:
```env
BOT_TOKEN=123456789:ABCdefGhIJKlmNoPQRsTUVwxyZ
```
Сохраните файл (`Ctrl+O`, затем `Enter`, для выхода `Ctrl+X`).

*(Также можно создать `config.json` с содержимым `{"bot_token": "ВАШ_ТОКЕН"}`).*

#### 5. Настройте права доступа:
```bash
sudo mkdir -p /opt/stickerbot/database /opt/stickerbot/temp
sudo chmod -R 755 /opt/stickerbot
```

#### 6. Установите и запустите службу systemd:
Скопируйте готовый unit-файл в системный каталог:
```bash
sudo cp /opt/stickerbot/stickerbot.service /etc/systemd/system/stickerbot.service
```

Перечитайте конфигурацию systemd, включите автозапуск и запустите службу:
```bash
sudo systemctl daemon-reload
sudo systemctl enable stickerbot
sudo systemctl start stickerbot
```

#### 7. Проверка статуса и логов:
Проверить статус службы:
```bash
sudo systemctl status stickerbot
```

Просмотр логов в реальном времени:
```bash
sudo journalctl -u stickerbot -f
```

---

### Вариант Б: Запуск через Docker и Docker Compose

Если вы предпочитаете контейнеризацию:

#### 1. Установите Docker и Docker Compose на Ubuntu 22.04:
```bash
sudo apt update
sudo apt install -y docker.io docker-compose-v2 git
sudo systemctl enable --now docker
```

#### 2. Клонируйте репозиторий:
```bash
git clone https://github.com/ВАШ_ЛОГИН/telegram-sticker-bot.git
cd telegram-sticker-bot
```

#### 3. Настройте токен:
```bash
cp .env.example .env
nano .env
```
Вставьте токен: `BOT_TOKEN=ВАШ_ТОКЕН`

#### 4. Запустите контейнер:
```bash
docker compose up -d --build
```

#### 5. Просмотр логов:
```bash
docker compose logs -f
```

---

## Часть 3. Как обновлять бота на сервере

Когда вы вносите изменения в код на своем компьютере и отправляете их в GitHub (`git push`), для обновления на сервере достаточно выполнить:

### Для Systemd:
```bash
cd /opt/stickerbot
sudo git pull
sudo ./venv/bin/pip install -r requirements.txt
sudo systemctl restart stickerbot
```

### Для Docker:
```bash
cd ~/telegram-sticker-bot
git pull
docker compose up -d --build
```

---

## Полезные команды управления

| Действие | Команда |
| :--- | :--- |
| **Перезапустить бота** | `sudo systemctl restart stickerbot` |
| **Остановить бота** | `sudo systemctl stop stickerbot` |
| **Посмотреть живой лог** | `sudo journalctl -u stickerbot -f` |
| **Проверить статус** | `sudo systemctl status stickerbot` |
