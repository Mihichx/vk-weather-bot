import os
import random
import time

import vk_api
from dotenv import load_dotenv
from loguru import logger
from vk_api.bot_longpoll import VkBotEventType, VkBotLongPoll
from vk_api.keyboard import VkKeyboard, VkKeyboardColor

from src.api.api_yandex import get_weather

load_dotenv()

logger.add(
    "logs/bot.log",
    rotation="10 MB",
    retention="7 days",
    compression="zip",
    level="INFO",
)

token = os.getenv("VK_TOKEN")
group_id_str = os.getenv("GROUP_ID")
if not token or not group_id_str:
    raise ValueError("Не заданы VK_TOKEN или GROUP_ID в файле .env")

group_id = int(group_id_str)

bot = vk_api.VkApi(token=token)
longpoll = VkBotLongPoll(bot, group_id, wait=5)


def get_main_keyboard() -> str:
    keyboard = VkKeyboard(one_time=False)
    keyboard.add_button("Погода", color=VkKeyboardColor.PRIMARY)
    return keyboard.get_keyboard()


def send_message(user_id: int, text: str) -> None:
    message = {
        "user_id": user_id,
        "message": text,
        "random_id": random.randint(1, 10**9),
        "keyboard": get_main_keyboard(),
    }
    bot.method("messages.send", message)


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
