import json
import re
from datetime import datetime, timedelta
from pathlib import Path

import pytz
import requests
from bs4 import BeautifulSoup
from loguru import logger

TZ = pytz.timezone("Europe/Samara")
SCHEDULE_URL = (
    "https://timeo.mveu.ru/schedule/table?group=%D0%94%D0%98%D0%A1-243/21%D0%91"
)
CACHE_FILE = Path("data/schedule_cache.json")


def _fetch_today_lessons() -> list[dict[str, str]]:
    """Возвращает список очных пар на сегодня (с кэшированием на 6 часов)."""
    now = datetime.now(TZ)
    today_str = now.strftime("%d.%m.%Y")

    # Проверяем кэш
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

    # Парсим текущую неделю с сайта МВЕК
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

            # Проверяем, что пара очная (как в вашем mveu-calendar)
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
    """Возвращает очную пару, до которой остался ровно 1 час (с учетом перерывов > 40 мин)."""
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

        # Проверяем, был ли перерыв больше 40 минут (чтобы не слать уведомление перед второй парой подряд)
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
