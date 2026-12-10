#!/usr/bin/env python3
"""
Collecte des prévisions de trafic Google Routes ou TomTom (sans péage) pour le trajet domicile -> travail.

Pour chacun des prochains jours ouvrés, interroge Google (ou TomTom) pour une série d'heures
de départ (ex. 06:00 a 08:50 toutes les 10 min) et enregistre la durée prévue.
Résultat écrit dans data/predictions.json, historique cumulé dans data/history.json.

Lancé automatiquement par GitHub Actions (voir .github/workflows/collect.yml).
"""
import json
import os
import sys
import time
import urllib.parse
import urllib.request
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CONFIG = json.load(open(os.path.join(ROOT, "config.json"), encoding="utf-8"))
TZ = ZoneInfo(CONFIG.get("timezone", "Europe/Paris"))
DATA_DIR = os.path.join(ROOT, "data")
os.makedirs(DATA_DIR, exist_ok=True)

UA = "reveil-trajet/1.0"
TOMTOM_URL = "https://api.tomtom.com/routing/1/calculateRoute/{o}:{d}/json"
TOMTOM_KEY = os.environ.get("TOMTOM_KEY", "").strip()
GOOGLE_URL = "https://routes.googleapis.com/directions/v2:computeRoutes"
GOOGLE_KEY = os.environ.get("GOOGLE_MAPS_KEY", "").strip()


def http_json(url, headers=None, timeout=30, body=None):
    data = json.dumps(body).encode("utf-8") if body is not None else None
    req = urllib.request.Request(url, data=data, headers=headers or {"User-Agent": UA})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.loads(r.read().decode("utf-8"))


def geocode(place):
    """Coordonnées via la Base Adresse Nationale, sinon valeurs du config."""
    if place.get("lat") and place.get("lon"):
        return float(place["lat"]), float(place["lon"])
    q = urllib.parse.quote(place["address"])
    data = http_json(f"https://api-adresse.data.gouv.fr/search/?q={q}&limit=1")
    lon, lat = data["features"][0]["geometry"]["coordinates"]
    print(f"Géocodé: {place['address']} -> {lat:.6f}, {lon:.6f}")
    return lat, lon


def tomtom_duration(orig, dest, depart_at, avoid_tolls=True):
    """Durée (minutes) prévue par TomTom pour un départ à depart_at (trafic historique + temps réel)."""
    params = {
        "key": TOMTOM_KEY,
        "departAt": depart_at.isoformat(timespec="seconds"),
        "traffic": "true",
        "travelMode": "car",
        "routeType": "fastest",
    }
    if avoid_tolls:
        params["avoid"] = "tollRoads"
    url = TOMTOM_URL.format(o=f"{orig[0]},{orig[1]}", d=f"{dest[0]},{dest[1]}")
    url += "?" + urllib.parse.urlencode(params)
    last_err = None
    for attempt in range(3):
        try:
            data = http_json(url)
            summary = data["routes"][0]["summary"]
            return round(summary["travelTimeInSeconds"] / 60, 1), ""
        except Exception as e:  # noqa: BLE001
            last_err = e
            time.sleep(2 + attempt * 3)
    raise RuntimeError(f"TomTom indisponible: {last_err}")


def google_duration(orig, dest, depart_at, avoid_tolls=True):
    """Durée (minutes) prévue par Google Routes pour un départ à depart_at."""
    body = {
        "origin": {"location": {"latLng": {"latitude": orig[0], "longitude": orig[1]}}},
        "destination": {"location": {"latLng": {"latitude": dest[0], "longitude": dest[1]}}},
        "travelMode": "DRIVE",
        "routingPreference": "TRAFFIC_AWARE",
        "departureTime": depart_at.astimezone(ZoneInfo("UTC")).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "routeModifiers": {"avoidTolls": avoid_tolls},
    }
    headers = {"User-Agent": UA, "Content-Type": "application/json",
               "X-Goog-Api-Key": GOOGLE_KEY,
               "X-Goog-FieldMask": "routes.duration,routes.description"}
    last_err = None
    for attempt in range(3):
        try:
            route = http_json(GOOGLE_URL, headers, body=body)["routes"][0]
            return round(int(route["duration"].rstrip("s")) / 60, 1), route.get("description", "")
        except Exception as e:  # noqa: BLE001
            last_err = e
            time.sleep(2 + attempt * 3)
    raise RuntimeError(f"Google indisponible: {last_err}")


