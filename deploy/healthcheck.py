#!/usr/bin/env python3
"""Внешняя проверка Content-Gen Bot: шлёт админам Telegram-алерт, если бот не в порядке.

Работает отдельно от бота (systemd-таймер раз в 5 минут, только stdlib), поэтому
сообщает и о том, что сам бот упал или завис. Пишет через Bot API тем же токеном.

Проблемы:
  - /health не отвечает;
  - планировщик остановлен;
  - нет постов дольше STALE_HOURS (если бот не на паузе);
  - systemd перезапускал бота (watchdog или падение).
Алерт уходит, если проблема держится 2 проверки подряд (рестарт сам по себе
занимает пару минут), повторяется раз в REPEAT_HOURS; после починки -- «✅ восстановлен».
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
import urllib.parse
import urllib.request
from datetime import datetime, timezone

APP_DIR = os.environ.get("APP_DIR", "/root/content_gen_bot")
STATE_FILE = os.environ.get("STATE_FILE", "/var/lib/content-gen-bot/healthcheck.json")
SERVICE = "content-gen-bot"
# Самый длинный перерыв в расписании -- ночь 19:00 -> 06:00 UTC (11 ч) + запас
STALE_HOURS = float(os.environ.get("STALE_HOURS", "13"))
REPEAT_HOURS = float(os.environ.get("REPEAT_HOURS", "6"))


def read_env(path: str) -> dict[str, str]:
    env: dict[str, str] = {}
    with open(path, encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if line and not line.startswith("#") and "=" in line:
                key, value = line.split("=", 1)
                env[key.strip()] = value.strip()
    return env


def fetch_health(port: str) -> dict | None:
    try:
        with urllib.request.urlopen(f"http://127.0.0.1:{port}/health", timeout=10) as resp:
            return json.load(resp)
    except Exception:
        return None


def systemd(prop: str) -> str:
    result = subprocess.run(
        ["systemctl", "show", SERVICE, "-p", prop, "--value"],
        capture_output=True,
        text=True,
        check=False,
    )
    return result.stdout.strip()


def find_problems(health: dict | None, now: datetime) -> list[str]:
    if health is None:
        return [f"бот не отвечает на /health (systemd: {systemd('ActiveState')})"]
    problems = []
    if not health.get("scheduler_running"):
        problems.append("планировщик остановлен")
    last = health.get("last_post_at")
    if last and not health.get("paused"):
        hours = (now - datetime.fromisoformat(last)).total_seconds() / 3600
        if hours > STALE_HOURS:
            problems.append(f"нет новых постов {hours:.0f} ч")
    return problems


def send(token: str, admin_ids: list[str], text: str) -> None:
    for chat_id in admin_ids:
        data = urllib.parse.urlencode(
            {"chat_id": chat_id, "text": text, "parse_mode": "HTML"}
        ).encode()
        try:
            urllib.request.urlopen(
                f"https://api.telegram.org/bot{token}/sendMessage", data=data, timeout=15
            )
        except Exception as exc:
            print(f"send to {chat_id} failed: {exc}", file=sys.stderr)


def load_state() -> dict:
    try:
        with open(STATE_FILE, encoding="utf-8") as f:
            return json.load(f)
    except (FileNotFoundError, ValueError):
        return {}


def save_state(state: dict) -> None:
    os.makedirs(os.path.dirname(STATE_FILE), exist_ok=True)
    with open(STATE_FILE, "w", encoding="utf-8") as f:
        json.dump(state, f)


def main() -> int:
    env = read_env(os.path.join(APP_DIR, ".env"))
    token = env.get("TELEGRAM_BOT_TOKEN", "")
    admin_ids = [i for i in env.get("ADMIN_IDS", "").split(",") if i.strip().isdigit()]
    now = datetime.now(timezone.utc)
    state = load_state()

    problems = find_problems(fetch_health(env.get("HEALTH_PORT", "8080")), now)
    messages: list[str] = []

    restarts = int(systemd("NRestarts") or 0)
    if restarts > state.get("restarts", restarts):
        messages.append(
            f"🔁 <b>Content-Gen Bot перезапускался</b> (перезапусков: {restarts - state['restarts']}): "
            "watchdog или падение. Подробности: <code>journalctl -u content-gen-bot</code>"
        )
    state["restarts"] = restarts

    streak = state.get("streak", 0) + 1 if problems else 0
    alerted_at = state.get("alerted_at")
    if problems and streak >= 2:
        repeat_due = (
            alerted_at is None
            or (now - datetime.fromisoformat(alerted_at)).total_seconds() > REPEAT_HOURS * 3600
        )
        if repeat_due or problems != state.get("problems"):
            messages.append("🚨 <b>Content-Gen Bot: проблема</b>\n• " + "\n• ".join(problems))
            state["alerted_at"] = now.isoformat()
    elif not problems and alerted_at:
        messages.append("✅ <b>Content-Gen Bot снова в порядке</b>")
        state["alerted_at"] = None
    state["streak"] = streak
    state["problems"] = problems

    if messages and token and admin_ids:
        send(token, admin_ids, "\n\n".join(messages))
    for msg in messages:
        print(msg)
    save_state(state)
    return 0


if __name__ == "__main__":
    sys.exit(main())
