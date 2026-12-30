"""Weather and snow briefs. No network: weather._get is swapped for canned Open-Meteo answers."""
import importlib
import json
from datetime import datetime, timedelta

import pytest

CLOCK = {"now": datetime(2027, 1, 4, 12, 0)}          # a Monday


def geo(name, lat, lon, elevation, admin1, cc):
    return {"name": name, "latitude": lat, "longitude": lon, "elevation": elevation, "admin1": admin1,
            "country_code": cc}


PLACES = {"Denver": [geo("Denver", 39.73915, -104.9847, 1609, "Colorado", "US"),
                     geo("Denver", 40.23, -76.13, 120, "Pennsylvania", "US")],
          "Copper Mountain": [geo("Copper Mountain", 45.1, -75.2, 100, "Ontario", "CA"),
                              geo("Copper Mountain", 39.50, -106.15, 2960, "Colorado", "US")],
          "Chamonix": [geo("Chamonix-Mont-Blanc", 45.92, 6.87, 1035, "Auvergne-Rhone-Alpes", "FR")]}


def forecast(snow_per_hour=0.0, low=-4.0, high=3.0, rain=0.0, gust=30.0, code=3, days=8):
    """An Open-Meteo answer: yesterday + 7 days, now = 2027-01-05 06:15 local."""
    start = datetime(2027, 1, 4)
    daily_days = [(start + timedelta(days=i)).date().isoformat() for i in range(days)]
    hours = [(start + timedelta(hours=i)).isoformat(timespec="minutes") for i in range(days * 24)]
    return {
        "current": {"time": "2027-01-05T06:15", "temperature_2m": -8.0, "weather_code": code,
                    "wind_speed_10m": 20.0, "wind_gusts_10m": 45.0},
        "daily": {"time": daily_days, "weather_code": [code] * days, "temperature_2m_max": [high] * days,
                  "temperature_2m_min": [low] * days, "precipitation_sum": [rain + snow_per_hour * 24 * 0.7] * days,
                  "precipitation_probability_max": [60] * days, "snowfall_sum": [snow_per_hour * 24] * days,
                  "wind_gusts_10m_max": [gust] * days,
                  "sunrise": [f"{d}T07:21" for d in daily_days], "sunset": [f"{d}T16:47" for d in daily_days],
                  "daylight_duration": [34000 + 62 * i for i in range(days)]},
        "hourly": {"time": hours, "snowfall": [snow_per_hour] * len(hours), "snow_depth": [0.95] * len(hours),
                   "freezing_level_height": [1900.0] * len(hours), "temperature_2m": [-8.0] * len(hours),
                   "wind_speed_10m": [20.0] * len(hours), "wind_gusts_10m": [45.0] * len(hours)},
    }


AREAS = [   # what Overpass answers for around Denver: ways and relations with centres, one twice
    {"type": "way", "center": {"lat": 39.4786, "lon": -106.1600}, "tags": {"name": "Copper Mountain", "ele": "3753"}},
    {"type": "relation", "center": {"lat": 39.6042, "lon": -105.9538}, "tags": {"name": "Arapahoe Basin"}},
    {"type": "way", "center": {"lat": 39.6403, "lon": -105.8719}, "tags": {"name": "Loveland Ski Area"}},
    {"type": "relation", "center": {"lat": 39.6403, "lon": -105.8719}, "tags": {"name": "loveland ski area"}},
    {"type": "way", "center": {"lat": 39.48, "lon": -106.07}, "tags": {"name": "Breckenridge", "ele": "11,000 m"}},
    {"type": "way", "center": {"lat": 39.5, "lon": -105.0}, "tags": {}},
]


@pytest.fixture
def wx(tmp_path, monkeypatch):
    monkeypatch.setenv("LOYD_BRAIN_DB", str(tmp_path / "brain.db"))
    monkeypatch.delenv("LOYD_BRAIN_SEED", raising=False)
    monkeypatch.delenv("LOYD_HOSTED", raising=False)
    monkeypatch.delenv("LOYD_WEATHER", raising=False)
    import localbrain
    importlib.reload(localbrain)
    import weather
    importlib.reload(weather)
    import assistant
    CLOCK["now"] = datetime(2027, 1, 4, 12, 0)
    monkeypatch.setattr(assistant, "now", lambda: CLOCK["now"])
    localbrain.list_projects()
    calls = []
    answers = {"snow": forecast(snow_per_hour=1.0), "home": forecast()}

    def fake(url, timeout=8):
        calls.append(url)
        if "overpass" in url:
            return {"elements": AREAS}
        if "/elevation?" in url:
            return {"elevation": [3000.0] * url.split("latitude=")[1].split("&")[0].count("%2C") + [3000.0]}
        if "geocoding" in url:
            name = url.split("name=")[1].split("&")[0].replace("+", " ")
            return {"results": PLACES.get(name, [])}
        if "hourly=" in url:
            return answers["snow"]
        return answers["home"]
    monkeypatch.setattr(weather, "_get", fake)
    weather.calls, weather.answers = calls, answers
    return weather


