import json
import os
import random
import threading
import time
from datetime import datetime
from pathlib import Path

import vk_api
from dotenv import load_dotenv
from loguru import logger
from vk_api.bot_longpoll import VkBotEventType, VkBotLongPoll
from vk_api.keyboard import VkKeyboard, VkKeyboardColor

from src.api.api_yandex import get_weather
from src.schedule import TZ, get_upcoming_offline_lesson

logger.add(
    "logs/bot.log",
    rotation="10 MB",
    retention="7 days",
    compression="zip",
    level="INFO",
)

load_dotenv()
token = os.getenv("VK_TOKEN")
group_id_str = os.getenv("GROUP_ID")
if not token or not group_id_str:
    raise ValueError("Не заданы VK_TOKEN или GROUP_ID в файле .env")

group_id = int(group_id_str)
bot = vk_api.VkApi(token=token)
longpoll = VkBotLongPoll(bot, group_id, wait=5)
SUBSCRIBERS_FILE = Path("data/subscribers.json")
NOTIFIED_FILE = Path("data/notified_lessons.json")


def get_main_keyboard() -> str:
    """Кнопка погоды"""
    keyboard = VkKeyboard(one_time=False)
    keyboard.add_button("Погода", color=VkKeyboardColor.PRIMARY)
    return keyboard.get_keyboard()


def send_message(user_id: int, text: str) -> None:
    """Отправка сообщения"""
    message = {
        "user_id": user_id,
        "message": text,
        "random_id": random.randint(1, 10**9),
        "keyboard": get_main_keyboard(),
    }
    bot.method("messages.send", message)


def save_subscriber(user_id: int) -> None:
    """Сохранения id пользователя"""
    SUBSCRIBERS_FILE.parent.mkdir(parents=True, exist_ok=True)
    users = set()
    if SUBSCRIBERS_FILE.exists():
        try:
            users = set(json.loads(SUBSCRIBERS_FILE.read_text(encoding="utf-8")))
        except (json.JSONDecodeError, OSError):
            pass
    if user_id not in users:
        users.add(user_id)
        SUBSCRIBERS_FILE.write_text(json.dumps(list(users)), encoding="utf-8")


def schedule_weather_worker() -> None:
    """Фоновый поток: проверяет расписание каждые 30 секунд."""
    while True:
        try:
            lesson = get_upcoming_offline_lesson()
            if lesson and SUBSCRIBERS_FILE.exists():
                today_str = datetime.now(TZ).strftime("%Y-%m-%d")
                lesson_uid = f"{today_str}_{lesson['start']}"

                # Проверяем, не отправляли ли мы уже уведомление для этой пары
                notified = []
                if NOTIFIED_FILE.exists():
                    try:
                        notified = json.loads(NOTIFIED_FILE.read_text(encoding="utf-8"))
                    except (json.JSONDecodeError, OSError):
                        pass

                if lesson_uid not in notified:
                    weather_text = get_weather()
                    msg = (
                        f"Через 1 час пара ({lesson['start']}):\n"
                        f"{lesson['subject']} (Ауд. {lesson['room']})\n\n"
                        f"🌤 {weather_text}"
                    )

                    users = json.loads(SUBSCRIBERS_FILE.read_text(encoding="utf-8"))
                    for uid in users:
                        send_message(uid, msg)
                        logger.info(
                            f"Авто-погода перед парой отправлена пользователю {uid}"
                        )

                    # Запоминаем, что по этой паре уже отчитались (храним последние 20 записей)
                    notified.append(lesson_uid)
                    NOTIFIED_FILE.write_text(
                        json.dumps(notified[-20:]), encoding="utf-8"
                    )

        except Exception:  # noqa: BLE001
            logger.exception("Ошибка в фоновом планировщике расписания")

        time.sleep(30)


# Запускаем фоновый поток перед основным циклом longpoll
threading.Thread(target=schedule_weather_worker, daemon=True).start()


logger.info("Бот успешно запущен")

try:
    while True:
        try:
            for event in longpoll.listen():
                if (
                    event.type == VkBotEventType.MESSAGE_NEW
                    and event.object is not None
                ):
                    message = event.object.message
                    if not message:
                        continue

                    message_text = message["text"].strip().lower()
                    user_id = message["from_id"]
                    save_subscriber(user_id)

                    if message_text == "погода":
                        weather = get_weather()
                        send_message(user_id, weather)
                        logger.info(
                            f"Отправлена погода пользователю {user_id}: {weather}"
                        )
                    else:
                        send_message(user_id, "Введите 'Погода'")
                        logger.info(f"Неизвестная команда от {user_id}: {message_text}")

        except Exception:  # noqa: BLE001
            logger.exception(
                "Сбой соединения с VK LongPoll, перезапуск через 5 секунд..."
            )
            time.sleep(5)

except KeyboardInterrupt:
    logger.info("Бот остановлен")
