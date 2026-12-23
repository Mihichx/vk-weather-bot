import json
import os
import random
import threading
import time
from datetime import datetime
from pathlib import Path

import requests
import vk_api
from dotenv import load_dotenv
from loguru import logger
from vk_api.bot_longpoll import VkBotEventType, VkBotLongPoll
from vk_api.keyboard import VkKeyboard, VkKeyboardColor

from src.api.api_yandex import get_weather
from src.crud import add_stat, delete_stat, get_all_stats, get_stat_by_day, update_stat
from src.schedule import TZ, get_upcoming_offline_lesson

# Настройка логирования: все сообщения пишутся в logs/bot.log.
# rotation — файл разбивается на части по 10 МБ,
# retention — старые логи хранятся 7 дней, потом удаляются,
# compression — старые части сжимаются в zip, чтобы не занимать много места
logger.add(
    "logs/bot.log",
    rotation="10 MB",
    retention="7 days",
    compression="zip",
    level="INFO",
    diagnose=False,  # не подставлять значения переменных в traceback
    backtrace=False,
)

# Читаем переменные окружения из файла .env (токен и ID сообщества).
load_dotenv()
token = os.getenv("VK_TOKEN")
group_id_str = os.getenv("GROUP_ID")
if not token or not group_id_str:
    raise ValueError("Не заданы VK_TOKEN или GROUP_ID в файле .env")

# Создаём подключение к VK API от имени сообщества
# Long Poll — механизм, при котором бот сам запрашивает новые сообщения
# у сервера ВК (wait=5 — ждать по 5 секунд между запросами)
group_id = int(group_id_str)
bot = vk_api.VkApi(token=token)
longpoll = VkBotLongPoll(bot, group_id, wait=5)
SUBSCRIBERS_FILE = Path("data/subscribers.json")
NOTIFIED_FILE = Path("data/notified_lessons.json")


def get_main_keyboard() -> str:
    """Создаёт основную клавиатуру, которая закреплена внизу экрана.

    one_time=False — клавиатура остаётся видимой после нажатия,
    чтобы пользователь мог нажать «Погода» или любую другую кнопку ещё раз.
    Возвращает JSON-строку с описанием кнопок для VK API.
    """
    keyboard = VkKeyboard(one_time=False)

    keyboard.add_button("Погода", color=VkKeyboardColor.PRIMARY)  # Отобразить погоду
    keyboard.add_line()  # Перенос на новую строку

    keyboard.add_button(
        "Добавить", color=VkKeyboardColor.POSITIVE
    )  # Добавить статистику
    keyboard.add_line()  # Перенос на новую строку

    keyboard.add_button(
        "За день", color=VkKeyboardColor.SECONDARY
    )  # Прочитать статистику за сегодня
    keyboard.add_button(
        "За всё время", color=VkKeyboardColor.SECONDARY
    )  # Прочитать всю статистику
    keyboard.add_line()  # Перенос на новую строку

    keyboard.add_button(
        "Изменить", color=VkKeyboardColor.PRIMARY
    )  # Изменить статистику
    keyboard.add_button("Удалить", color=VkKeyboardColor.NEGATIVE)  # Удалить статистику

    return keyboard.get_keyboard()


def get_weather_inline() -> str:
    """Создаёт inline-клавиатуру под сообщением с текущей погодой.

    Позволяет сразу сохранить полученный прогноз в статистику за сегодня.
    Возвращает JSON-строку с описанием кнопок для VK API.
    """
    keyboard = VkKeyboard(inline=True)

    keyboard.add_button(
        "Добавить", color=VkKeyboardColor.POSITIVE
    )  # Быстро сохранить погоду

    return keyboard.get_keyboard()


def get_stat_inline() -> str:
    """Создаёт inline-клавиатуру под сообщением со статистикой за день.

    Позволяет сразу обновить или удалить запись за текущий день.
    Возвращает JSON-строку с описанием кнопок для VK API.
    """
    keyboard = VkKeyboard(inline=True)

    keyboard.add_button(
        "Изменить", color=VkKeyboardColor.PRIMARY
    )  # Обновить запись за день
    keyboard.add_button(
        "Удалить", color=VkKeyboardColor.NEGATIVE
    )  # Удалить запись за день

    return keyboard.get_keyboard()


def send_message(user_id: int, text: str, keyboard: str | None = None) -> None:
    """Отправляет сообщение пользователю через VK API.

    random_id — случайное число, которое ВК использует,
    чтобы не отправить одно и то же сообщение дважды при сбоях.
    keyboard — JSON-строка клавиатуры. Если не передана, отправляется основная клавиатура.
    """
    message = {
        "user_id": user_id,
        "message": text,
        "random_id": random.randint(1, 10**9),
        "keyboard": keyboard or get_main_keyboard(),
    }
    bot.method("messages.send", message)