def test_nothing_leaves_until_a_place_is_saved(wx):
    out = wx.weather()
    assert "No places saved yet" in out["brief"]
    assert wx.week_ahead() == ""
    assert wx.calls == []


def test_home_is_found_rounded_and_uses_us_units(wx):
    got = wx.save_place("Denver")
    assert got["found"] == "Denver, Colorado, US" and got["units"] == "us"
    assert got["also_found"] == ["Denver, Pennsylvania, US"]
    place = wx.places()[0]
    assert (place["lat"], place["lon"]) == (39.74, -104.98)        # about a kilometre, no finer
    brief = wx.weather()["brief"]
    assert brief.startswith("Denver today: Cloudy, 37° / 25°F, 60% chance of rain or snow. Now 18°F.")
    assert "Tomorrow:" in brief
    assert "Daylight 9 h 27, 1 min 2 s more than yesterday. Sunrise 7:21 AM, sunset 4:47 PM." in brief
    assert "latitude=39.74" in wx.calls[-1] and "hourly" not in wx.calls[-1]


def test_a_second_home_replaces_the_first(wx):
    wx.save_place("Denver")
    wx.save_place("Chamonix")
    assert [p["name"] for p in wx.places()] == ["Chamonix-Mont-Blanc"]
    assert wx.units() == "metric"
    assert "°C" in wx.weather()["brief"]


def test_the_words_after_a_comma_pick_the_right_one(wx):
    got = wx.save_place("Copper Mountain, Colorado", kind="snow", top=12313)
    assert got["found"] == "Copper Mountain, Colorado, US"
    place = wx.places()[0]
    assert place["elevation"] == 3753                               # 12,313 ft, as metres
    assert place["kind"] == "snow" and place["name"] == "Copper Mountain"


def test_snow_brief_flags_a_powder_day(wx):
    wx.save_place("Denver")
    wx.save_place("Copper Mountain, Colorado", kind="snow", top=12313)
    brief = wx.weather("copper")["brief"]
    assert brief.startswith("Powder day! Copper Mountain (at 12,313 ft): 9 in in the last 24 hours, "
                            "28 in more in the next 3 days.")
    assert "Coming: Wed 9 in, Thu 9 in, Fri 9 in." in brief
    assert "Base about 37 in (modelled, not measured); now 18°F, wind 12 mph gusting 28 mph; " \
           "freezing level 6,234 ft." in brief
    assert "elevation=3753" in wx.calls[-1]


def test_a_quiet_snow_spot_is_not_a_powder_day(wx):
    wx.answers["snow"] = forecast(snow_per_hour=0.0)
    wx.save_place("Chamonix", kind="snow")
    brief = wx.weather()["brief"]
    assert "Powder" not in brief and "0 cm in the last 24 hours" in brief and "Coming" not in brief


def test_heads_up_for_icy_roads_and_wind(wx):
    wx.answers["home"] = forecast(low=-3.0, high=4.0, rain=6.0, gust=80.0, code=63)
    wx.save_place("Denver")
    brief = wx.weather()["brief"]
    assert "Heads-up: Icy roads likely by morning: wet today, down to 27°F tonight." in brief
    assert "Heads-up: Strong wind: gusts to 50 mph." in brief


def test_hard_freeze(wx):
    wx.answers["home"] = forecast(low=-18.0, high=-6.0)
    wx.save_place("Denver")
    assert "Hard freeze tonight, down to 0°F." in wx.weather()["brief"]


def test_forecasts_are_kept_an_hour_and_used_when_offline(wx, monkeypatch):
    wx.save_place("Denver")
    wx.weather()
    n = len(wx.calls)
    wx.weather()
    assert len(wx.calls) == n                                       # from the cache

    def down(url, timeout=8):
        raise OSError("no network")
    monkeypatch.setattr(wx, "_get", down)
    real = wx.time.time
    monkeypatch.setattr(wx.time, "time", lambda: real() + 3 * 3600)
    out = wx.weather()["brief"]
    assert out.startswith("Denver today") and "(Offline: this forecast is 3 h old.)" in out
    monkeypatch.setattr(wx.time, "time", lambda: real() + 13 * 3600)
    assert "no forecast for Denver right now (OSError)" in wx.weather()["brief"]


def test_switched_off_means_no_calls(wx, monkeypatch):
    monkeypatch.setenv("LOYD_WEATHER", "off")
    assert wx.weather()["off"] is True
    with pytest.raises(RuntimeError):
        wx.save_place("Denver")
    assert wx.calls == []


