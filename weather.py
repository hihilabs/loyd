"""Weather and snow briefs (2026-12-30): the places a person cares about, and what the sky is doing there.

A person tells Loyd their places: home (one) and any snow spots (ski hills, a cabin, a pass).
Loyd finds each one by name and keeps only its name, its spot rounded to about a kilometre and
its height. Or, after home is set, Loyd lists the ski areas within a distance of it (from
OpenStreetMap) and the person watches all of them or ticks the ones they want: the window's
small setup wizard does both. Asking for the weather then gives a short brief in plain words: today and tomorrow
at home with a heads-up when it matters (hard freeze, icy roads, strong wind, a big storm) and
daylight gained; and for each snow spot the snow in the last 24 hours, the next few days, the
base, the temperature and wind up top and the freezing level, with a powder-day flag. The
Monday My week report gets the week ahead.

Data: Open-Meteo (https://open-meteo.com), free for personal non-commercial use with no key and
no sign-up, worldwide, so it works for any peer's Loyd. Ski areas: OpenStreetMap through the public
Overpass API (free, keyless, ODbL), asked once when the person looks for mountains near home. Its terms ask for a credit line, and
every brief carries one. Nothing leaves this Loyd until a place is saved, and then only that
place's rounded spot goes out. LOYD_WEATHER=off stops every call. Forecasts are kept for an hour
in this Loyd's own memory file, and an old one is used (and says how old) when the network is down.

Stdlib only. Places and the cache live in the settings table, so no new brain.db step.
"""
import json
import math
import os
import time
import urllib.parse
import urllib.request
from datetime import date, datetime, timedelta

import localbrain

FORECAST = "https://api.open-meteo.com/v1/forecast"
GEOCODE = "https://geocoding-api.open-meteo.com/v1/search"
ELEVATION = "https://api.open-meteo.com/v1/elevation"
OVERPASS = "https://overpass-api.de/api/interpreter"
CREDIT = "Weather data by Open-Meteo.com (CC BY 4.0)"
MAP_CREDIT = "Ski areas from OpenStreetMap (ODbL)"
FRESH = 60 * 60                 # a forecast is reused for an hour
STALE = 12 * 60 * 60            # and an older one is shown, marked, for up to 12 hours when offline
MOST_PLACES = 16               # home and 15 snow spots
MOST_FOUND = 30                # ski areas listed near home
SHORT_FROM = 4                 # this many snow spots or more: one line each
POWDER_CM = 15                  # 6 inches: a powder day
US_UNITS = {"US", "LR", "MM"}

WORDS = {0: "clear", 1: "mostly clear", 2: "partly cloudy", 3: "cloudy", 45: "fog", 48: "freezing fog",
         51: "light drizzle", 53: "drizzle", 55: "heavy drizzle", 56: "freezing drizzle", 57: "freezing drizzle",
         61: "light rain", 63: "rain", 65: "heavy rain", 66: "freezing rain", 67: "freezing rain",
         71: "light snow", 73: "snow", 75: "heavy snow", 77: "snow grains", 80: "showers", 81: "showers",
         82: "heavy showers", 85: "snow showers", 86: "heavy snow showers", 95: "thunderstorms",
         96: "thunderstorms with hail", 99: "thunderstorms with hail"}


def enabled():
    return os.getenv("LOYD_WEATHER", "on").strip().lower() not in ("off", "0", "no", "false")


# ── the network, in one place (tests swap it) ────────────────────────────────

def _get(url, timeout=8):
    req = urllib.request.Request(url, headers={"User-Agent": "loyd-weather"})
    with urllib.request.urlopen(req, timeout=timeout) as r:            # noqa: S310 - fixed https hosts
        return json.loads(r.read(2_000_000).decode("utf-8"))


# ── places ───────────────────────────────────────────────────────────────────

def _setting(key, value=None):
    if value is None:
        rows = localbrain._q("SELECT value FROM settings WHERE key=?", (key,))
        return rows[0]["value"] if rows else ""
    localbrain._q("INSERT INTO settings (key, value) VALUES (?,?) ON CONFLICT(key) DO UPDATE SET value=excluded.value",
                  (key, str(value)), write=True)


