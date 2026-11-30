"""Extract stations, lines and exits for one city from OSM, using its admin boundary.

Bbox extraction was wrong: Hong Kong's rectangle ran north into Shenzhen and picked up
131 Shenzhen stations. Every city is now clipped to its OSM administrative area, so
neighbouring networks cannot leak in.

Two-tier fallback: area() query first; if the city has no resolved boundary, fall back
to the bbox but record `scope: bbox` in the output so the difference is visible.
"""
import json
import math
import os
import re
import sys
import time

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
DIRECTIONAL = re.compile(r"(=>|⇒|→|←|-->|->|–|—|\bto\b|\bdirection\b|\bbound\b|\bvia\b|↺|↻)")

SNAP_STOP = 260.0
MERGE_STATION = 150.0
EXIT_NEAR = 240.0


def haversine(a, b):
    R = 6371000.0
    p1, p2 = math.radians(a[0]), math.radians(b[0])
    dp = p2 - p1
    dl = math.radians(b[1] - a[1])
    h = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2 * R * math.asin(math.sqrt(h))


def centroid(coords):
    return (sum(c[0] for c in coords) / len(coords), sum(c[1] for c in coords) / len(coords))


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


def line_name(tags):
    base = line_label(tags.get("name") or "", tags.get("name:en") or "")
    if not base:
        base = line_label(tags.get("name:en") or "", "")
    if not base:
        base = (tags.get("ref") or "").strip()
    return base


SCOPE = "{scope}"


def build_station_query(area_id=None, bbox=None):
    clip = "(area.a)" if area_id else f"({bbox[0]},{bbox[1]},{bbox[2]},{bbox[3]})"
    sel = f"area({area_id})->.a;" if area_id else ""
    return f"""[out:json][timeout:200];
{sel}
(
  node["railway"="station"]["station"~"^(subway|light_rail|monorail)$"]{clip};
  node["railway"="station"]["subway"="yes"]{clip};
  node["public_transport"="station"]["subway"="yes"]{clip};
  node["station"~"^(subway|light_rail|monorail)$"]{clip};
  node["railway"="subway_entrance"]{clip};
);
out body qt;
"""


def build_route_query(area_id=None, bbox=None):
    clip = "(area.a)" if area_id else f"({bbox[0]},{bbox[1]},{bbox[2]},{bbox[3]})"
    sel = f"area({area_id})->.a;" if area_id else ""
    return f"""[out:json][timeout:200];
{sel}
(
  relation["route"~"^(subway|light_rail|monorail)$"]{clip};
  relation["route"="train"]["network"~"(?i)metro|subway|underground|u-bahn|metropolit|rapid|mtr|s-bahn|rer|overground|s-tog|urban rail"]{clip};
)->.r;
.r out body;
node(r.r);
out skel qt;
"""


def natural_key(s):
    return [int(t) if t.isdigit() else t.lower() for t in re.split(r"(\d+)", s or "")]


def nkey(n):
    n = (n or "").lower().strip()
    n = re.sub(r"\s*\((?:m|metro|subway|u|s)\)\s*$", "", n)
    return re.sub(r"\s+", " ", n)


def extract(country, city, area_id=None, bbox=None):
    res = ovp.overpass(build_station_query(area_id, bbox), timeout=ovp.HARD_TIMEOUT)
    els = list(res["elements"])
    try:
        rres = ovp.overpass(build_route_query(area_id, bbox), timeout=ovp.HARD_TIMEOUT)
        els.extend(rres["elements"])
    except Exception as e:  # noqa: BLE001
        print(f"  routes unavailable for {city}: {type(e).__name__}", flush=True)

    raw, ents, rels = [], [], []
    node_xy, way_xy = {}, {}
    for el in els:
        t = el.get("tags") or {}
        if el["type"] == "relation":
            rels.append(el)
            continue
        if el["type"] == "node":
            if el.get("lat") is None:
                continue
            node_xy[el["id"]] = (el["lat"], el["lon"])
            if t.get("railway") == "subway_entrance":
                lab = clean_exit_label(t)
                if lab:
                    ents.append((el["lat"], el["lon"], lab))
                continue
            rw = t.get("railway")
            ok = (
                (rw == "station" and (t.get("station") in ("subway", "light_rail", "monorail")
                                      or t.get("subway") == "yes"))
                or (t.get("public_transport") == "station" and t.get("subway") == "yes")
                or t.get("station") in ("subway", "light_rail", "monorail")
            )
            if not ok:
                continue
            nm = station_name(t)
            if nm:
                raw.append({"name": nm, "lat": el["lat"], "lon": el["lon"]})
        elif el["type"] == "way":
            c = el.get("center") or {}
            if c.get("lat") is not None:
                way_xy[el["id"]] = (c["lat"], c["lon"])

    clusters = []
    for st in raw:
        hit = None
        for c in clusters:
            if haversine((st["lat"], st["lon"]), c["center"]) > MERGE_STATION:
                continue
            a, b = st["name"].lower(), c["name"].lower()
            if a == b or a in b or b in a:
                hit = c
                break
        if hit:
            hit["pts"].append((st["lat"], st["lon"]))
            hit["center"] = centroid(hit["pts"])
        else:
            clusters.append({"name": st["name"], "pts": [(st["lat"], st["lon"])],
                             "center": (st["lat"], st["lon"]), "lines": set()})

    routes = {}
    for rel in rels:
        t = rel.get("tags") or {}
        if t.get("route") not in ("subway", "light_rail", "monorail", "train"):
            continue
        label = line_name(t)
        if not label or EXCLUDE_ROUTE.search(label):
            continue
        r = routes.setdefault(label.lower(), {"name": label, "pts": []})
        for m in rel.get("members", []):
            c = node_xy.get(m["ref"]) if m["type"] == "node" else way_xy.get(m["ref"])
            if c:
                r["pts"].append(c)
    routes = [r for r in routes.values() if r["pts"]]

    for c in clusters:
        cands = [(min(haversine(c["center"], p) for p in r["pts"]), r["name"]) for r in routes]
        cands = [x for x in cands if x[0] <= SNAP_STOP]
        if cands:
            best = min(x[0] for x in cands)
            c["lines"] = {n for d, n in cands if d <= best + 70}

    for lat, lon, lab in ents:
        ds = sorted((haversine((lat, lon), c["center"]), i) for i, c in enumerate(clusters))
        if not ds or ds[0][0] > EXIT_NEAR:
            continue
        best = ds[0][0]
        for d, i in ds:
            if d <= min(best + 60, EXIT_NEAR):
                if lab.lower() in clusters[i]["name"].lower():
                    continue
                clusters[i].setdefault("exits", set()).add(lab)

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
        "bbox": list(bbox) if bbox else None,
        "stations": out,
        "stats": {
            "stations": len(out),
            "stations_with_exits": sum(1 for s in out if s["exits"]),
            "exits": sum(len(s["exits"]) for s in out),
            "lines": len({l for s in out for l in s["lines"]}),
            "routes": len(routes),
        },
    }