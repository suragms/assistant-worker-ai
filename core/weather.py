"""Today's forecast from Open-Meteo (open-meteo.com, no key). Only the city name is sent."""
from __future__ import annotations

_CODES = (((0,), "clear"), ((1, 2), "partly cloudy"), ((3,), "overcast"), ((45, 48), "foggy"),
          (range(51, 68), "rain"), (range(71, 78), "snow"), (range(80, 83), "showers"),
          ((85, 86), "snow showers"), (range(95, 100), "thunderstorms"))


def today(city: str, timeout: float = 5) -> str:
    """One sentence, or "" when there is no forecast to give."""
    import requests
    try:
        found = requests.get("https://geocoding-api.open-meteo.com/v1/search",
                             params={"name": city, "count": 1}, timeout=timeout).json()["results"][0]
        daily = requests.get("https://api.open-meteo.com/v1/forecast", timeout=timeout, params={
            "latitude": found["latitude"], "longitude": found["longitude"], "forecast_days": 1, "timezone": "auto",
            "daily": "weather_code,temperature_2m_max,temperature_2m_min,precipitation_probability_max"}).json()["daily"]
        code = daily["weather_code"][0]
        sky = next((name for codes, name in _CODES if code in codes), "mixed weather")
        low, high = round(daily["temperature_2m_min"][0]), round(daily["temperature_2m_max"][0])
        rain = daily["precipitation_probability_max"][0]
    except (requests.RequestException, KeyError, IndexError, TypeError, ValueError):
        return ""
    chance = f", {rain}% chance of rain" if rain is not None else ""
    # Naming the matched place lets the user notice a same-named city elsewhere.
    place = ", ".join(p for p in (found.get("name", city), found.get("country")) if p)
    return f"Weather in {place}: {sky}, {low} to {high}°C{chance}."