def test_forget_a_place(wx):
    wx.save_place("Denver")
    wx.save_place("Copper Mountain, Colorado", kind="snow")
    assert wx.forget_place("denver")["left"] == ["Copper Mountain"]
    with pytest.raises(ValueError):
        wx.forget_place("Aspen")


def test_where_they_live_is_not_for_a_read_only_caller(wx):
    import localbrain
    wx.save_place("Denver")
    for name in ("weather", "save_place", "forget_place"):
        assert localbrain.call(name, {"name": "x"}, readonly=True).startswith("DENIED")
    assert "Denver today" in json.loads(localbrain.call("weather", {}))["brief"]


def test_monday_report_gets_the_week_ahead(wx):
    import myweek
    import localbrain
    wx.save_place("Denver")
    wx.save_place("Copper Mountain, Colorado", kind="snow")
    localbrain._q("INSERT INTO day_numbers (day, what, value) VALUES ('2026-12-29','steps',4000)", write=True)
    localbrain._q("UPDATE settings SET value='2026-12-01' WHERE key='myweek_since'", write=True)
    rep = myweek.tick()
    text = rep["text"]
    assert "The week ahead\n- Tue: Cloudy, 37° / 25°F" in text
    assert "- Copper Mountain: 168 cm of snow this week" not in text          # US units: inches
    assert "- Copper Mountain: 66 in of snow this week, most on Tuesday." in text
    assert text.rstrip().endswith("not medical advice.")
    assert "Open-Meteo" in text


def test_a_weather_failure_never_stops_the_report(wx, monkeypatch):
    import myweek
    import localbrain
    wx.save_place("Denver")
    monkeypatch.setattr(wx, "week_ahead", lambda: 1 / 0)
    localbrain._q("INSERT INTO day_numbers (day, what, value) VALUES ('2026-12-29','steps',4000)", write=True)
    localbrain._q("UPDATE settings SET value='2026-12-01' WHERE key='myweek_since'", write=True)
    assert "week ahead" not in myweek.tick()["text"]


def test_ski_areas_near_home_nearest_first(wx):
    with pytest.raises(ValueError):
        wx.ski_areas(60)                                            # home first
    wx.save_place("Denver")
    got = wx.ski_areas(60)
    assert [a["name"] for a in got["areas"]] == ["Loveland Ski Area", "Arapahoe Basin", "Breckenridge", "Copper Mountain"]
    assert got["areas"][0]["distance"] == "48 mi" and got["areas"][3]["height"] == "12,313 ft"
    assert got["areas"][1]["elevation"] == 3000                     # no ele tag: Open-Meteo's height
    assert got["areas"][2]["elevation"] == 3000                     # a bad ele tag: the same
    assert "around%3A96540%2C39.74%2C-104.98" in wx.calls[-2]        # 60 miles, from the rounded home
    assert "OpenStreetMap" in got["credit"]
    with pytest.raises(ValueError):
        wx.ski_areas(900)


def test_watch_all_within_or_some_by_name(wx):
    wx.save_place("Denver")
    assert wx.watch(within=60)["watching"] == ["Loveland Ski Area", "Arapahoe Basin", "Breckenridge", "Copper Mountain"]
    assert "Snow\n- " in wx.weather()["brief"]                        # four: one line each
    assert wx.watch(names=["copper", "basin"], within=60)["watching"] == ["Arapahoe Basin", "Copper Mountain"]
    kinds = [(p["name"], p["kind"]) for p in wx.places()]
    assert kinds == [("Denver", "home"), ("Arapahoe Basin", "snow"), ("Copper Mountain", "snow")]
    assert [a["name"] for a in wx.ski_areas(60)["areas"] if a["watched"]] == ["Arapahoe Basin", "Copper Mountain"]
    with pytest.raises(ValueError):
        wx.watch(names=["Aspen"], within=60)


def test_many_mountains_get_one_line_each_most_snow_first(wx):
    wx.save_place("Denver")
    wx.watch(areas=[{"name": n, "lat": 39.5 + i / 10, "lon": -106, "elevation": 3000}
                    for i, n in enumerate(["A", "B", "C", "D"])])
    brief = wx.weather()["brief"]
    assert brief.startswith("Denver today")
    assert "Snow\n- A: 9 in last 24 h, 28 in next 3 days, base about 37 in. Powder day!\n- B:" in brief



def test_a_dead_network_is_waited_on_once(wx, monkeypatch):
    wx.save_place("Denver")
    wx.watch(areas=[{"name": n, "lat": 39.5, "lon": -106 + i, "elevation": 3000} for i, n in enumerate("ABC")])
    tries = []

    def down(url, timeout=8):
        tries.append(url)
        raise OSError("no network")
    monkeypatch.setattr(wx, "_get", down)
    assert "no forecast for Denver" in wx.weather()["brief"] and len(tries) == 1
    assert wx.week_ahead() == "" and len(tries) == 2
