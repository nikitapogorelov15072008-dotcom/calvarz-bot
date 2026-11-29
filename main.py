# Calvarz — Telegram-бот для приёма заявок на реферальный бонус.
# Работает на Python без сторонних библиотек (только стандартная библиотека).
# Запуск на iPhone: Pyto / Pythonista (пока приложение открыто).

import json
import os
import sqlite3
import time
import urllib.parse
import urllib.request
from datetime import datetime

# ================= НАСТРОЙКИ =================
BOT_TOKEN = "ВСТАВЬТЕ_СЮДА_ТОКЕН_BOTFATHER"
ADMIN_ID = 123456789  # Замените на свой числовой Telegram ID
BOT_NAME = "Calvarz"
REWARD_AMOUNT = "10"  # Размер награды (текст для уведомления)
REWARD_NAME = "игровой валюты Arizona RP"
DB_FILE = "calvarz.sqlite3"
# ==============================================

API = "https://api.telegram.org/bot" + BOT_TOKEN + "/"
offset = 0
user_steps = {}  # user_id -> "photo" или "nickname"
drafts = {}      # user_id -> {"photo_id": ...}


def api(method, data=None, timeout=60):
    data = data or {}
    encoded = urllib.parse.urlencode(data).encode()
    req = urllib.request.Request(API + method, data=encoded)
    with urllib.request.urlopen(req, timeout=timeout) as response:
        result = json.loads(response.read().decode("utf-8"))
    if not result.get("ok"):
        raise RuntimeError(result.get("description", "Telegram API error"))
    return result["result"]


def db_connect():
    conn = sqlite3.connect(DB_FILE)
    conn.row_factory = sqlite3.Row
    return conn


def init_db():
    with db_connect() as conn:
        conn.execute("""
            CREATE TABLE IF NOT EXISTS applications (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                user_id INTEGER NOT NULL,
                username TEXT,
                nickname TEXT NOT NULL,
                photo_id TEXT NOT NULL,
                status TEXT NOT NULL DEFAULT 'pending',
                created_at TEXT NOT NULL
            )
        """)


def send_message(chat_id, text, reply_markup=None):
    data = {"chat_id": chat_id, "text": text}
    if reply_markup:
        data["reply_markup"] = json.dumps(reply_markup, ensure_ascii=False)
    return api("sendMessage", data)


def main_keyboard():
    return {"keyboard": [[{"text": "Получить"}]], "resize_keyboard": True}


def inline_review_keyboard(app_id):
    return {
        "inline_keyboard": [[
            {"text": "✅ Одобрить", "callback_data": f"approve:{app_id}"},
            {"text": "❌ Отклонить", "callback_data": f"reject:{app_id}"}
        ]]
    }


def start_user(chat_id, first_name=""):
    text = (
        f"Привет, {first_name or 'друг'}! Этот бот создан для упрощения "
        f"выдачи реферального бонуса от {BOT_NAME} 🤍\n\n"
        "Нажми «Получить», чтобы отправить заявку."
    )
    send_message(chat_id, text, main_keyboard())


def handle_photo(message):
    user = message["from"]
    user_id = user["id"]
    photos = message.get("photo", [])
    if not photos:
        send_message(user_id, "Не вижу фото. Пришли именно скриншот или фотографию.")
        return
    photo_id = photos[-1]["file_id"]
    drafts[user_id] = {"photo_id": photo_id}
    user_steps[user_id] = "nickname"
    send_message(
        user_id,
        "Теперь отправь свой игровой ник Arizona RP отдельным сообщением.\n"
        "Проверь, чтобы ник был написан без ошибок."
    )


def submit_application(user_id, nickname):
    draft = drafts.get(user_id)
    if not draft:
        user_steps.pop(user_id, None)
        send_message(user_id, "Заявка сбросилась. Нажми «Получить» и начни заново.")
        return

    user = draft.get("user", {})
    username = user.get("username", "")
    with db_connect() as conn:
        cur = conn.execute(
            """INSERT INTO applications
               (user_id, username, nickname, photo_id, status, created_at)
               VALUES (?, ?, ?, ?, 'pending', ?)""",
            (user_id, username, nickname, draft["photo_id"],
             datetime.now().strftime("%Y-%m-%d %H:%M:%S"))
        )
        app_id = cur.lastrowid

    caption = (
        f"🆕 Заявка #{app_id}\n"
        f"Игровой ник: {nickname}\n"
        f"Пользователь: {('@' + username) if username else 'без username'}\n"
        f"Telegram ID: {user_id}\n"
        "Статус: ожидает проверки"
    )
    api("sendPhoto", {
        "chat_id": ADMIN_ID,
        "photo": draft["photo_id"],
        "caption": caption,
        "reply_markup": json.dumps(inline_review_keyboard(app_id), ensure_ascii=False)
    })
    drafts.pop(user_id, None)
    user_steps.pop(user_id, None)
    send_message(
        user_id,
        "✅ Заявка отправлена администратору!\n"
        "После проверки ты получишь сообщение о результате."
    )


