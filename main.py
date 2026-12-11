import os
import random
import time
import vk_api
from dotenv import load_dotenv
from loguru import logger
from vk_api.bot_longpoll import VkBotEventType, VkBotLongPoll

from src.api import get_weather

load_dotenv()

logger.add(
    "logs/bot.log",
    rotation="10 MB",
    retention="7 days",
    compression="zip",
    level="INFO"
)

token = os.getenv("VK_TOKEN")
group_id = int(os.getenv("GROUP_ID"))

bot = vk_api.VkApi(token=token)
longpoll = VkBotLongPoll(bot, group_id)


def send_message(user_id: int, text: str) -> None:
    message = {
        "user_id": user_id,
        "message": text,
        "random_id": random.randint(1, 10**9),
    }
    bot.method("messages.send", message)


logger.info("Бот успешно запущен")

while True:
    try:
        for event in longpoll.listen():
            if event.type == VkBotEventType.MESSAGE_NEW:
                message_text = event.object.message["text"].strip().lower()
                user_id = event.object.message["from_id"]

                if message_text == "погода":
                    try:
                        weather = get_weather()
                        send_message(user_id, weather)
                        logger.info(f"Отправлена погода пользователю {user_id}: {weather}")
                    except Exception:
                        logger.exception("Ошибка при получении погоды от Open-Meteo")
                        send_message(user_id, "Не удалось получить погоду, попробуйте позже.")
                else:
                    send_message(user_id, "Введите 'Погода'")
                    logger.info(f"Неизвестная команда от {user_id}: {message_text}")

    except Exception:
        logger.exception("Сбой соединения с VK LongPoll, перезапуск через 5 секунд...")
        time.sleep(5)
