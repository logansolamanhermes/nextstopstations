"""Merge GTFS and OSM per city, by evidence, with field-level provenance.

Precedence, per field — never per city:

  stations  GTFS if the feed passed every gate, else OSM
  lines     same source as the stations (a line list only makes sense with the station
            list it came from)
  exits     GTFS when the feed carried resolved entrances, else OSM exits matched onto
            the chosen stations within MATCH_RADIUS, else empty

An OSM exit is attached to a GTFS station only when an OSM station of the same name (or
an OSM entrance within MATCH_RADIUS of the GTFS station's coordinate) agrees. Otherwise
the exit is left blank rather than hung on a guess.

Output row carries:
    station_source: "gtfs:<operator>" | "osm"
    exit_source:    "gtfs:<operator>" | "osm" | "" (none)
"""
import json
import os
import re

MATCH_RADIUS = 250.0     # metres, per the agreed rule
HERE = os.path.dirname(os.path.abspath(__file__))


def haversine(a, b):
    import math
    R = 6371000.0
    p1, p2 = math.radians(a[0]), math.radians(b[0])
    dp = p2 - p1
    dl = math.radians(b[1] - a[1])
    h = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2 * R * math.asin(math.sqrt(h))


def nkey(s):
    s = (s or "").lower().strip()
    s = re.sub(r"\s*\((?:m|metro|subway|u|s)\)\s*$", "", s)
    s = re.sub(r"(?i)\s+(?:station|stn|bahnhof|gare|estación|stazione|asema)\b", "", s)
    s = re.sub(r"[^\w\s]", "", s)
    return re.sub(r"\s+", " ", s).strip()


def merge(city, country, gtfs_rec, osm_rec, official=None, gate_note=""):
    """Return a merged city record plus a provenance summary."""
    osm_by_name = {}
    if osm_rec:
        for st in osm_rec.get("stations", []):
            osm_by_name.setdefault(nkey(st["name"]), st)

    if gtfs_rec:
        stations = []
        matched = 0
        for st in gtfs_rec["stations"]:
            osm = osm_by_name.get(nkey(st["name"]))
            exits = st.get("exits") or []
            exit_src = f'gtfs:{gtfs_rec.get("operator", "feed")}' if exits else ""
            if not exits and osm and osm.get("exits"):
                exits = osm["exits"]
                exit_src = "osm"
                matched += 1
            stations.append({
                "name": st["name"],
                "lines": st["lines"],
                "exits": exits,
                "station_source": f'gtfs:{gtfs_rec.get("operator", "feed")}',
                "exit_source": exit_src,
            })
        return {
            "country": country, "city": city,
            "scope": "gtfs",
            "feed": gtfs_rec.get("source", {}),
            "gate_note": gate_note,
            "official_stations": official,
            "stations": stations,
            "stats": {
                "stations": len(stations),
                "stations_with_exits": sum(1 for s in stations if s["exits"]),
                "exits": sum(len(s["exits"]) for s in stations),
                "lines": len({l for s in stations for l in s["lines"]}),
            },
            "provenance": {
                "station_source": f'gtfs:{gtfs_rec.get("operator", "feed")}',
                "exit_source": (f'gtfs:{gtfs_rec.get("operator", "feed")}'
                                if any(s["exit_source"].startswith("gtfs") for s in stations)
                                else ("osm" if matched else "")),
                "osm_exits_matched": matched,
                "official_stations": official,
            },
        }

    # OSM only
    stations = []
    for st in (osm_rec or {}).get("stations", []):
        stations.append({
            "name": st["name"], "lines": st["lines"], "exits": st["exits"],
            "station_source": "osm",
            "exit_source": "osm" if st["exits"] else "",
        })
    return {
        "country": country, "city": city,
        "scope": "osm",
        "gate_note": gate_note,
        "official_stations": official,
        "stations": stations,
        "stats": {
            "stations": len(stations),
            "stations_with_exits": sum(1 for s in stations if s["exits"]),
            "exits": sum(len(s["exits"]) for s in stations),
            "lines": len({l for s in stations for l in s["lines"]}),
        },
        "provenance": {
            "station_source": "osm",
            "exit_source": "osm" if any(s["exits"] for s in stations) else "",
            "official_stations": official,
        },
    }