#!/usr/bin/env python3
"""
Collecte des prévisions Waze (sans péage) pour le trajet domicile -> travail.

Pour chacun des prochains jours ouvrés, interroge Waze pour une série d'heures
de départ (ex. 06:00 a 08:50 toutes les 10 min) et enregistre la durée prévue.
Résultat écrit dans data/predictions.json, historique cumulé dans data/history.json.

Lancé automatiquement par GitHub Actions (voir .github/workflows/collect.yml).
"""
import json
import math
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

UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/131.0 Safari/537.36")
WAZE_URLS = [
    "https://www.waze.com/row-RoutingManager/routingRequest",
    "https://www.waze.com/RoutingManager/routingRequest",
]


def http_json(url, headers=None, timeout=30):
    req = urllib.request.Request(url, headers=headers or {"User-Agent": UA})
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


def waze_duration(orig, dest, minutes_from_now, avoid_tolls=True):
    """Durée (minutes) de l'itinéraire le plus rapide proposé par Waze."""
    options = ["AVOID_TRAILS:t"]
    if avoid_tolls:
        options.append("AVOID_TOLL_ROADS:t")
    params = {
        "from": f"x:{orig[1]} y:{orig[0]}",
        "to": f"x:{dest[1]} y:{dest[0]}",
        "at": str(int(minutes_from_now)),
        "returnJSON": "true",
        "returnGeometries": "false",
        "returnInstructions": "false",
        "timeout": "60000",
        "nPaths": "3",
        "options": ",".join(options),
    }
    headers = {"User-Agent": UA, "Referer": "https://www.waze.com/",
               "Accept": "application/json"}
    last_err = None
    for base in WAZE_URLS:
        url = base + "?" + urllib.parse.urlencode(params)
        for attempt in range(3):
            try:
                data = http_json(url, headers)
                if "error" in data:
                    raise RuntimeError(data["error"])
                routes = data.get("alternatives") or [data]
                best = None
                for alt in routes:
                    resp = alt.get("response", alt)
                    res = resp.get("results", [])
                    if isinstance(res, dict):
                        res = [res]
                    secs = sum(s.get("crossTime", 0) for s in res)
                    toll = bool(resp.get("isToll")) or any(s.get("isToll") for s in res)
                    if avoid_tolls and toll:
                        continue
                    if secs and (best is None or secs < best[0]):
                        best = (secs, resp.get("routeName", ""))
                if best:
                    return round(best[0] / 60, 1), best[1]
                raise RuntimeError("aucun itinéraire sans péage")
            except Exception as e:  # noqa: BLE001
                last_err = e
                time.sleep(2 + attempt * 3)
    raise RuntimeError(f"Waze indisponible: {last_err}")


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
    now = datetime.now(TZ)
    orig = geocode(CONFIG["origin"])
    dest = geocode(CONFIG["destination"])
    out = {
        "generated_at": now.isoformat(timespec="minutes"),
        "origin": {**CONFIG["origin"], "lat": orig[0], "lon": orig[1]},
        "destination": {**CONFIG["destination"], "lat": dest[0], "lon": dest[1]},
        "avoid_tolls": True,
        "source": "waze",
        "days": [],
    }
    errors = 0
    for day in target_days(now):
        entries = []
        for hhmm in slots():
            dep = datetime.combine(day, datetime.min.time(), TZ).replace(
                hour=int(hhmm[:2]), minute=int(hhmm[3:]))
            delta = math.ceil((dep - now).total_seconds() / 60)
            if delta < 0:
                continue
            try:
                dur, route = waze_duration(orig, dest, delta)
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