def _json(key, empty):
    try:
        return json.loads(_setting(key) or "null") or empty
    except ValueError:
        return empty


def places():
    return _json("weather_places", [])


def units():
    """us (°F, mph, inches, feet) or metric. Set by the person, else by home's country (or the first place's)."""
    u = _setting("weather_units")
    if u in ("us", "metric"):
        return u
    saved = sorted(places(), key=lambda p: p.get("kind") != "home")      # home's country, else the first place's
    return "us" if saved and saved[0].get("country") in US_UNITS else "metric"


def _find(name):
    """Open-Meteo's place search. 'Copper Mountain, Colorado' narrows by the words after the comma."""
    first, _, rest = str(name).partition(",")
    q = urllib.parse.urlencode({"name": first.strip(), "count": 10, "language": "en", "format": "json"})
    found = _get(f"{GEOCODE}?{q}").get("results") or []
    rest = rest.strip().lower()
    if rest:
        narrowed = [r for r in found if any(rest in str(r.get(k) or "").lower()
                                            for k in ("admin1", "admin2", "country", "country_code"))]
        found = narrowed or found
    return found


def _where(r):
    return ", ".join(x for x in (r.get("name"), r.get("admin1"), r.get("country_code")) if x)


def save_place(name, kind="home", top=None, latitude=None, longitude=None, units="", country="", elevation=None):
    """Save home (replaces the old one) or a snow spot. top: the height to forecast at, in the
    person's units (a ski hill's summit); default the height of the place found."""
    if not enabled():
        raise RuntimeError("weather is switched off on this Loyd (LOYD_WEATHER=off)")
    kind = "snow" if str(kind).strip().lower() in ("snow", "ski", "mountain", "spot") else "home"
    name = str(name or "").strip()[:80]
    if not name:
        raise ValueError("name the place, like 'Denver' or 'Copper Mountain, Colorado'")
    if units in ("us", "metric"):
        _setting("weather_units", units)
    others = []
    if latitude is not None and longitude is not None:
        lat, lon = float(latitude), float(longitude)
        if not (-90 <= lat <= 90 and -180 <= lon <= 180):
            raise ValueError("latitude is -90 to 90, longitude -180 to 180")
        hit = {"name": name, "latitude": lat, "longitude": lon, "country_code": str(country or "")[:2].upper()}
        if elevation not in (None, ""):
            hit["elevation"] = float(elevation)
    else:
        found = _find(name)
        if not found:
            raise ValueError(f"could not find '{name}'. Try the nearest town, or give latitude and longitude")
        hit, others = found[0], [_where(r) for r in found[1:4]]
    place = {"name": name.split(",")[0].strip() if kind == "snow" else hit.get("name") or name,
             "where": _where(hit), "kind": kind, "lat": round(float(hit["latitude"]), 2),
             "lon": round(float(hit["longitude"]), 2), "country": str(hit.get("country_code") or "")[:2]}
    if top not in (None, ""):
        m = float(top) / 3.28084 if units_now(place) == "us" else float(top)
        if not -500 <= m <= 9000:
            raise ValueError("top is the height up there, in feet (US units) or metres")
        place["elevation"] = round(m)
    elif hit.get("elevation") is not None:
        place["elevation"] = round(float(hit["elevation"]))
    keep = [p for p in places() if p["name"].lower() != place["name"].lower()
            and not (kind == "home" and p.get("kind") == "home")]
    if len(keep) >= MOST_PLACES:
        raise ValueError(f"{MOST_PLACES} places at most; forget one first")
    _setting("weather_places", json.dumps(keep + [place]))
    out = {"saved": place["name"], "kind": kind, "found": place["where"], "units": units_now(place)}
    if place.get("elevation") is not None:
        out["height"] = _height(place["elevation"], units_now(place))
    if others:
        out["also_found"] = others          # so the person can say if Loyd picked the wrong one
    return out


def units_now(new=None):
    """units(), counting a home that is being saved right now."""
    u = _setting("weather_units")
    if u in ("us", "metric"):
        return u
    if new and (new.get("kind") == "home" or not places()):
        return "us" if new.get("country") in US_UNITS else "metric"
    return units()


