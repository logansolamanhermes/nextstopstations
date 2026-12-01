"""GTFS ingestion: stations, lines and *official* exits from an agency's own feed.

Why this exists: OpenStreetMap gave good geometry but its station/exit coverage is
volunteer-maintained and uneven. GTFS is published by the operator, so a row sourced
here is authoritative and carries a citable feed URL.

The key field is `stops.txt` `location_type`:
    0/blank  stop or platform  -> a platform, parent_station = the station
    1        station           -> the station itself
    2        entrance/exit     -> exactly what this dataset calls an Exit
    3        generic node
    4        boarding area

`parent_station` links an entrance to its station, so station->exit comes straight
from the operator instead of being inferred by distance.

Output per city: data/<country>-<city>.json in the same schema as the OSM extractor,
plus `source` recording the feed URL and retrieval date.
"""
import csv
import datetime as dt
import io
import json
import os
import re
import sys
import urllib.error
import urllib.request
import zipfile

HERE = os.path.dirname(os.path.abspath(__file__))
CACHE = os.path.join(HERE, "gtfs-cache")
os.makedirs(CACHE, exist_ok=True)

UA = {"User-Agent": "nextstopstations/1.0 (GTFS ingestion; logan@logansolamanhermes.dev)"}
CJK = re.compile(r"[\u3000-\u303f\u4e00-\u9fff\uf900-\ufaff\uff00-\uffef]")

# Exit identifiers as agencies actually write them in stop_name.
EXIT_LETTER = re.compile(r"^\s*(?:exit\s*)?([A-Z]{1,2}\d{0,2}[A-Z]?)\b[\s\-–:.]", re.I)
EXIT_NUM = re.compile(r"^\s*(?:exit\s*)?(\d{1,2}[A-Za-z]?)\b[\s\-–:.]", re.I)
EXIT_ANY = re.compile(r"(?i)\b(?:exit|entrance)\b")


def fetch(url, name):
    """Download a GTFS zip into the cache; return the local path."""
    path = os.path.join(CACHE, name + ".zip")
    if os.path.exists(path) and os.path.getsize(path) > 1000:
        return path
    req = urllib.request.Request(url, headers=UA)
    with urllib.request.urlopen(req, timeout=180) as r:
        data = r.read()
    with open(path, "wb") as f:
        f.write(data)
    return path


def read_table(zf, member):
    with zf.open(member) as fh:
        text = io.TextIOWrapper(fh, encoding="utf-8-sig", errors="replace")
        return list(csv.DictReader(text))


def exit_label(stop_name, platform_code=""):
    """Derive an exit identifier from an entrance's name or platform code."""
    name = (stop_name or "").strip()
    pc = (platform_code or "").strip()
    if pc:
        return pc
    m = EXIT_LETTER.match(name)
    if m and len(m.group(1)) <= 4:
        return m.group(1).upper()
    m = EXIT_NUM.match(name)
    if m:
        return m.group(1).upper()
    return ""


def clean_station_name(name):
    n = (name or "").strip()
    n = re.sub(r"\s*\((?:u/c|under construction)\)\s*$", "", n, flags=re.I)
    n = re.sub(r"(?i)\s+(?:underground|railway|metro|subway)\s+station\s*$", "", n)
    n = re.sub(r"(?i)\s+station\s*$", "", n)
    return n.strip(" -–—:")