def show_admin(chat_id):
    with db_connect() as conn:
        rows = conn.execute(
            "SELECT id, user_id, nickname, created_at FROM applications "
            "WHERE status='pending' ORDER BY id DESC LIMIT 10"
        ).fetchall()
    if not rows:
        send_message(chat_id, "📋 Новых заявок нет.")
        return
    send_message(chat_id, "📋 Последние ожидающие заявки:")
    for row in rows:
        send_message(
            chat_id,
            f"Заявка #{row['id']}\nНик: {row['nickname']}\n"
            f"Telegram ID: {row['user_id']}\nДата: {row['created_at']}"
        )


def answer_callback(callback):
    callback_id = callback["id"]
    data = callback.get("data", "")
    api("answerCallbackQuery", {"callback_query_id": callback_id})
    if callback.get("from", {}).get("id") != ADMIN_ID:
        return
    if ":" not in data:
        return
    action, raw_id = data.split(":", 1)
    if action not in ("approve", "reject") or not raw_id.isdigit():
        return
    app_id = int(raw_id)

    with db_connect() as conn:
        row = conn.execute(
            "SELECT * FROM applications WHERE id=?", (app_id,)
        ).fetchone()
        if not row or row["status"] != "pending":
            send_message(ADMIN_ID, f"Заявка #{app_id} уже обработана или не найдена.")
            return
        status = "approved" if action == "approve" else "rejected"
        conn.execute(
            "UPDATE applications SET status=? WHERE id=?", (status, app_id)
        )

    if action == "approve":
        send_message(
            row["user_id"],
            f"🎉 Твоя заявка #{app_id} одобрена!\n"
            f"Награда: {REWARD_AMOUNT} {REWARD_NAME}.\n"
            "Если награда выдаётся вручную в игре, дождись её начисления администратором."
        )
        send_message(ADMIN_ID, f"✅ Заявка #{app_id} одобрена.")
    else:
        send_message(
            row["user_id"],
            f"Заявка #{app_id} отклонена. Проверь скриншот и игровой ник, "
            "затем отправь новую заявку через кнопку «Получить»."
        )
        send_message(ADMIN_ID, f"❌ Заявка #{app_id} отклонена.")


def handle_message(message):
    chat_id = message["chat"]["id"]
    user = message.get("from", {})
    user_id = user.get("id")
    text = (message.get("text") or "").strip()

    if not user_id:
        return

    if text.startswith("/start"):
        user_steps.pop(user_id, None)
        drafts.pop(user_id, None)
        start_user(chat_id, user.get("first_name", ""))
        return

    if text.startswith("/admin"):
        if user_id == ADMIN_ID:
            show_admin(chat_id)
        else:
            send_message(chat_id, "Эта команда доступна только администратору.")
        return

    if text == "Получить":
        user_steps[user_id] = "photo"
        drafts[user_id] = {"user": user}
        send_message(
            chat_id,
            "⚙️ Отправь скриншот/фото, где видно, что введён промокод "
            "(/settings → Система промокодов → Активация), а также свой игровой ник.\n\n"
            "Сначала отправь скриншот."
        )
        return

    step = user_steps.get(user_id)
    if step == "photo":
        if "photo" in message:
            handle_photo(message)
        else:
            send_message(chat_id, "Пожалуйста, отправь скриншот именно как фото.")
        return

    if step == "nickname":
        if "photo" in message:
            send_message(chat_id, "Скриншот уже получен. Теперь отправь игровой ник текстом.")
            return
        if not text or text.startswith("/"):
            send_message(chat_id, "Отправь игровой ник обычным текстовым сообщением.")
            return
        if len(text) > 64:
            send_message(chat_id, "Ник слишком длинный. Отправь игровой ник ещё раз.")
            return
        submit_application(user_id, text)
        return

    send_message(chat_id, "Нажми «Получить», чтобы подать заявку.", main_keyboard())


def main():
    global offset
    if "ВСТАВЬТЕ_СЮДА" in BOT_TOKEN or not BOT_TOKEN:
        raise SystemExit("Сначала вставь токен BotFather в переменную BOT_TOKEN вверху файла.")
    if not isinstance(ADMIN_ID, int) or ADMIN_ID == 123456789:
        raise SystemExit("Сначала укажи свой числовой Telegram ID в ADMIN_ID.")
    init_db()
    me = api("getMe")
    print(f"Бот @{me['username']} запущен. Не закрывай Python-приложение.")
    while True:
        try:
            updates = api("getUpdates", {"offset": offset, "timeout": 25}, timeout=35)
            for update in updates:
                offset = update["update_id"] + 1
                if "message" in update:
                    handle_message(update["message"])
                elif "callback_query" in update:
                    answer_callback(update["callback_query"])
        except KeyboardInterrupt:
            print("Бот остановлен.")
            break
        except Exception as exc:
            print("Ошибка:", exc)
            time.sleep(3)


if __name__ == "__main__":
    main()
