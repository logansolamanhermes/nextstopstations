#!/usr/bin/env python3
"""Per-city extractor for operators that publish a public API.

The point of this file is the workflow the user asked for: take a city, go to the
operator's own source, pull stations and lines, and record where each field came from.
Nothing here invents data; a city that the source cannot serve is reported, not filled.

Currently implemented:
    London   — TfL Unified API (stations + lines; TfL publishes no exit data)

Adding a city means adding one function with the same contract:
    returns {"stations": [{"name", "lines", "exits"}], "operator", "source_url"}
"""
import argparse
import json
import os
import sys
import time
import urllib.error
import urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))
DATA = os.path.join(HERE, "data")
UA = {"User-Agent": "nextstopstations/1.0 (metro catalogue)"}

TFL = "https://api.tfl.gov.uk"
# London's official station count (272) is the Underground only, so that is the primary
# scope: it lets the extraction be checked against the operator's own figure exactly.
# The wider rapid-transit network (DLR, Elizabeth line, the named Overground lines) is
# real and is recorded, but it is NOT mixed into the primary count — mixing them is how
# a clean 272 turns into an unverifiable 429.
TFL_MODES = ["tube"]
TFL_MODES_EXTENDED = ["tube", "elizabeth-line", "dlr", "overground"]

# TfL line ids -> the names a reader expects.
TFL_NAMES = {
    "bakerloo": "Bakerloo", "central": "Central", "circle": "Circle",
    "district": "District", "hammersmith-city": "Hammersmith & City",
    "jubilee": "Jubilee", "metropolitan": "Metropolitan", "northern": "Northern",
    "piccadilly": "Piccadilly", "victoria": "Victoria",
    "waterloo-city": "Waterloo & City", "elizabeth": "Elizabeth",
    "dlr": "DLR", "london-overground": "London Overground",
}


def get(url, tries=3, timeout=40):
    last = None
    for n in range(tries):
        try:
            req = urllib.request.Request(url, headers=UA)
            with urllib.request.urlopen(req, timeout=timeout) as r:
                return json.loads(r.read().decode())
        except Exception as e:  # noqa: BLE001
            last = e
            time.sleep(2 * (n + 1))
    raise RuntimeError(f"GET {url} failed: {last}")


def tfl_lines(extended=False):
    """All lines in the modes we accept, with their display names."""
    out = {}
    for mode in (TFL_MODES_EXTENDED if extended else TFL_MODES):
        try:
            for line in get(f"{TFL}/Line/Mode/{mode}"):
                out[line["id"]] = TFL_NAMES.get(line["id"], line["name"])
        except RuntimeError:
            continue
    return out


def tfl_line_stops(line_id):
    """Station-level stops on one line. TfL returns children (platforms) too; only the
    parent station records are kept."""
    data = get(f"{TFL}/Line/{line_id}/StopPoints")
    out = []
    for sp in data:
        name = (sp.get("commonName") or "").strip()
        if not name:
            continue
        # Platform records end in a digit suffix and duplicate the parent station.
        if sp.get("stopType") == "NaptanMetroPlatform":
            continue
        out.append(name)
    return out


def london(extended=False):
    lines = tfl_lines(extended)
    if not lines:
        raise RuntimeError("TfL returned no lines")

    stations = {}
    for line_id, line_name in sorted(lines.items()):
        try:
            names = tfl_line_stops(line_id)
        except RuntimeError as e:
            print(f"    line {line_id} failed: {e}", file=sys.stderr)
            continue
        for name in names:
            clean = name
            for suffix in (" Underground Station", " DLR Station",
                           " Rail Station", " Station"):
                if clean.endswith(suffix):
                    clean = clean[: -len(suffix)]
                    break
            rec = stations.setdefault(clean, {"name": clean, "lines": [], "exits": []})
            if line_name not in rec["lines"]:
                rec["lines"].append(line_name)
        print(f"    {line_name:22} {len(names):3} stops", file=sys.stderr)

    return {
        "operator": "tfl",
        "source_url": "https://api.tfl.gov.uk",
        "extended": extended,
        "stations": sorted(stations.values(), key=lambda s: s["name"]),
        "feed_note": ("TfL Unified API (Underground): stations and lines official; "
                      "TfL publishes no per-station exit data"
                      + ("; extended network included"
                         if extended else "; DLR, Elizabeth and Overground excluded")),
    }


CITIES = {"London": london}


def save(city, country, payload):
    slug = city.lower().replace(" ", "-")
    suffix = "-extended" if payload.get("extended") else ""
    path = os.path.join(DATA, f"{country.lower().replace(' ', '-')}-{slug}{suffix}.json")
    prev = {}
    if os.path.exists(path):
        try:
            prev = json.load(open(path, encoding="utf-8"))
        except Exception:  # noqa: BLE001
            prev = {}

    stations = payload["stations"]
    # Attach exits from an existing OSM record where names agree; otherwise leave blank.
    osm_exits = {}
    for st in prev.get("stations", []):
        if st.get("lines") and st.get("exits") and prev.get("scope") != "gtfs":
            osm_exits[st["name"].lower().strip()] = st["exits"]

    matched = 0
    for st in stations:
        key = st["name"].lower().strip()
        if key in osm_exits:
            st["exits"] = osm_exits[key]
            matched += 1
        st["station_source"] = f'api:{payload["operator"]}'
        st["exit_source"] = "osm" if st["exits"] else ""

    rec = {
        "country": country,
        "city": city,
        "scope": "gtfs",       # official operator data, same trust class
        "official_stations": None,
        "gate_note": payload.get("feed_note", ""),
        "stations": stations,
        "stats": {
            "stations": len(stations),
            "stations_with_exits": sum(1 for s in stations if s["exits"]),
            "exits": sum(len(s["exits"]) for s in stations),
            "lines": len({l for s in stations for l in s["lines"]}),
        },
        "provenance": {
            "station_source": f'api:{payload["operator"]}',
            "exit_source": "osm" if matched else "",
            "osm_exits_matched": matched,
            "source_url": payload["source_url"],
        },
    }
    json.dump(rec, open(path, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    return path, rec


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("city", nargs="?", help="city name, e.g. London")
    ap.add_argument("--extended", action="store_true",
                    help="include DLR, Elizabeth line and Overground (count will not "
                         "match the 272 Underground reference)")
    args = ap.parse_args()
    todo = [args.city] if args.city else list(CITIES)
    for city in todo:
        if city not in CITIES:
            print(f"{city}: no API extractor implemented")
            continue
        print(f"{city}: fetching from operator", flush=True)
        try:
            payload = CITIES[city](extended=args.extended) if city == "London" \
                else CITIES[city]()
        except Exception as e:  # noqa: BLE001
            print(f"{city}: FAILED {type(e).__name__}: {e}")
            continue
        path, rec = save(city, "United Kingdom", payload)
        s = rec["stats"]
        print(f"{city}: {s['stations']} stations, {s['lines']} lines, "
              f"{s['exits']} exits -> {os.path.basename(path)}")


if __name__ == "__main__":
    main()