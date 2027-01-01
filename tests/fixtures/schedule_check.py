#!/usr/bin/python3
"""hihi-app's Schedule tab picks, without a window: print what each pick and typed address becomes."""
import json
import os
import sys
from importlib.machinery import SourceFileLoader

sys.dont_write_bytecode = True
HERE = os.path.dirname(os.path.abspath(__file__))
app = SourceFileLoader("hihiapp", os.path.join(HERE, "..", "..", "deploy", "desktop", "hihi-app")).load_module()
HIHI = "https://hihilabs.xyz"
picks = {k: app.schedule_address({"src": k}, HIHI) for k in ("hihi", "hihi-week", "google", "outlook", "proton", "nope")}
picks["other"] = app.schedule_address({"src": "other", "url": "https://cal.fastmail.com/me"}, HIHI)
picks["other_http"] = app.schedule_address({"src": "other", "url": "http://cal.example.org/"}, HIHI)
picks["junk"] = app.schedule_address(["not", "a", "pick"], HIHI)
typed = {t: app.typed_address(t) for t in ("cal.example.org/me", "https://nextcloud.home.arpa/apps/calendar",
                                            "http://cal.example.org", "localhost", "not an address", "")}
sites = {u: app.on_site(u, ("google.com",)) for u in ("https://accounts.google.com/x", "https://google.com/",
                                                     "https://notgoogle.com/", "http://calendar.google.com/",
                                                     "https://google.com.evil.example/")}
print(json.dumps({"picks": picks, "typed": typed, "sites": sites}))
