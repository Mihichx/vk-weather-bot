import json
import os
from datetime import datetime
from pathlib import Path

import requests
from dotenv import load_dotenv
from loguru import logger

load_dotenv()

CACHE_FILE = Path("data/weather_cache.json")


def _load_cache() -> dict[str, str]:
    """Читает кэш погоды из data/weather_cache.json.

    Если файла нет или он повреждён — возвращаем пустой словарь,
    тогда бот просто запросит погоду заново у API.
    """
    if CACHE_FILE.exists():
        try:
            data = json.loads(CACHE_FILE.read_text(encoding="utf-8"))
            if isinstance(data, dict):
                return data
        except (json.JSONDecodeError, OSError):
            logger.warning("Файл кэша повреждён, будет создан заново")
    return {}


def _save_cache(cache_data: dict[str, str]) -> None:
    """Сохраняет кэш погоды в data/weather_cache.json.

    mkdir(parents=True, exist_ok=True) — создаёт папку data,
    если её ещё нет (и не ругается, если уже есть).
    """
    CACHE_FILE.parent.mkdir(parents=True, exist_ok=True)
    CACHE_FILE.write_text(
        json.dumps(cache_data, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )


def get_weather(lat: float = 56.85024, lon: float = 53.25191) -> str:
    """Получает текущую погоду в Ижевске (координаты по умолчанию).

    Кэширование построено по часам: ключ кэша содержит год-месяц-день и час.
    Пока не наступил новый час, повторные запросы к API не делаются —
    ответ просто берётся из файла. Это экономит лимиты Яндекс Погоды.
    """
    current_hour_key = datetime.now().strftime("%Y-%m-%d %H")
    cache_key = f"{lat}_{lon}_{current_hour_key}"

    cache = _load_cache()
    if cache_key in cache:
        logger.info(f"Погода взята из файлового кэша за {current_hour_key}")
        return cache[cache_key]

    api_key = os.getenv("YANDEX_WEATHER_KEY")
    if not api_key:
        logger.error("Не задан YANDEX_WEATHER_KEY в файле .env")
        return "Ошибка настройки сервиса погоды."

    # Запрос к GraphQL API Яндекс Погоды: спрашиваем текущую температуру
    # и ощущаемую температуру для точки с координатами lat/lon.
    # Ключ передаётся в заголовке X-Yandex-Weather-Key
    url = "https://api.weather.yandex.ru/graphql/query"
    headers = {
        "X-Yandex-Weather-Key": api_key,
        "Content-Type": "application/json",
    }
    query = """
    query($lat: Float!, $lon: Float!) {
      weatherByPoint(request: { lat: $lat, lon: $lon }) {
        now {
          temperature
          feelsLike
        }
      }
    }
    """
    payload = {
        "query": query,
        "variables": {"lat": lat, "lon": lon},
    }

    try:
        response = requests.post(url, json=payload, headers=headers, timeout=10)
        response.raise_for_status()
        data = response.json()

        now = data["data"]["weatherByPoint"]["now"]
        temp = now["temperature"]
        feels_like = now["feelsLike"]

        result = f"Температура сейчас: {temp}°C (ощущается как {feels_like}°C)"

        # Сохраняем только текущий час: передаём словарь из одной записи,
        # и старая запись перезаписывается — файл кэша не растёт бесконечно
        _save_cache({cache_key: result})
        return result

    # Ловим все возможные ошибки сети и разбора ответа, чтобы бот
    # не падал: вместо этого возвращаем вежливое сообщение пользователю,
    # а подробности пишем в лог
    except (requests.RequestException, KeyError, TypeError, ValueError):
        logger.exception("Ошибка при запросе погоды к Яндекс Погоде")
        return "Не удалось получить погоду, попробуйте позже."


# Проверка модуля вручную: python src/api/api_yandex.py
# выведет текущую погоду без запуска бота
if __name__ == "__main__":
    print(get_weather())
