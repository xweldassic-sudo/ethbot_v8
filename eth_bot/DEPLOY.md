# Развёртывание трёх ботов на VPS

Один репозиторий, три папки. `bot.py` и `config.py` у всех версий идентичны,
различается только `strategy.py`:

| Папка | Версия | strategy.py |
|---|---|---|
| `v8/`  | v8_conflict | 914 строк |
| `v10/` | v10_conflict | 931 строка |
| `v13/` | v13_trend-memory_conflict | 931 строка |

Каждый бот работает в своей папке и держит своё состояние в `data/state.json`.
Запускать два бота из одной папки нельзя — они перезапишут состояние друг друга.

---

## 1. Проверка сервера

```bash
free -m          # нужно >= 1980 MB total
python3 -V       # нужно >= 3.9
git --version
```

## 2. Системные пакеты

```bash
apt update
apt install -y python3-venv python3-pip git curl tzdata
```

## 3. Пользователь и каталоги

```bash
useradd -r -m -d /opt/ethbot -s /bin/bash ethbot
mkdir -p /opt/ethbot
chown -R ethbot:ethbot /opt/ethbot
```

## 4. Swap (страховка от утечек)

```bash
fallocate -l 2G /swapfile && chmod 600 /swapfile && mkswap /swapfile && swapon /swapfile
echo '/swapfile none swap sw 0 0' >> /etc/fstab
printf 'vm.swappiness=10\n' > /etc/sysctl.d/99-swap.conf && sysctl --system
```

## 5. Код

Приватный репозиторий — сначала deploy key:

```bash
sudo -u ethbot mkdir -p /home/ethbot/.ssh
sudo -u ethbot ssh-keygen -t ed25519 -f /home/ethbot/.ssh/id_ed25519 -N "" -C "ethbot@vps"
cat /home/ethbot/.ssh/id_ed25519.pub
```

Добавить вывод в GitHub: Settings -> Deploy keys (без права записи). Затем:

```bash
sudo -u ethbot git clone git@github.com:ЛОГИН/eth-bot.git /opt/ethbot/src
ls /opt/ethbot/src           # v8 v10 v13 .gitignore DEPLOY.md
```

Публичный репозиторий — то же самое, но `https://github.com/ЛОГИН/eth-bot.git`.

## 6. Зависимости

```bash
python3 -m venv /opt/ethbot/venv
/opt/ethbot/venv/bin/pip install -q --upgrade pip
/opt/ethbot/venv/bin/pip install -q -r /opt/ethbot/src/v8/requirements.txt
chown -R ethbot:ethbot /opt/ethbot/venv
```

## 7. Настройки .env (по одному на бота)

```bash
sudo -u ethbot cp /opt/ethbot/src/v8/.env.example /opt/ethbot/src/v8/.env
sudo -u ethbot nano /opt/ethbot/src/v8/.env
```

```ini
TELEGRAM_TOKEN=токен_от_BotFather
CHAT_ID=0
TELEGRAM_PROXY=
```

`CHAT_ID=0` — режим настройки: работают только `/start` и `/id`.

## 8. Получить CHAT_ID

```bash
cd /opt/ethbot/src/v8
sudo -u ethbot /opt/ethbot/venv/bin/python bot.py
```

Написать боту в Telegram: `/start`, затем `/id`. Вписать ID в `CHAT_ID`,
остановить `Ctrl+C`. Повторить для `v10` и `v13` — у каждого свой чат.

## 9. systemd

`/etc/systemd/system/ethbot@.service`:

```ini
[Unit]
Description=ETH bot %i
After=network-online.target
Wants=network-online.target

[Service]
Type=simple
User=ethbot
Group=ethbot
WorkingDirectory=/opt/ethbot/src/%i
Environment=PYTHONUNBUFFERED=1
ExecStart=/opt/ethbot/venv/bin/python bot.py
Restart=always
RestartSec=10
MemoryMax=500M
StandardOutput=append:/var/log/ethbot-%i.log
StandardError=append:/var/log/ethbot-%i.log

[Install]
WantedBy=multi-user.target
```

```bash
touch /var/log/ethbot-v8.log /var/log/ethbot-v10.log /var/log/ethbot-v13.log
chown ethbot:ethbot /var/log/ethbot-*.log
systemctl daemon-reload
```

`ExecStart` — именно `python bot.py`, **без** `--worker`: супервизор
внутри бота держит дочерний процесс живым и перезапускает его.

## 10. Запуск по одному

```bash
systemctl enable --now ethbot@v8
sleep 15
systemctl status ethbot@v8 --no-pager
free -m
```

Если свободной памяти больше 1 ГБ — остальные:

```bash
systemctl enable --now ethbot@v10
systemctl enable --now ethbot@v13
systemctl status 'ethbot@*' --no-pager
```

## 11. Обновление кода

```bash
sudo -u ethbot git -C /opt/ethbot/src pull
systemctl restart ethbot@v8 ethbot@v10 ethbot@v13
```

`.env`, `data/` и `logs/` в `.gitignore` — обновление их не тронет.

## 12. Логи и диагностика

```bash
tail -f /var/log/ethbot-v8.log
journalctl -u 'ethbot@*' -n 50 --no-pager
systemctl status 'ethbot@*' --no-pager
ps aux --sort=-rss | head -8
```
