"""Extract metro stations/lines/exits from OSM route membership (authoritative).

Why this replaces the proximity approach:
  * Hong Kong tags its core stations as `railway=stop` members of the route relation,
    not as standalone `railway=station` nodes. Station-node extraction missed Central,
    Admiralty and Mong Kok entirely.
  * A route member IS the station's line. Taking the line from the relation removes all
    distance guessing (the old 260 m SNAP_STOP hack).
  * Clipping to the city's administrative area stops neighbour networks leaking in
    (Hong Kong's bbox had swallowed 131 Shenzhen stations).

Output per city: data/<country>-<city>.json with scope + provenance recorded.
"""
import json
import math
import os
import re
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import ovp  # noqa: E402
from lineutil import line_label  # noqa: E402

CJK = re.compile(r"[\u3000-\u303f\u4e00-\u9fff\uf900-\ufaff\uff00-\uffef]")
FOREIGN = re.compile(r"[\u0600-\u06ff\u0590-\u05ff\u0400-\u04ff\u0e00-\u0e7f\u0900-\u097f]")
EXCLUDE_ROUTE = re.compile(
    r"(?i)people ?mover|\bAPM\b|airside|landside|airport shuttle|funicular|maglev|"
    r"heritage|museum line|\btram\b|\btrams\b|streetcar|\bcable\b(?=\s*(?:car|line|railway))"
)
ROUTE_TYPES = ("subway", "light_rail", "monorail")
EXIT_NEAR = 260.0
MERGE_STATION = 160.0


def haversine(a, b):
    R = 6371000.0
    p1, p2 = math.radians(a[0]), math.radians(b[0])
    dp = p2 - p1
    dl = math.radians(b[1] - a[1])
    h = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2 * R * math.asin(math.sqrt(h))


def latin_tail(s):
    s = (s or "").strip()
    if not s or not CJK.search(s):
        return s
    m = re.search(r"([A-Za-z][A-Za-z0-9'’\.\-&/() ,:]*)$", s)
    if m:
        t = m.group(1).strip(" -–—/(,")
        if len(t) > 1:
            return t
    return ""


def station_name(tags):
    for k in ("name:en", "name:en-GB", "int_name", "official_name:en", "name:latin", "alt_name:en"):
        v = tags.get(k)
        if v and not CJK.search(v):
            return v.strip()
    v = latin_tail(tags.get("name"))
    if v and not FOREIGN.search(v):
        return v
    for k in ("name:fr", "name:es", "name:de", "name:it", "name:pt"):
        v = tags.get(k)
        if v and not CJK.search(v) and not FOREIGN.search(v):
            return v.strip()
    v = latin_tail(tags.get("name"))
    if v:
        return v
    for k in ("official_name", "name", "alt_name"):
        v = tags.get(k)
        if v:
            return v.strip()
    return ""


def clean_exit_label(tags):
    ref = (tags.get("ref") or "").strip()
    if ref:
        m = re.match(r"(?i)^(?:exit|ausgang|sortie|salida|uscita)\s*[:#]?\s*(.+)$", ref)
        return (m.group(1) if m else ref).strip()
    name = (tags.get("name:en") or "").strip() or latin_tail(tags.get("name")) or ""
    if not name:
        return ""
    m = re.match(
        r"(?i)^(?:exits?|entrance|ausgang|sortie|salida|uscita|utgang|ingang|wejście|выход|"
        r"出口|出入口|вход)\s*[:#]?\s*(.+)$", name)
    if m:
        name = m.group(1).strip()
    if CJK.search(name):
        m2 = re.search(r"(\d{1,2}[A-Za-z]?)\s*(?:番)?\s*(?:出口|出入口|号)", name)
        return m2.group(1) if m2 else ""
    return name


def route_label(tags):
    lab = line_label(tags.get("name") or "", tags.get("name:en") or "")
    if not lab:
        lab = line_label(tags.get("name:en") or "", "")
    if not lab:
        lab = (tags.get("ref") or "").strip()
    return lab


def q_routes(area_id=None, bbox=None):
    if area_id:
        head, clip = f"area({area_id})->.a;", "(area.a)"
    else:
        head, clip = "", f"({bbox[0]},{bbox[1]},{bbox[2]},{bbox[3]})"
    return f"""[out:json][timeout:200];
{head}
(
  relation["route"="subway"]{clip};
  relation["route"="light_rail"]{clip};
  relation["route"="monorail"]{clip};
)->.r;
.r out body;
node(r.r){clip};
out body qt;
"""


def q_entrances(area_id=None, bbox=None):
    if area_id:
        head, clip = f"area({area_id})->.a;", "(area.a)"
    else:
        head, clip = "", f"({bbox[0]},{bbox[1]},{bbox[2]},{bbox[3]})"
    return f"""[out:json][timeout:200];
{head}
node["railway"="subway_entrance"]{clip};
out body qt;
"""


def natural_key(s):
    return [int(t) if t.isdigit() else t.lower() for t in re.split(r"(\d+)", s or "")]


def nkey(n):
    n = (n or "").lower().strip()
    n = re.sub(r"\s*\((?:m|metro|subway|u|s)\)\s*$", "", n)
    return re.sub(r"\s+", " ", n)