def slots():
    h, m = map(int, CONFIG["first_departure"].split(":"))
    h2, m2 = map(int, CONFIG["last_departure"].split(":"))
    t, end = h * 60 + m, h2 * 60 + m2
    while t <= end:
        yield f"{t // 60:02d}:{t % 60:02d}"
        t += CONFIG["step_minutes"]


def target_days(now):
    days, d = [], now.date()
    workdays = set(CONFIG.get("workdays", [0, 1, 2, 3, 4]))
    while len(days) < CONFIG.get("days_ahead", 5):
        if d.weekday() in workdays:
            last = datetime.combine(d, datetime.min.time(), TZ).replace(
                hour=int(CONFIG["last_departure"][:2]),
                minute=int(CONFIG["last_departure"][3:]))
            if last > now:
                days.append(d)
        d += timedelta(days=1)
    return days


def main():
    # Google si sa clé est fournie, sinon TomTom
    if GOOGLE_KEY:
        source, duration = "google", google_duration
    elif TOMTOM_KEY:
        source, duration = "tomtom", tomtom_duration
    else:
        sys.exit("Clé manquante : définir GOOGLE_MAPS_KEY ou TOMTOM_KEY.")
    print(f"Source : {source}")
    now = datetime.now(TZ)
    orig = geocode(CONFIG["origin"])
    dest = geocode(CONFIG["destination"])
    out = {
        "generated_at": now.isoformat(timespec="minutes"),
        "origin": {**CONFIG["origin"], "lat": orig[0], "lon": orig[1]},
        "destination": {**CONFIG["destination"], "lat": dest[0], "lon": dest[1]},
        "avoid_tolls": True,
        "source": source,
        "days": [],
    }
    errors = 0
    for day in target_days(now):
        entries = []
        for hhmm in slots():
            dep = datetime.combine(day, datetime.min.time(), TZ).replace(
                hour=int(hhmm[:2]), minute=int(hhmm[3:]))
            if dep <= now:
                continue
            try:
                dur, route = duration(orig, dest, dep)
                entries.append({"dep": hhmm, "min": dur, "route": route})
                print(f"{day} {hhmm}: {dur} min ({route})")
            except Exception as e:  # noqa: BLE001
                errors += 1
                print(f"{day} {hhmm}: ERREUR {e}", file=sys.stderr)
            time.sleep(CONFIG.get("pause_seconds", 1.5))
        if entries:
            out["days"].append({"date": day.isoformat(),
                                "weekday": day.weekday(), "slots": entries})

    if not out["days"]:
        print("Aucune donnée récupérée, predictions.json inchangé.", file=sys.stderr)
        sys.exit(1)

    with open(os.path.join(DATA_DIR, "predictions.json"), "w", encoding="utf-8") as f:
        json.dump(out, f, ensure_ascii=False, indent=1)

    # Historique par jour de semaine (garde les N dernières valeurs par créneau)
    hist_path = os.path.join(DATA_DIR, "history.json")
    try:
        hist = json.load(open(hist_path, encoding="utf-8"))
    except Exception:  # noqa: BLE001
        hist = {"by_weekday": {}, "updated_at": None}
    keep = CONFIG.get("history_keep", 30)
    for d in out["days"]:
        wd = hist["by_weekday"].setdefault(str(d["weekday"]), {})
        for s in d["slots"]:
            arr = wd.setdefault(s["dep"], [])
            arr.append({"date": d["date"], "min": s["min"],
                        "at": out["generated_at"]})
            # une seule valeur par date (la plus récente)
            seen, dedup = set(), []
            for x in reversed(arr):
                if x["date"] not in seen:
                    seen.add(x["date"])
                    dedup.append(x)
            wd[s["dep"]] = list(reversed(dedup))[-keep:]
    hist["updated_at"] = out["generated_at"]
    with open(hist_path, "w", encoding="utf-8") as f:
        json.dump(hist, f, ensure_ascii=False)

    print(f"OK: {len(out['days'])} jours, {errors} erreurs.")


if __name__ == "__main__":
    main()
