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
    if CACHE_FILE.exists():
        try:
            data = json.loads(CACHE_FILE.read_text(encoding="utf-8"))
            if isinstance(data, dict):
                return data
        except (json.JSONDecodeError, OSError):
            logger.warning("Файл кэша повреждён, будет создан заново")
    return {}


def _save_cache(cache_data: dict[str, str]) -> None:
    CACHE_FILE.parent.mkdir(parents=True, exist_ok=True)
    CACHE_FILE.write_text(
        json.dumps(cache_data, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )


def get_weather(lat: float = 56.85024, lon: float = 53.25191) -> str:
    """Получение погоды"""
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

        # Сохраняем только актуальный час (старые записи перезаписываются, чтобы файл не рос)
        _save_cache({cache_key: result})
        return result

    except (requests.RequestException, KeyError, TypeError, ValueError):
        logger.exception("Ошибка при запросе погоды к Яндекс Погоде")
        return "Не удалось получить погоду, попробуйте позже."


if __name__ == "__main__":
    print(get_weather())