def forget_place(name):
    name = str(name or "").strip().lower()
    keep = [p for p in places() if p["name"].lower() != name]
    if len(keep) == len(places()):
        raise ValueError(f"no saved place called '{name}'. Saved: " + ", ".join(p["name"] for p in places()))
    _setting("weather_places", json.dumps(keep))
    cache = _json("weather_cache", {})
    _setting("weather_cache", json.dumps({k: v for k, v in cache.items() if k in {_key(p) for p in keep}}))
    return {"forgot": name, "left": [p["name"] for p in keep]}


def search(name):
    """Places matching a name, for the wizard to choose from."""
    if not enabled():
        raise RuntimeError("weather is switched off on this Loyd (LOYD_WEATHER=off)")
    if len(str(name or "").strip()) < 2:
        raise ValueError("type at least two letters of a town")
    return {"found": [{"label": _where(r), "name": r.get("name"), "latitude": r.get("latitude"),
                       "longitude": r.get("longitude"), "elevation": r.get("elevation"),
                       "country": r.get("country_code") or ""}
                      for r in _find(name)[:8] if r.get("latitude") is not None]}


def _km(a_lat, a_lon, b_lat, b_lon):
    p1, p2 = math.radians(a_lat), math.radians(b_lat)
    h = math.sin((p2 - p1) / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(math.radians(b_lon - a_lon) / 2) ** 2
    return 2 * 6371 * math.asin(math.sqrt(h))


def _ele(text):
    try:
        m = float(str(text).lower().replace("m", "").replace(",", "").strip())
    except ValueError:
        return None
    return m if -500 <= m <= 9000 else None              # a typo on the map, not a mountain


def ski_areas(within=50):
    """Ski areas within a distance of home (miles for US units, else km), nearest first, from
    OpenStreetMap. Each says whether it is watched already."""
    if not enabled():
        raise RuntimeError("weather is switched off on this Loyd (LOYD_WEATHER=off)")
    home = next((p for p in places() if p.get("kind") == "home"), None)
    if not home:
        raise ValueError("save home first, then Loyd can look for mountains near it")
    u = units()
    km = float(within) * (1.609 if u == "us" else 1)
    if not 1 <= km <= 400:
        raise ValueError("within is 1 to 250 miles (400 km)")
    around = f"(around:{round(km * 1000)},{home['lat']},{home['lon']})"
    query = (f'[out:json][timeout:25];(way["landuse"="winter_sports"]["name"]{around};'
             f'relation["landuse"="winter_sports"]["name"]{around};relation["site"="piste"]["name"]{around};'
             f'node["landuse"="winter_sports"]["name"]{around};);out center tags;')
    try:
        got = _get(f"{OVERPASS}?{urllib.parse.urlencode({'data': query})}", timeout=30).get("elements") or []
    except (OSError, ValueError) as e:
        raise RuntimeError(f"could not reach OpenStreetMap to look for ski areas ({type(e).__name__})") from None
    seen, out = set(), []
    for e in got:
        c = e.get("center") or e
        name = str((e.get("tags") or {}).get("name") or "").strip()[:80]
        if not name or c.get("lat") is None or name.lower() in seen:
            continue
        seen.add(name.lower())
        out.append({"name": name, "lat": round(float(c["lat"]), 2), "lon": round(float(c["lon"]), 2),
                    "km": _km(home["lat"], home["lon"], float(c["lat"]), float(c["lon"])),
                    "elevation": _ele((e.get("tags") or {}).get("ele"))})
    out = sorted((x for x in out if x["km"] <= km * 1.15), key=lambda x: x["km"])[:MOST_FOUND]   # an edge in range, its centre a bit out
    need = [x for x in out if x["elevation"] is None]
    if need:
        try:
            q = urllib.parse.urlencode({"latitude": ",".join(str(x["lat"]) for x in need),
                                        "longitude": ",".join(str(x["lon"]) for x in need)})
            for x, m in zip(need, _get(f"{ELEVATION}?{q}").get("elevation") or []):
                x["elevation"] = m
        except (OSError, ValueError):
            pass                                        # Open-Meteo picks a height itself
    watched = {p["name"].lower() for p in places() if p.get("kind") == "snow"}
    return {"home": home["name"], "within": within, "units": u, "credit": MAP_CREDIT, "areas": [
        {"name": x["name"], "lat": x["lat"], "lon": x["lon"],
         "distance": f"{round(x['km'] / 1.609)} mi" if u == "us" else f"{round(x['km'])} km",
         "elevation": None if x["elevation"] is None else round(x["elevation"]),
         "height": None if x["elevation"] is None else _height(x["elevation"], u),
         "watched": x["name"].lower() in watched} for x in out]}


def watch(names=None, within=0, areas=None):
    """Set the snow spots: every ski area within a distance of home, the named ones from that
    list, or the areas the wizard sends. Replaces the snow spots watched before; home stays."""
    if areas is None:
        found = ski_areas(within or 50)["areas"]
        if names:
            want = [str(n).strip().lower() for n in names if str(n).strip()]
            areas = [a for a in found if any(w in a["name"].lower() for w in want)]
            if not areas:
                raise ValueError("none of those are near home. Near home: " + ", ".join(a["name"] for a in found[:12]))
        else:
            areas = found
    keep = [p for p in places() if p.get("kind") != "snow"]
    spots = []
    for a in areas[:MOST_PLACES - len(keep)]:
        lat, lon = float(a["lat"]), float(a["lon"])
        if not (-90 <= lat <= 90 and -180 <= lon <= 180):
            raise ValueError("a ski area's latitude or longitude is out of range")
        spot = {"name": str(a["name"]).strip()[:80], "where": str(a["name"]).strip()[:80], "kind": "snow",
                "lat": round(lat, 2), "lon": round(lon, 2), "country": ""}
        if a.get("elevation") not in (None, ""):
            spot["elevation"] = round(float(a["elevation"]))
        spots.append(spot)
    _setting("weather_places", json.dumps(keep + spots))
    left = len(areas) - len(spots)
    return {"watching": [x["name"] for x in spots],
            **({"left_out": f"{left} more: {MOST_PLACES - 1} snow spots at most"} if left > 0 else {})}


def setup():
    """What the wizard starts from."""
    saved = places()
    return {"on": enabled(), "units": units(), "home": next((p for p in saved if p.get("kind") == "home"), None),
            "snow": [p for p in saved if p.get("kind") == "snow"], "credit": CREDIT}


# ── forecasts ────────────────────────────────────────────────────────────────

DAILY = ("weather_code,temperature_2m_max,temperature_2m_min,precipitation_sum,precipitation_probability_max,"
         "snowfall_sum,wind_gusts_10m_max,sunrise,sunset,daylight_duration")
HOURLY = "temperature_2m,snowfall,snow_depth,freezing_level_height,wind_speed_10m,wind_gusts_10m"


def _key(p):
    return f"{p['lat']},{p['lon']},{p.get('elevation', '')},{p.get('kind')}"


def _url(p):
    q = {"latitude": p["lat"], "longitude": p["lon"], "timezone": "auto", "past_days": 1, "forecast_days": 7,
         "daily": DAILY, "current": "temperature_2m,weather_code,wind_speed_10m,wind_gusts_10m"}
    if p.get("elevation") is not None:
        q["elevation"] = p["elevation"]
    if p.get("kind") == "snow":
        q["hourly"] = HOURLY
    return f"{FORECAST}?{urllib.parse.urlencode(q)}"


def forecast(p, now=None, offline=False):
    """(data, age in seconds). From the cache while fresh; an old copy if the network fails
    (or offline: a call before this one already found the network down)."""
    now = now or time.time()
    cache = _json("weather_cache", {})
    got = cache.get(_key(p))
    if got and now - got["at"] < FRESH:
        return got["data"], now - got["at"]
    try:
        if offline:
            raise OSError("network down")
        data = _get(_url(p))
        if not isinstance(data, dict) or "daily" not in data:
            raise ValueError(str(data.get("reason") if isinstance(data, dict) else "no forecast")[:200])
    except (OSError, ValueError) as e:
        if got and now - got["at"] < STALE:
            return got["data"], now - got["at"]
        raise RuntimeError(f"no forecast for {p['name']} right now ({type(e).__name__})") from None
    cache = {k: v for k, v in _json("weather_cache", {}).items() if k in {_key(x) for x in places()}}
    cache[_key(p)] = {"at": now, "data": data}
    _setting("weather_cache", json.dumps(cache))
    return data, 0


# ── words ────────────────────────────────────────────────────────────────────

def _temp(c, u):
    return f"{round(c * 9 / 5 + 32)}°F" if u == "us" else f"{round(c)}°C"


def _deg(c, u):
    return f"{round(c * 9 / 5 + 32)}°" if u == "us" else f"{round(c)}°"


def _wind(kmh, u):
    return f"{round(kmh / 1.609)} mph" if u == "us" else f"{round(kmh)} km/h"


def _snow(cm, u):
    if u == "us":
        inch = cm / 2.54
        return f"{inch:.1f} in" if 0 < inch < 1 else f"{round(inch)} in"
    return f"{cm:.1f} cm" if 0 < cm < 1 else f"{round(cm)} cm"


def _rain(mm, u):
    return f"{mm / 25.4:.1f} in" if u == "us" else f"{round(mm)} mm"


def _height(m, u):
    return f"{round(m * 3.28084):,} ft" if u == "us" else f"{round(m):,} m"


def _hm(seconds):
    h, m = divmod(int(seconds) // 60, 60)
    return f"{h} h {m:02d}"


def _clock(iso):
    t = datetime.fromisoformat(iso)
    return f"{t.hour % 12 or 12}:{t.minute:02d} {'AM' if t.hour < 12 else 'PM'}"


def _day(data, d):
    """Daily values for the day d (YYYY-MM-DD) as a dict, or {}."""
    daily = data.get("daily") or {}
    days = daily.get("time") or []
    if d not in days:
        return {}
    i = days.index(d)
    return {k: (v[i] if isinstance(v, list) and i < len(v) else None) for k, v in daily.items()}


def _today(data):
    cur = (data.get("current") or {}).get("time") or ""
    days = (data.get("daily") or {}).get("time") or [""]
    return cur[:10] or days[1 if len(days) > 1 else 0]          # past_days=1: [0] is yesterday


def _shift(d, n):
    return (date.fromisoformat(d) + timedelta(days=n)).isoformat()


def _sky(day, u):
    bits = [WORDS.get(day.get("weather_code"), "mixed").capitalize()]
    if day.get("temperature_2m_max") is not None and day.get("temperature_2m_min") is not None:
        bits.append(f"{_deg(day['temperature_2m_max'], u)} / {_temp(day['temperature_2m_min'], u)}")
    if (day.get("snowfall_sum") or 0) >= 0.5:
        bits.append(f"{_snow(day['snowfall_sum'], u)} of snow")
    elif (day.get("precipitation_probability_max") or 0) >= 20:
        bits.append(f"{day['precipitation_probability_max']}% chance of rain or snow")
    if (day.get("wind_gusts_10m_max") or 0) >= 40:
        bits.append(f"gusts to {_wind(day['wind_gusts_10m_max'], u)}")
    return ", ".join(bits)


def heads_up(data, u):
    """At most two plain warnings worth a line, for today and tonight."""
    today = _today(data)
    t, n = _day(data, today), _day(data, _shift(today, 1))
    out = []
    if (t.get("weather_code") or 0) >= 95 or (n.get("weather_code") or 0) >= 95:
        out.append("Thunderstorms in the forecast.")
    big = max(t.get("snowfall_sum") or 0, n.get("snowfall_sum") or 0)
    if big >= POWDER_CM:
        out.append(f"Big snow: {_snow(big, u)} in a day. Leave extra time on the roads.")
    low = n.get("temperature_2m_min")
    if low is not None and (t.get("precipitation_sum") or 0) >= 1 and (t.get("temperature_2m_max") or 0) > 0 > low:
        out.append(f"Icy roads likely by morning: wet today, down to {_temp(low, u)} tonight.")
    elif low is not None and low <= -10:
        out.append(f"Hard freeze tonight, down to {_temp(low, u)}. Pipes, plants and pets inside.")
    gust = max(t.get("wind_gusts_10m_max") or 0, n.get("wind_gusts_10m_max") or 0)
    if gust >= 70:
        out.append(f"Strong wind: gusts to {_wind(gust, u)}.")
    if (t.get("precipitation_sum") or 0) - (t.get("snowfall_sum") or 0) * 0.7 >= 25:
        out.append(f"Heavy rain: about {_rain(t['precipitation_sum'], u)} today.")
    if (t.get("temperature_2m_max") or 0) >= 35:
        out.append(f"Hot: {_temp(t['temperature_2m_max'], u)}. Water and shade.")
    return out[:2]


def _home_brief(p, data, u):
    today = _today(data)
    t, n, y = _day(data, today), _day(data, _shift(today, 1)), _day(data, _shift(today, -1))
    lines = [f"{p['name']} today: {_sky(t, u)}."]
    cur = data.get("current") or {}
    if cur.get("temperature_2m") is not None:
        lines[0] = lines[0][:-1] + f". Now {_temp(cur['temperature_2m'], u)}."
    if n:
        lines.append(f"Tomorrow: {_sky(n, u)}.")
    for h in heads_up(data, u):
        lines.append("Heads-up: " + h)
    if t.get("daylight_duration") and t.get("sunrise") and t.get("sunset"):
        line = f"Daylight {_hm(t['daylight_duration'])}"
        if y.get("daylight_duration"):
            diff = t["daylight_duration"] - y["daylight_duration"]
            m, s = divmod(int(round(abs(diff))), 60)
            gap = f"{m} min {s} s" if m else f"{s} s"
            line += f", {gap} {'more' if diff > 0 else 'less'} than yesterday" if abs(diff) >= 1 else ""
        lines.append(line + f". Sunrise {_clock(t['sunrise'])}, sunset {_clock(t['sunset'])}.")
    return lines


def _hours(data, key, start, end):
    hourly = data.get("hourly") or {}
    out = []
    for t, v in zip(hourly.get("time") or [], hourly.get(key) or []):
        if v is not None and start < datetime.fromisoformat(t) <= end:
            out.append(v)
    return out


def snow_numbers(data):
    """cm in the last 24 h, next 24 h, next 72 h; base (cm, modelled); freezing level (m), or None."""
    cur = (data.get("current") or {}).get("time")
    if not cur or not data.get("hourly"):
        return {}
    now = datetime.fromisoformat(cur)
    past = sum(_hours(data, "snowfall", now - timedelta(hours=24), now))
    next24 = sum(_hours(data, "snowfall", now, now + timedelta(hours=24)))
    next72 = sum(_hours(data, "snowfall", now, now + timedelta(hours=72)))
    depth = _hours(data, "snow_depth", now - timedelta(hours=1), now)
    level = _hours(data, "freezing_level_height", now - timedelta(hours=1), now)
    return {"last_24h": round(past, 1), "next_24h": round(next24, 1), "next_72h": round(next72, 1),
            "base": round(depth[-1] * 100) if depth else None, "freezing_level": level[-1] if level else None}


def _snow_brief(p, data, u):
    s = snow_numbers(data)
    top = f" (at {_height(p['elevation'], u)})" if p.get("elevation") is not None else ""
    if not s:
        t = _day(data, _today(data))
        return [f"{p['name']}{top} today: {_sky(t, u)}."]
    first = f"{p['name']}{top}: {_snow(s['last_24h'], u)} in the last 24 hours, {_snow(s['next_72h'], u)} more in the next 3 days."
    if s["next_24h"] >= POWDER_CM or s["last_24h"] >= POWDER_CM:
        first = "Powder day! " + first
    lines = [first]
    today = _today(data)
    by_day = [(_shift(today, i), _day(data, _shift(today, i)).get("snowfall_sum") or 0) for i in range(1, 4)]
    snowy = [f"{date.fromisoformat(d):%a} {_snow(cm, u)}" for d, cm in by_day if cm >= 0.5]
    if snowy:
        lines.append("Coming: " + ", ".join(snowy) + ".")
    bits = []
    if s["base"] is not None:
        bits.append(f"Base about {_snow(s['base'], u)} (modelled, not measured)")
    cur = data.get("current") or {}
    if cur.get("temperature_2m") is not None:
        w = f"now {_temp(cur['temperature_2m'], u)}"
        if cur.get("wind_speed_10m") is not None:
            w += f", wind {_wind(cur['wind_speed_10m'], u)}"
            if (cur.get("wind_gusts_10m") or 0) > (cur.get("wind_speed_10m") or 0) + 10:
                w += f" gusting {_wind(cur['wind_gusts_10m'], u)}"
        bits.append(w)
    if s["freezing_level"] is not None:
        bits.append(f"freezing level {_height(s['freezing_level'], u)}")
    if bits:
        line = "; ".join(bits)
        lines.append(line[0].upper() + line[1:] + ".")
    return lines


def _snow_line(p, data, u):
    """(cm coming, one line) for a snow spot, when many are watched."""
    s = snow_numbers(data)
    if not s:
        return 0, f"{p['name']}: {_sky(_day(data, _today(data)), u)}."
    line = f"{p['name']}: {_snow(s['last_24h'], u)} last 24 h, {_snow(s['next_72h'], u)} next 3 days"
    if s["base"] is not None:
        line += f", base about {_snow(s['base'], u)}"
    if s["next_24h"] >= POWDER_CM or s["last_24h"] >= POWDER_CM:
        line += ". Powder day!"
    return s["next_72h"], line + ("" if line.endswith("!") else ".")


def weather(place=""):
    """The brief for one saved place, or all of them."""
    if not enabled():
        return {"off": True, "brief": "Weather is switched off on this Loyd (LOYD_WEATHER=off)."}
    saved = places()
    if not saved:
        return {"brief": "No places saved yet. Tell Loyd your home town, and any mountains you ski, "
                         "like \"my home is Denver\" or \"add Copper Mountain as a snow spot\".", "places": []}
    want = str(place or "").strip().lower()
    chosen = [p for p in saved if not want or want in p["name"].lower()]
    if not chosen:
        raise ValueError("no saved place like that. Saved: " + ", ".join(p["name"] for p in saved))
    chosen.sort(key=lambda p: p.get("kind") != "home")
    u, parts, trouble, oldest, short = units(), [], [], 0, []
    many = sum(p.get("kind") == "snow" for p in chosen) >= SHORT_FROM
    down = False
    for p in chosen:
        try:
            data, age = forecast(p, offline=down)
        except RuntimeError as e:
            trouble.append(str(e))
            down = True                                     # one wait for a dead network, not one a place
            continue
        oldest = max(oldest, age)
        if many and p.get("kind") == "snow":
            short.append(_snow_line(p, data, u))
        else:
            parts.append("\n".join((_snow_brief if p.get("kind") == "snow" else _home_brief)(p, data, u)))
    if short:
        short.sort(key=lambda x: -x[0])                   # the most snow coming first
        parts.append("Snow\n" + "\n".join("- " + line for _, line in short))
    text = "\n\n".join(parts + trouble)
    if oldest >= FRESH:
        text += f"\n\n(Offline: this forecast is {round(oldest / 3600)} h old.)"
    return {"brief": text, "credit": CREDIT, "units": u, "places": [p["name"] for p in chosen]}


def week_ahead():
    """The section the Monday My week report adds: home day by day, each snow spot's week. '' when
    there is nothing to say (no places, weather off, offline with no copy)."""
    if not enabled() or not places():
        return ""
    u, lines, down = units(), [], False
    for p in sorted(places(), key=lambda p: p.get("kind") != "home"):
        try:
            data, _ = forecast(p, offline=down)
        except RuntimeError:
            down = True
            continue
        today = _today(data)
        if p.get("kind") == "home":
            for i in range(7):
                d = _day(data, _shift(today, i))
                if d:
                    lines.append(f"{date.fromisoformat(_shift(today, i)):%a}: {_sky(d, u)}")
        else:
            week = [(_shift(today, i), _day(data, _shift(today, i)).get("snowfall_sum") or 0) for i in range(7)]
            total = sum(cm for _, cm in week)
            if total >= 0.5:
                best = max(week, key=lambda x: x[1])
                lines.append(f"{p['name']}: {_snow(total, u)} of snow this week, most on "
                             f"{date.fromisoformat(best[0]):%A}.")
            else:
                lines.append(f"{p['name']}: no new snow in the forecast this week.")
    if not lines:
        return ""
    return "The week ahead\n" + "\n".join("- " + x for x in lines) + f"\n({CREDIT})"