def save_subscriber(user_id: int) -> None:
    """Запоминает пользователя как подписчика на рассылку.

    Вызывается при каждом сообщении от пользователя. Если его id ещё нет
    в файле data/subscribers.json — добавляем туда и сохраняем файл.
    Так бот знает, кому слать уведомления перед парами.
    """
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
    """Фоновый поток: проверяет расписание каждые 30 секунд.

    Работает параллельно с основным циклом бота (в отдельном потоке),
    поэтому уведомления уходят даже тогда, когда никто не пишет боту.
    Логика:
    1. Спрашиваем у schedule.py: есть ли пара, до которой остался ровно час
    2. Если да — проверяем, не отправляли ли мы уже уведомление по этой паре
       (иначе при каждом цикле в 30 секунд users получали бы одно и то же).
    3. Получаем погоду и рассылаем её всем подписчикам.
    """
    while True:
        try:
            lesson = get_upcoming_offline_lesson()
            if lesson and SUBSCRIBERS_FILE.exists():
                # Уникальный ключ пары: дата + время начала.
                # По нему понимаем, отправляли ли уже уведомление по этой паре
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

                    # Читаем список подписчиков и рассылаем каждому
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


# Запускаем планировщик в отдельном потоке до основного цикла.
# daemon=True — поток завершится автоматически, когда остановится программа
treading = threading.Thread(target=schedule_weather_worker, daemon=True)
treading.start()


logger.info("Бот успешно запущен")

# Основной цикл: бесконечно слушаем новые сообщения от пользователей.
# try/except вокруг всего — если соединение с ВК оборвалось,
# логируем ошибку и через 5 секунд пробуем подключиться снова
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

                    # Приводим текст к нижнему регистру и убираем пробелы,
                    # чтобы «Погода», «погода» и « ПОГОДА » работали одинаково
                    message_text = message["text"].strip().lower()
                    user_id = message["from_id"]
                    save_subscriber(user_id)

                    if message_text == "погода":
                        weather = get_weather()
                        send_message(user_id, weather, keyboard=get_weather_inline())
                        logger.info(
                            f"Отправлена погода пользователю {user_id}: {weather}"
                        )
                    elif message_text == "добавить":
                        weather = get_weather()
                        add_stat(user_id, weather)
                        send_message(user_id, "Погода за сегодня добавлена")
                        logger.info(f"Погода добавлена {user_id}: {weather}")
                    elif message_text == "за день":
                        stat = get_stat_by_day(user_id)
                        if stat:
                            send_message(
                                user_id,
                                f"Сохранённая погода за сегодня: {stat}",
                                keyboard=get_stat_inline(),
                            )
                        else:
                            send_message(
                                user_id,
                                "За сегодня записей ещё нет.",
                                keyboard=get_weather_inline(),
                            )
                        logger.info(f"Погода за день {user_id}: {stat}")
                    elif message_text == "за всё время":
                        rows = get_all_stats(user_id)
                        if rows:
                            history = "\n".join(
                                [f"📅 {day}: {score}" for day, score in rows]
                            )
                            send_message(
                                user_id, f"Сохранённая погода по дням:\n{history}"
                            )
                        else:
                            send_message(user_id, "Записей о погоде пока нет.")
                        logger.info(f"Вся погода {user_id}: {rows}")
                    elif message_text == "изменить":
                        weather = get_weather()
                        update_stat(user_id, weather)
                        send_message(user_id, "Погода за сегодня обновлена")
                        logger.info(f"Погода обновлена {user_id}: {weather}")
                    elif message_text == "удалить":
                        delete_stat(user_id)
                        send_message(user_id, "Погода за сегодня удалена")
                        logger.info(f"Погода удалена {user_id}")
                    else:
                        send_message(
                            user_id,
                            "Используйте кнопки меню или введите 'Погода'",
                            keyboard=get_main_keyboard(),
                        )
                        logger.info(f"Неизвестная команда от {user_id}: {message_text}")

        except requests.exceptions.RequestException as e:
            # Обрывы связи с ВК (в т.ч. ReadTimeout от lp.vk.ru) — рутинная
            # ситуация, пишем коротко без полного traceback
            logger.warning(
                f"Обрыв соединения с VK LongPoll ({e.__class__.__name__}), "
                "перезапуск через 5 секунд..."
            )
            time.sleep(5)
        except Exception:  # noqa: BLE001
            logger.exception(
                "Неизвестная ошибка в цикле бота, перезапуск через 5 секунд..."
            )
            time.sleep(5)

# Ctrl+C в терминале — корректно завершаем работу и пишем это в лог
except KeyboardInterrupt:
    logger.info("Бот остановлен")