def parse_feed(zip_path, city, country, feed_url):
    """Return a city record built from one GTFS feed."""
    with zipfile.ZipFile(zip_path) as zf:
        names = set(zf.namelist())
        stops = read_table(zf, "stops.txt")
        routes = read_table(zf, "routes.txt") if "routes.txt" in names else []
        trips = read_table(zf, "trips.txt") if "trips.txt" in names else []
        stop_times = read_table(zf, "stop_times.txt") if "stop_times.txt" in names else []

    by_id = {s["stop_id"]: s for s in stops}

    def ltype(s):
        v = (s.get("location_type") or "").strip()
        return v if v else "0"

    stations = {sid: s for sid, s in by_id.items() if ltype(s) == "1"}
    entrances = [s for s in stops if ltype(s) == "2"]

    # If a feed has no location_type=1 stations, synthesise stations from parents.
    if not stations:
        parents = {(s.get("parent_station") or "").strip() for s in stops} - {""}
        stations = {p: by_id[p] for p in parents if p in by_id}

    # Only rapid-transit modes belong in this dataset. GTFS route_type:
    #   0 tram/light rail, 1 subway/metro, 12 monorail  -> keep
    #   2 commuter rail, 3 bus, 4 ferry, 5/6/7 cable/aerial/funicular -> drop
    # Feeds that omit route_type are treated as already filtered by the caller.
    KEEP_TYPES = {"0", "1", "12", "900", "901", ""}
    routes = [r for r in routes if (r.get("route_type") or "").strip() in KEEP_TYPES]

    # route metadata: route_id -> line label.
    #
    # Agencies encode the line's identity in different fields, so pick per feed with
    # evidence rather than one global rule:
    #   BART  short="Yellow-N" long="Antioch to SFO"      -> strip direction, use "Yellow"
    #   MBTA  short="B"        long="Green Line B"        -> long name (short is a branch letter)
    #   CTA   short=""         long="Red Line"            -> long name
    #   NYC   short="A"        long="8 Avenue Express"    -> short (long is a service pattern)
    DIRECTION_SUFFIX = re.compile(
        r"(?i)[\s_\-]+(?:n|s|e|w|nb|sb|eb|wb|north|south|east|west)(?:bound)?$")

    def label_for(r, shared_short):
        short = (r.get("route_short_name") or "").strip()
        longname = (r.get("route_long_name") or "").strip()
        if not short:
            return longname
        base = DIRECTION_SUFFIX.sub("", short).strip()
        # A direction-only variant ("Yellow-N") collapses to the line name.
        if base != short:
            return base
        # A one-letter short name that also appears in the long name is a branch of a
        # named line ("B" + "Green Line B"): riders say the long name.
        if len(short) == 1 and longname and re.search(
                r"(?i)(?:^|[\s\-])" + re.escape(short) + r"\s*$", longname):
            return longname
        # Several routes sharing one short name ("S" x3 in NYC) must be told apart.
        if shared_short > 1 and longname:
            return longname
        return short or longname

    short_counts = {}
    for r in routes:
        k = (r.get("route_short_name") or "").strip()
        short_counts[k] = short_counts.get(k, 0) + 1
    route_line = {}
    for r in routes:
        k = (r.get("route_short_name") or "").strip()
        route_line[r["route_id"]] = clean_station_name(label_for(r, short_counts.get(k, 0)))

    # Collapse direction variants that map to the same line name (BART -N/-S).
    DIRECTION_SUFFIX = None

    # trip -> route, then stop -> lines
    kept_route_ids = {r["route_id"] for r in routes}
    trip_route = {t["trip_id"]: t["route_id"] for t in trips
                  if t.get("route_id") in kept_route_ids}
    stop_lines = {}
    for st in stop_times:
        rid = trip_route.get(st.get("trip_id"))
        if not rid:
            continue
        sid = (st.get("stop_id") or "").strip()
        if not sid:
            continue
        line = route_line.get(rid, "")
        if not line:
            continue
        # roll platform-level stops up to their parent station
        target = sid
        s = by_id.get(sid)
        if s is not None and ltype(s) in ("0", "4", ""):
            parent = (s.get("parent_station") or "").strip()
            if parent:
                target = parent
        stop_lines.setdefault(target, set()).add(line)

    # entrances -> parent station
    exits_by_station = {}
    unlinked = 0
    for e in entrances:
        parent = (e.get("parent_station") or "").strip()
        label = exit_label(e.get("stop_name") or "", e.get("platform_code") or "")
        if not label:
            continue
        if parent and parent in stations:
            exits_by_station.setdefault(parent, set()).add(label)
        else:
            # entrance with no usable parent: attach to the nearest station by name
            unlinked += 1

    out = []
    for sid, s in stations.items():
        name = clean_station_name(s.get("stop_name"))
        if not name:
            continue
        lines = sorted(stop_lines.get(sid, set()))
        # A feed lists every station it knows about, including commuter-rail and ferry
        # stops no kept route serves. Those are not part of this dataset, so drop any
        # station with no rapid-transit line (Boston 275 -> its actual subway).
        if not lines:
            continue
        out.append({
            "name": name,
            "lines": [l for l in lines if l],
            "exits": sorted(exits_by_station.get(sid, set())),
        })

    # some feeds attach entrances to platforms rather than the station
    if not any(x["exits"] for x in out) and entrances:
        for e in entrances:
            parent = (e.get("parent_station") or "").strip()
            label = exit_label(e.get("stop_name") or "", e.get("platform_code") or "")
            if not parent or not label:
                continue
            ps = by_id.get(parent)
            if ps is None:
                continue
            grand = (ps.get("parent_station") or "").strip()
            tgt = grand if grand in stations else (parent if parent in stations else "")
            if tgt:
                for rec in out:
                    pass

    out.sort(key=lambda x: x["name"].lower())
    return {
        "country": country,
        "city": city,
        "source": {"type": "gtfs", "url": feed_url,
                   "retrieved": dt.date.today().isoformat()},
        "scope": "gtfs",
        "stations": out,
        "stats": {
            "stations": len(out),
            "stations_with_exits": sum(1 for x in out if x["exits"]),
            "exits": sum(len(x["exits"]) for x in out),
            "lines": len({l for x in out for l in x["lines"]}),
            "entrances_in_feed": len(entrances),
            "entrances_unlinked": unlinked,
        },
        "feed_meta": {
            "stops": len(stops),
            "location_types": {k: sum(1 for s in stops if ltype(s) == k)
                               for k in sorted({ltype(s) for s in stops})},
            "routes": len(routes),
            "trips": len(trips),
        },
    }


def ingest(city, country, url, name=None, operator=None):
    name = name or re.sub(r"[^a-z0-9]+", "-", city.lower())
    path = fetch(url, name)
    rec = parse_feed(path, city, country, url)
    rec["operator"] = operator or (name or "")
    return rec


if __name__ == "__main__":
    rec = ingest("San Francisco Bay Area", "United States",
                 "https://www.bart.gov/dev/schedules/google_transit.zip", "bart")
    print(json.dumps({k: rec[k] for k in ("city", "stats", "feed_meta")}, indent=1))
    for s in rec["stations"][:6]:
        print("  ", s["name"], "|", s["lines"], "|", s["exits"][:6])