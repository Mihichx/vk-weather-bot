import openmeteo_requests
import requests_cache
from retry_requests import retry

# Настройка кэша (на 1 час) и автоповторов при сбоях сети (2 попытки)
cache_session = requests_cache.CachedSession('.cache', expire_after=3600)
retry_session = retry(cache_session, retries=2, backoff_factor=0.2)
openmeteo = openmeteo_requests.Client(session=retry_session)

URL = "https://api.open-meteo.com/v1/forecast"

def get_weather(lat: float = 56.85024, lon: float = 53.25191) -> str:
    params = {
        "latitude": lat,
        "longitude": lon,
        "current": "temperature_2m",
        "timezone": "auto",
    }
    
    responses = openmeteo.weather_api(URL, params=params)
    response = responses[0]

    current = response.Current()
    temp = round(current.Variables(0).Value())

    return f"Температура сейчас: {temp}°C"
