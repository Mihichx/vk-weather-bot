import openmeteo_requests
import requests_cache
from loguru import logger
from retry_requests import retry

# Настройка кэша (на 1 час) и автоповторов при сбоях сети (2 попытки)
cache_session = requests_cache.CachedSession(".cache", expire_after=3600)
retry_session = retry(cache_session, retries=2, backoff_factor=0.2)
openmeteo = openmeteo_requests.Client(session=retry_session)  # type: ignore[reportArgumentType]

URL = "https://api.open-meteo.com/v1/forecast"


def get_weather(lat: float = 56.85024, lon: float = 53.25191) -> str:
    """Получение погоды"""
    params = {
        "latitude": lat,
        "longitude": lon,
        "current": "temperature_2m",
        "timezone": "auto",
    }

    try:
        responses = openmeteo.weather_api(URL, params=params)
        current = responses[0].Current()
        if current is None:
            return "Ну удалось получить текущую погоду"

        temp_var = current.Variables(0)
        if temp_var is None:
            return "Не удалось получить температуру"

        temp = round(temp_var.Value())
        return f"Температура сейчас: {temp}°C"

    except Exception:  # noqa: BLE001
        logger.exception("Ошибка при запросе погоды к Open-Meteo")
        return "Не удалось получить погоду, попробуйте позже."


if __name__ == "__main__":
    print(get_weather())