def extract(country, city, area_id=None, bbox=None):
    rres = ovp.overpass(q_routes(area_id, bbox), timeout=ovp.HARD_TIMEOUT)
    rels = [e for e in rres["elements"] if e["type"] == "relation"]
    nodes = {e["id"]: e for e in rres["elements"] if e["type"] == "node" and e.get("lat") is not None}

    stations = {}   # stop node id -> {name, lat, lon, lines:set}
    for rel in rels:
        t = rel.get("tags") or {}
        if t.get("route") not in ROUTE_TYPES and t.get("route") != "train":
            continue
        lab = route_label(t)
        if not lab or EXCLUDE_ROUTE.search(lab):
            continue
        for m in rel.get("members", []):
            if m["type"] != "node":
                continue
            role = m.get("role") or ""
            if role not in ("stop", "stop_entry_only", "stop_exit_only", ""):
                continue
            n = nodes.get(m["ref"])
            if not n:
                continue
            nm = station_name(n.get("tags") or {})
            if not nm:
                continue
            rec = stations.setdefault(m["ref"], {"name": nm, "lat": n["lat"], "lon": n["lon"], "lines": set()})
            rec["lines"].add(lab)

    # merge duplicate platform nodes for the same station
    clusters = []
    for rec in stations.values():
        hit = None
        for c in clusters:
            if haversine((rec["lat"], rec["lon"]), c["center"]) > MERGE_STATION:
                continue
            a, b = rec["name"].lower(), c["name"].lower()
            if a == b or a in b or b in a:
                hit = c
                break
        if hit:
            hit["lines"] |= rec["lines"]
            n = len(hit["pts"]) + 1
            hit["center"] = ((hit["center"][0] * (n - 1) + rec["lat"]) / n,
                             (hit["center"][1] * (n - 1) + rec["lon"]) / n)
            hit["pts"].append((rec["lat"], rec["lon"]))
        else:
            clusters.append({"name": rec["name"], "center": (rec["lat"], rec["lon"]),
                             "pts": [(rec["lat"], rec["lon"])], "lines": set(rec["lines"])})

    # exits
    # The query and the attach loop are separated on purpose: when one except
    # wrapped both, a transient mirror failure on the *entrance* query threw away
    # every exit already parsed, and the city still validated as ok with 0 exits
    # (Hong Kong, Nanjing, Xi'an). Keep the parsed exits and say so loudly.
    # An entrance query that returns [] is almost always a stale mirror, not an
    # entrance-free city: the identical query gave 648 nodes for Hong Kong on one call
    # and 0 on the next. allow_empty=True made that silently acceptable, which is how
    # Hong Kong, Nanjing and Xi'an were published with exits=0. Only accept an empty
    # answer after several independent confirmations, and say so when we do.
    eres, empties = None, 0
    for attempt in range(4):
        try:
            cand = ovp.overpass(q_entrances(area_id, bbox), timeout=ovp.HARD_TIMEOUT)
        except Exception as exc:  # noqa: BLE001
            if attempt == 3:
                print(f"  entrances unavailable for {city}: {type(exc).__name__}", flush=True)
            continue
        if cand and cand.get("elements"):
            eres = cand
            break
        empties += 1
    if eres is None and empties:
        print(f"  {city}: entrance query returned empty {empties}x; recording no exits", flush=True)
    try:
        for e in (eres or {}).get("elements") or []:
            if e["type"] != "node" or e.get("lat") is None:
                continue
            lab = clean_exit_label(e.get("tags") or {})
            if not lab:
                continue
            ds = sorted((haversine((e["lat"], e["lon"]), c["center"]), i) for i, c in enumerate(clusters))
            if not ds or ds[0][0] > EXIT_NEAR:
                continue
            best = ds[0][0]
            for d, i in ds:
                if d <= min(best + 60, EXIT_NEAR):
                    if lab.lower() in clusters[i]["name"].lower():
                        continue
                    clusters[i].setdefault("exits", set()).add(lab)
    except Exception as exc:  # noqa: BLE001
        print(f"  entrances unavailable for {city}: {type(exc).__name__}: {exc}", flush=True)

    out = [{"name": c["name"], "lines": sorted(c["lines"], key=natural_key),
            "exits": sorted(c.get("exits", set()), key=natural_key)} for c in clusters]
    merged = {}
    for s in out:
        k = nkey(s["name"])
        if k in merged:
            m = merged[k]
            m["lines"] = sorted(set(m["lines"]) | set(s["lines"]), key=natural_key)
            m["exits"] = sorted(set(m["exits"]) | set(s["exits"]), key=natural_key)
            if len(s["name"]) < len(m["name"]):
                m["name"] = s["name"]
        else:
            merged[k] = dict(s)
    out = list(merged.values())

    station_keys = {nkey(s["name"]) for s in out}
    for s in out:
        s["lines"] = [l for l in s["lines"] if nkey(l) not in station_keys]
    out.sort(key=lambda s: (natural_key(s["name"]), s["lines"]))

    return {
        "country": country,
        "city": city,
        "scope": "area" if area_id else "bbox",
        "area_id": area_id,
        "stations": out,
        "stats": {
            "stations": len(out),
            "stations_with_exits": sum(1 for s in out if s["exits"]),
            "exits": sum(len(s["exits"]) for s in out),
            # False only when the entrance query itself raised (a 200-but-empty
            # answer still counts as known). Lets the runner retry instead of
            # publishing a station list with silently missing exits.
            "exits_known": eres is not None,
            "lines": len({l for s in out for l in s["lines"]}),
            "routes": len(rels),
        },
    }