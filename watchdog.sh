#!/usr/bin/env bash
# watchdog.sh — restart the Echo bot if it is not running.
#
# Run every few minutes from a scheduled job (cron). It is safe to run often:
# it exits immediately if the bot is already up, and refuses to start the bot
# if .env is missing or still holds placeholders.
#
# Why a watchdog: files outside $HOME (including /etc/systemd) do NOT survive
# VM replacement, and there is no user systemd bus on this VM — so a cron-run
# watchdog is the persistence mechanism. The bot lives in ~/workspace/echo-bot,
# which does survive.

set -u

BOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
cd "$BOT_DIR" || exit 1

if [ ! -f .env ]; then
    echo "watchdog: .env missing — not starting (copy .env.example to .env first)"
    exit 1
fi

if grep -q "PASTE_YOUR_" .env; then
    echo "watchdog: .env still holds placeholders — not starting"
    exit 1
fi

if pgrep -f "[b]ot.py" >/dev/null 2>&1; then
    exit 0
fi

echo "watchdog: Echo is down — restarting"
nohup "$BOT_DIR/.venv/bin/python" "$BOT_DIR/bot.py" >> "$BOT_DIR/bot.log" 2>&1 &
echo "watchdog: started Echo bot (pid $!)"
