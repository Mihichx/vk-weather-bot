import json
import re
from datetime import datetime, timedelta
from pathlib import Path

import pytz
import requests
from bs4 import BeautifulSoup
from loguru import logger

# Часовой пояс Ижевска — расписание и время пар считаются по нему,
# а не по времени компьютера (на случай, если оно сбито)
TZ = pytz.timezone("Europe/Samara")
SCHEDULE_URL = (
    "https://timeo.mveu.ru/schedule/table?group=%D0%94%D0%98%D0%A1-243/21%D0%91"
)
CACHE_FILE = Path("data/schedule_cache.json")


def _fetch_today_lessons() -> list[dict[str, str]]:
    """Возвращает список очных пар на сегодня (с кэшированием на 6 часов).

    Работает в два шага:
    1. Сначала смотрим в кэш-файл data/schedule_cache.json —
       если он за сегодня и свежий (меньше 6 часов), берём оттуда.
    2. Иначе скачиваем страницу расписания с сайта МВЕК,
       разбираем HTML-таблицу через BeautifulSoup и сохраняем результат в кэш.

    Кэш нужен, чтобы не скачивать страницу при каждой проверке (раза 30 секунд).
    """
    now = datetime.now(TZ)
    today_str = now.strftime("%d.%m.%Y")

    # Шаг 1: проверяем, нет ли свежего кэша за сегодня
    if CACHE_FILE.exists():
        try:
            cached = json.loads(CACHE_FILE.read_text(encoding="utf-8"))
            updated_at = datetime.fromisoformat(cached.get("updated_at", ""))
            if cached.get("date") == today_str and (now - updated_at) < timedelta(
                hours=6
            ):
                return cached.get("lessons", [])
        except (ValueError, json.JSONDecodeError, OSError):
            logger.warning("Кэш расписания поврежден, обновляем...")

    # Шаг 2: скачиваем расписание и парсим таблицу.
    # User-Agent притворяется браузером — некоторые сайты блокируют запросы без него
    headers = {"User-Agent": "Mozilla/5.0"}
    lessons: list[dict[str, str]] = []
    year = now.year

    try:
        response = requests.get(SCHEDULE_URL, headers=headers, timeout=15)
        response.encoding = "utf-8"
        soup = BeautifulSoup(response.text, "html.parser")
        table = soup.find("table", class_="crud")
        if not table:
            return []

        current_date_str = None
        for row in table.find_all("tr"):
            cells = row.find_all("td")
            if not cells or len(cells) < 4:
                continue

            # В таблице МВЕК дата дня записана в первой ячейке, объединённой
            # через rowspan на все строки этого дня. Когда натыкаемся на такую
            # ячейку — запоминаем дату, чтобы потом отфильтровать только сегодняшние пары
            if cells[0].has_attr("rowspan"):
                match = re.search(r"(\d{2}\.\d{2})", cells[0].get_text(strip=True))
                if match:
                    current_date_str = f"{match.group(1)}.{year}"
                data = cells[1:]
            else:
                data = cells

            if current_date_str != today_str or len(data) < 6:
                continue

            time_text = data[1].get_text(strip=True).replace("—", "-").replace("–", "-")
            subject = data[2].get_text(strip=True)
            room = data[5].get_text(strip=True)

            if not time_text or not subject or len(subject) < 3 or "-" not in time_text:
                continue

            # Определяем, очная ли пара:
            # в аудитории обычно есть номер (цифры), либо это спортзал.
            # Пары с «начальным» в названии и онлайн-формата не учитываем
            room_l = room.lower()
            subj_l = subject.lower()
            is_offline = any(char.isdigit() for char in room) or "спортзал" in room_l
            is_trash = "начальный" in subj_l

            if is_offline and not is_trash:
                start_t, end_t = [t.strip() for t in time_text.split("-")]
                lessons.append(
                    {
                        "subject": subject,
                        "room": room,
                        "start": start_t,
                        "end": end_t,
                    }
                )

        # Сохраняем результат в кэш
        CACHE_FILE.parent.mkdir(parents=True, exist_ok=True)
        CACHE_FILE.write_text(
            json.dumps(
                {
                    "date": today_str,
                    "updated_at": now.isoformat(),
                    "lessons": lessons,
                },
                ensure_ascii=False,
                indent=2,
            ),
            encoding="utf-8",
        )
        return lessons

    except requests.RequestException:
        logger.exception("Ошибка при получении расписания МВЕК")
        return []


def get_upcoming_offline_lesson() -> dict[str, str] | None:
    """Возвращает очную пару, до которой остался ровно 1 час.

    Вызывается фоновым потоком из main.py каждые 30 секунд.
    Окно в одну минуту (59–60 минут) гарантирует, что уведомление
    отправится только один раз, даже при таком частом опросе.
    """
    now = datetime.now(TZ)
    today_str = now.strftime("%d.%m.%Y")
    lessons = _fetch_today_lessons()

    if not lessons:
        return None

    # Сортируем пары по времени начала
    sorted_lessons = sorted(lessons, key=lambda x: x["start"])
    last_end_dt = None

    for lesson in sorted_lessons:
        start_dt = TZ.localize(
            datetime.strptime(f"{today_str} {lesson['start']}", "%d.%m.%Y %H:%M")
        )
        end_dt = TZ.localize(
            datetime.strptime(f"{today_str} {lesson['end']}", "%d.%m.%Y %H:%M")
        )

        # Если пары идут подряд (перерыв меньше 40 минут), уведомление нужно
        # слать только перед первой из них — иначе пользователь получил бы
        # два сообщения почти одновременно
        has_break = last_end_dt is None or (start_dt - last_end_dt) > timedelta(
            minutes=40
        )
        last_end_dt = end_dt

        if not has_break:
            continue

        # Проверяем, что до начала пары осталось от 59 до 60 минут
        diff_minutes = (start_dt - now).total_seconds() / 60
        if 59.0 <= diff_minutes <= 60.0:
            return lesson

    return None


# Этот блок выполняется только при запуске файла напрямую
# (python src/schedule.py), а не при импорте в main.py.
# Нужен для быстрой проверки парсинга расписания без запуска бота
if __name__ == "__main__":
    print("--- Тест парсинга расписания на сегодня ---")
    today_lessons = _fetch_today_lessons()

    if not today_lessons:
        print("На сегодня очных пар не найдено (или выходной).")
    else:
        for item in today_lessons:
            print(
                f"{item['start']} - {item['end']} | {item['subject']} (Ауд. {item['room']})"
            )

    print("\n--- Проверка ближайшей пары (через 1 час) ---")
    upcoming = get_upcoming_offline_lesson()
    if upcoming:
        print(
            f"Пора отправлять погоду! Пара: {upcoming['subject']} в {upcoming['start']}"
        )
    else:
        print("Сейчас нет пары, до которой остался ровно 1 час.")
