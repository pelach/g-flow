import json
import urllib.parse
import urllib.request

MODE = "action"
CATEGORY = "web"
CATEGORY_TITLE = "Web & HTTP"
CATEGORY_ICON = "weather-clear-symbolic"
TYPE = "get_weather"
LABEL = "Get Weather Forecast"
DESCRIPTION = "Fetch current weather or today's forecast via Open-Meteo and pass it to {context}."

SCHEMA = [
    {
        "key": "city",
        "type": "entry",
        "title": "City Name (e.g. Nyíregyháza, Budapest)",
        "default": "Nyíregyháza",
    },
    {
        "key": "format",
        "type": "choice",
        "title": "Output Format",
        "options": [
            ("daily_summary", "Today's Summary (Emoji + Min/Max + Rain)"),
            ("current", "Current Weather (Emoji + Temp + Wind)"),
            ("markdown_block", "Markdown Daily Note Block"),
            ("temp_only", "Current Temperature Only (e.g. 14.5)"),
        ],
        "default": "daily_summary",
    },
]

WMO_MAP = {
    0: ("☀️", "Tiszta égbolt"),
    1: ("🌤️", "Túlnyomóan derült"),
    2: ("⛅", "Részben felhős"),
    3: ("☁️", "Borult"),
    45: ("🌫️", "Köd"),
    48: ("🌫️", "Zúzmarás köd"),
    51: ("🌦️", "Gyenge szitálás"),
    53: ("🌦️", "Mérsékelt szitálás"),
    55: ("🌧️", "Erős szitálás"),
    61: ("🌧️", "Gyenge eső"),
    63: ("🌧️", "Mérsékelt eső"),
    65: ("🌧️", "Heves eső"),
    71: ("🌨️", "Gyenge havazás"),
    73: ("🌨️", "Mérsékelt havazás"),
    75: ("❄️", "Erős havazás"),
    80: ("🌦️", "Záporok"),
    81: ("🌧️", "Erős záporok"),
    82: ("⛈️", "Felhőszakadás"),
    95: ("⛈️", "Zivatar"),
    96: ("⛈️", "Zivatar jégesővel"),
    99: ("⛈️", "Heves zivatar jégesővel"),
}


def format_subtitle(params: dict) -> str:
    city = (params.get("city") or "Nyíregyháza").strip()
    fmt = params.get("format", "daily_summary")
    labels = {
        "daily_summary": "Today's summary",
        "current": "Current weather",
        "markdown_block": "Markdown block",
        "temp_only": "Temp only",
    }
    return f"{city} ({labels.get(fmt, fmt)})"


def _http_get_json(url: str, timeout: int = 8) -> dict:
    req = urllib.request.Request(url, headers={"User-Agent": "G-Flow/1.2"})
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return json.loads(resp.read().decode("utf-8"))


def _geocode_city(city: str) -> tuple[float, float, str]:
    q = urllib.parse.quote(city)
    url = f"https://geocoding-api.open-meteo.com/v1/search?name={q}&count=1&language=hu&format=json"
    data = _http_get_json(url)
    results = data.get("results") or []
    if not results:
        raise ValueError(f"City not found: {city}")
    first = results[0]
    return float(first["latitude"]), float(first["longitude"]), first.get("name", city)


def run(params: dict, context: str = "") -> dict | bool:
    city = (params.get("city") or context or "Nyíregyháza").strip()
    fmt = params.get("format", "daily_summary")

    if not city:
        print("[G-Flow] Weather lookup skipped: empty city name.")
        return False

    try:
        lat, lon, resolved_name = _geocode_city(city)

        url = (
            f"https://api.open-meteo.com/v1/forecast"
            f"?latitude={lat}&longitude={lon}"
            f"&current=temperature_2m,weather_code,wind_speed_10m"
            f"&daily=weather_code,temperature_2m_max,temperature_2m_min,precipitation_probability_max,sunrise,sunset"
            f"&timezone=auto&forecast_days=1"
        )
        data = _http_get_json(url)

        curr = data.get("current", {})
        daily = data.get("daily", {})

        curr_temp = curr.get("temperature_2m", "?")
        curr_wind = curr.get("wind_speed_10m", "?")
        curr_code = int(curr.get("weather_code", 0))
        c_icon, c_desc = WMO_MAP.get(curr_code, ("🌡️", "Ismeretlen"))

        d_code = int((daily.get("weather_code") or [curr_code])[0])
        d_icon, d_desc = WMO_MAP.get(d_code, ("🌡️", "Ismeretlen"))
        t_max = (daily.get("temperature_2m_max") or ["?"])[0]
        t_min = (daily.get("temperature_2m_min") or ["?"])[0]
        rain_prob = (daily.get("precipitation_probability_max") or [0])[0]
        sunrise = ((daily.get("sunrise") or [""])[0]).split("T")[-1]
        sunset = ((daily.get("sunset") or [""])[0]).split("T")[-1]

        if fmt == "temp_only":
            result = str(curr_temp)
        elif fmt == "current":
            result = f"{c_icon} {resolved_name}: {curr_temp}°C ({c_desc}, szél: {curr_wind} km/h)"
        elif fmt == "markdown_block":
            result = (
                f"### {d_icon} Időjárás – {resolved_name}\n"
                f"- **Előrejelzés:** {d_desc} ({t_min}°C … {t_max}°C)\n"
                f"- **Csapadék esélye:** {rain_prob}%\n"
                f"- **Napkelte / Napnyugta:** {sunrise} / {sunset}"
            )
        else:
            result = f"{d_icon} {resolved_name}: {t_min}°C .. {t_max}°C, {d_desc} (csapadék: {rain_prob}%)"

        return {"context": result}

    except Exception as e:
        print(f"[G-Flow] Weather lookup error ({city}): {e}")
        return False