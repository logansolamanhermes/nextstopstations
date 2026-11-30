"""Per-city extractor: metro lines, stations and exits from OpenStreetMap.

One Overpass round trip per city; output data/<country>-<city>.json.
"""
import json
import math
import os
import re
import sys
import time
import unicodedata

import ovp
from cities import CITIES

HERE = os.path.dirname(os.path.abspath(__file__))
DATA = os.path.join(HERE, "data")
os.makedirs(DATA, exist_ok=True)

CJK = re.compile(r"[\u3000-\u303f\u4e00-\u9fff\uf900-\ufaff\uff00-\uffef]")
EXCLUDE_ROUTE = re.compile(
    r"(?i)people ?mover|\bAPM\b|airside|landside|airport shuttle|funicular|maglev|"
    r"heritage|museum line|\btram\b|\btrams\b|streetcar|\bcable\b(?=\s*(?:car|line|railway))|"
    r"light rail line 15"
)
DIRECTIONAL = re.compile(r"(=>|→|←|-->|->|–|—|\bto\b|\bdirection\b|\bbound\b|\bvia\b)")
SNAP_STOP = 260.0
MERGE_STATION = 150.0
EXIT_NEAR = 240.0
# entrance features that are not exits (plain station entrances without a letter)
EXIT_LIKE = re.compile(
    r"(?i)^(?:exits?|exit [a-z0-9]|ausgang|sortie|salida|uscita|utgang|ingang|wejście|выход|выход|"
    r"出口|出入口|вход|[a-z]{0,2}\d{0,2}[a-z]?$)"
)


def slug(s):
    s = unicodedata.normalize("NFKD", s)
    s = "".join(c for c in s if not unicodedata.combining(c))
    return re.sub(r"[^a-z0-9]+", "-", s.lower()).strip("-")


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


def clean_exit_label(tags, station_name):
    ref = (tags.get("ref") or "").strip()
    name = (tags.get("name:en") or "").strip()
    if not name:
        name = latin_tail(tags.get("name")) or ""
    if ref:
        # "Exit A" -> A ; "A" -> A
        m = re.match(r"(?i)^(?:exit|ausgang|sortie|salida|uscita|出口)?\s*[:#]?\s*(.+)$", ref)
        return (m.group(1) if m else ref).strip()
    if not name:
        return ""
    m = re.match(
        r"(?i)^(?:exits?|entrance|ausgang|sortie|salida|uscita|utgang|ingang|wejście|выход|"
        r"出口|出入口|вход)\s*[:#]?\s*(.+)$",
        name,
    )
    if m:
        name = m.group(1).strip()
    if CJK.search(name):
        return ""
    return name


def split_line(name, ref):
    base = (name or "").strip()
    base = re.sub(r"\s*[\(\[]([^\)\]]*)[\)\]]\s*$", "", base).strip()
    m = re.match(r"^(?P<head>[^:：]{1,45}?)\s*[:：]\s*(?P<tail>.+)$", base)
    if m and DIRECTIONAL.search(m.group("tail")):
        head = m.group("head").strip()
        if len(head.split()) <= 3:
            base = head
        else:
            base = DIRECTIONAL.split(m.group("tail"))[0].strip()
    # "M1 Kivenlahti–Vuosaari" -> "M1"; "Cityringen" stays
    m2 = re.match(r"^(?P<ref>[A-Z]{1,3}\d{0,2}[A-Z]?)\s+[-–—]?\s*(?P<rest>[A-Z][\w'’\-]+.*)$", base)
    if m2 and DIRECTIONAL.search(m2.group("rest") + "–"):
        base = m2.group("ref")
    if not base:
        base = ref or ""
    base = base.strip(" -–—:,")
    base = re.sub(r"(?i)^(?:subway|metro|underground|u-bahn|métro|metropolitana|t-bane)\s+", "", base).strip()
    if re.fullmatch(r"\d{1,3}[A-Za-z]?", base):
        base = f"Line {base}"
    if base.startswith("Cityringen"):
        base = "Cityringen (M3)"
    return base


def cjk_line(s):
    """'地铁 10号线' / '上海轨道交通2号线' / '2号线' -> 'Line 10'."""
    if not s or not CJK.search(s):
        return s
    m = re.search(r"(\d{1,3})\s*号\s*线", s)
    if m:
        return f"Line {m.group(1)}"
    m = re.search(r"(?i)\bline\s*(\d{1,3})\b", s)
    if m:
        return f"Line {m.group(1)}"
    return ""


def line_name(tags, with_ref=True):
    """Human-readable line label from a route relation."""
    from lineutil import line_label as _lab
    raw = tags.get("name") or ""
    en = tags.get("name:en") or ""
    base = _lab(raw, en)
    if not base:
        base = _lab(en, "")
    if not base:
        base = (tags.get("ref") or "").strip()
    return base


def route_line(tags):
    """Base line name used to de-duplicate the two directions of a route."""
    if tags.get("route") == "train":
        key = (tags.get("ref") or "").strip()
        if key and re.fullmatch(r"[A-Z]{1,3}\d{0,3}[A-Z]?", key):
            n = (tags.get("name:en") or "").strip() or (tags.get("name") or "").strip()
            short = split_line(n, key)
            if short and re.fullmatch(r"(?i)[A-Za-z]{1,3}\d{0,3}", short):
                return f"{key} ({short})"
            return key
    return line_name(tags, with_ref=False)


FOREIGN = re.compile(r"[\u0600-\u06ff\u0590-\u05ff\u0400-\u04ff\u0e00-\u0e7f\u0900-\u097f]")


def station_name(tags):
    for k in ("name:en", "name:en-GB", "int_name", "official_name:en", "name:latin", "alt_name:en"):
        v = tags.get(k)
        if v and not CJK.search(v):
            return v.strip()
    v = latin_tail(tags.get("name"))
    if v and not FOREIGN.search(v):
        return v
    # non-Latin scripts with no English tag: take another Latin-script name if present
    for k in ("name:fr", "name:es", "name:de", "name:it", "name:pt", "name:ja_rm", "name:ko-Latn"):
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


def build_area_query(area_id):
    return f"""[out:json][timeout:280];
area({area_id})->.a;
(
  node["railway"="station"]["station"~"^(subway|light_rail)$"](area.a);
  node["railway"="station"]["subway"="yes"](area.a);
  node["public_transport"="station"]["subway"="yes"](area.a);
  node["railway"="subway_entrance"](area.a);
);
out body qt;
relation["route"~"^(subway|light_rail|monorail|train)$"](area.a)->.r;
.r out body;
node(r.r);
out skel qt;
way(r.r);
out center qt;
"""


def build_query(bbox):
    s, w, n, e = bbox
    bb = f"{s},{w},{n},{e}"
    metroish = (
        r"(?i)metro|subway|underground|u-bahn|metropolit|rapid|\bmtr\b|urban rail|"
        r"s-bahn|overground|\brer\b|s-tog|circumvesuviana|tren urbano"
    )
    return f"""[out:json][timeout:280];
(
  node["railway"="station"]["station"~"^(subway|light_rail|monorail)$"]({bb});
  node["railway"="station"]["subway"="yes"]({bb});
  node["public_transport"="station"]["subway"="yes"]({bb});
  node["station"~"^(subway|light_rail|monorail)$"]({bb});
  node["railway"="subway_entrance"]({bb});
);
out body qt;
relation["route"~"^(subway|light_rail|monorail|tram|train)$"]({bb})->.r;
.r out body;
node(r.r);
out skel qt;
way(r.r);
out center qt;
"""


def natural_key(s):
    return [int(t) if t.isdigit() else t.lower() for t in re.split(r"(\d+)", s)]


def extract(country, city, bbox, area_id=None):
    try:
        if area_id:
            res = ovp.overpass(build_area_query(area_id), timeout=ovp.HARD_TIMEOUT)
        else:
            res = ovp.overpass(build_query(bbox), timeout=ovp.HARD_TIMEOUT)
    except Exception as e:  # noqa: BLE001
        if area_id:
            print(f"  area query failed for {city}, falling back to bbox ({e})", flush=True)
            res = ovp.overpass(build_query(bbox), timeout=ovp.HARD_TIMEOUT)
        else:
            raise
    els = res["elements"]

    raw, ents, rels = [], [], []
    node_coords, way_center = {}, {}
    for el in els:
        t = el.get("tags", {})
        if el["type"] == "relation":
            rels.append(el)
            continue
        if el["type"] == "node":
            if el.get("lat") is not None:
                node_coords[el["id"]] = (el["lat"], el["lon"])
            rw = t.get("railway")
            if rw == "subway_entrance":
                lab = clean_exit_label(t, "")
                if el.get("lat") is not None and lab:
                    ents.append([el["lat"], el["lon"], lab, t.get("name:en") or t.get("name") or ""])
                continue
            ok = (rw == "station" and (t.get("station") in ("subway", "light_rail", "monorail")
                                       or t.get("subway") == "yes")) or (
                t.get("public_transport") == "station" and t.get("subway") == "yes"
            ) or (t.get("station") in ("subway", "light_rail", "monorail")) or (
                t.get("public_transport") in ("stop", "platform")
                and t.get("station") in ("subway", "light_rail", "monorail")
            ) or (rw == "station" and t.get("train") == "yes" and "Metro" in (t.get("name") or "")) or (
                t.get("public_transport") == "stop" and "Metro" in (t.get("name") or "")
            )
            if not ok or el.get("lat") is None:
                continue
            nm = station_name(t)
            if not nm:
                continue
            raw.append({"name": nm, "lat": el["lat"], "lon": el["lon"]})
        elif el["type"] == "way":
            c = el.get("center") or {}
            if c.get("lat") is not None:
                way_center[el["id"]] = (c["lat"], c["lon"])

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
            if len(st["name"]) > len(hit["name"]):
                pass
        else:
            clusters.append({"name": st["name"], "pts": [(st["lat"], st["lon"])],
                             "center": (st["lat"], st["lon"]), "lines": set()})

    routes = {}
    for rel in rels:
        t = rel.get("tags", {})
        if t.get("route") not in ("subway", "light_rail", "monorail", "tram", "train"):
            continue
        if t.get("route") == "tram" and not re.search(
            r"(?i)astram|light rail|metro|rapid|new transit|新交通",
            " ".join([t.get("name", ""), t.get("name:en", ""), t.get("network", ""), t.get("operator", "")]),
        ):
            continue
        key = route_line(t)
        label = line_name(t, with_ref=True)
        if not key or not label or EXCLUDE_ROUTE.search(label + " " + key):
            continue
        if t.get("route") == "train" and not re.search(
            r"(?i)metro|subway|underground|u-bahn|metropolit|rapid|\bmtr\b|urban rail|s-bahn|"
            r"\brer\b|overground|circumvesuviana|tren urbano|s-tog",
            " ".join([t.get("network", ""), t.get("operator", ""), label, key]),
        ):
            continue
        r = routes.setdefault(key.lower(), {"name": key, "labels": {}, "pts": []})
        c = r["labels"].get(label, 0) + 1
        r["labels"][label] = c
        for m in rel.get("members", []):
            if m["type"] == "node":
                c2 = node_coords.get(m["ref"])
                if c2:
                    r["pts"].append(c2)
            elif m["type"] == "way":
                c2 = way_center.get(m["ref"])
                if c2:
                    r["pts"].append(c2)

    for r in routes.values():
        r["name"] = max(r["labels"].items(), key=lambda kv: (kv[1], len(kv[0])))[0]
    routes = [r for r in routes.values() if r["pts"]]

    for c in clusters:
        cands = []
        for r in routes:
            d = min(haversine(c["center"], p) for p in r["pts"])
            if d <= SNAP_STOP:
                cands.append((d, r["name"]))
        if cands:
            best = min(d for d, _ in cands)
            c["lines"] = {n for d, n in cands if d <= best + 70}

    # station names to filter exits that merely repeat the station name
    for lat, lon, lab, ename in ents:
        ds = sorted((haversine((lat, lon), c["center"]), i) for i, c in enumerate(clusters))
        if not ds or ds[0][0] > EXIT_NEAR:
            continue
        best = ds[0][0]
        for d, i in ds:
            if d <= min(best + 60, EXIT_NEAR):
                cname = clusters[i]["name"].lower()
                cand = lab
                if ename and ename.lower() == cname:
                    cand = lab if lab and lab.lower() != cname else ""
                if cand and cand.lower() in cname:
                    continue
                if cand:
                    clusters[i].setdefault("exits", set()).add(cand)

    # drop orphan line-labels that only one station carries while a sibling name covers it
    freq = {}
    for c in clusters:
        for l in c["lines"]:
            freq[l] = freq.get(l, 0) + 1
    names = sorted(freq, key=lambda n: -freq[n])
    canon = {}
    for n in names:
        toks = n.lower().split()
        target = None
        for m in names:
            if m == n:
                continue
            mt = m.lower().split()
            if len(mt) > len(toks) and mt[-len(toks):] == toks and freq[m] >= freq[n]:
                target = m
                break
            if toks and mt and toks[-1] == mt[-1] and freq[m] >= 2 * freq[n] and len(toks) == 1 and len(mt) <= 2:
                target = m
                break
        canon[n] = canon.get(target, target) if target else n
    for c in clusters:
        c["lines"] = {canon.get(l, l) for l in c["lines"]}

    out = []
    for c in clusters:
        out.append({
            "name": c["name"],
            "lines": sorted(c["lines"], key=natural_key),
            "exits": sorted(c.get("exits", set()), key=natural_key),
        })

    # second pass: merge stations that share a name (separate platform nodes)
    def nkey(n):
        n = n.lower()
        n = re.sub(r"\s*\((?:m|metro|subway|u|s)\)\s*$", "", n)
        n = re.sub(r"\s+(?:station|stn|asema|bahnhof|gare|estación|stazione)\b", "", n)
        return n.strip()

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
            merged[k] = {"name": s["name"], "lines": list(s["lines"]), "exits": list(s["exits"])}
    out = list(merged.values())

    # a "line" that is really another station's name is a bad tag
    station_keys = {nkey(s["name"]) for s in out}
    for s in out:
        s["lines"] = [l for l in s["lines"] if nkey(l) not in station_keys]

    out.sort(key=lambda s: (natural_key(s["name"]), s["lines"]))

    return {
        "country": country,
        "city": city,
        "bbox": bbox,
        "stations": out,
        "stats": {
            "stations": len(out),
            "stations_with_exits": sum(1 for s in out if s["exits"]),
            "exits": sum(len(s["exits"]) for s in out),
            "lines": len({l for s in out for l in s["lines"]}),
            "routes": len(routes),
            "entrance_candidates": len(ents),
        },
    }


def main(argv):
    force = "--force" in argv
    args = [a for a in argv if not a.startswith("-")]
    if not args or args[0] == "all":
        todo = CITIES
    else:
        want = {a.lower() for a in args}
        todo = [c for c in CITIES if c[1].lower() in want]
        if not todo:
            print("no matching city")
            return
    areas = {}
    apath = os.path.join(HERE, "areas.json")
    if os.path.exists(apath):
        areas = json.load(open(apath))
    for country, city, bbox in todo:
        area = None
        bbox2 = bbox_fn(country, city, bbox, area)
        path = os.path.join(DATA, slug(f"{country}-{city}") + ".json")
        if not force and os.path.exists(path) and os.path.getsize(path) > 200:
            print(f"skip {city}", flush=True)
            continue
        t0 = time.time()
        try:
            data = extract(country, city, bbox2, area)
        except Exception as e:  # noqa: BLE001
            print(f"FAIL {city}: {e}", flush=True)
            continue
        # never replace a good city file with an empty result
        if not data["stations"] and os.path.exists(path):
            old = json.load(open(path, encoding="utf-8"))
            if old.get("stations"):
                print(f"KEEP {city}: query returned no stations, existing file retained", flush=True)
                continue
        with open(path, "w") as f:
            json.dump(data, f, ensure_ascii=False, indent=1)
        s = data["stats"]
        print(
            f'{city}: {s["stations"]} st, {s["stations_with_exits"]} w/exits, {s["exits"]} exits, '
            f'{s["lines"]} lines, {s["routes"]} routes ({time.time() - t0:.0f}s)',
            flush=True,
        )
        time.sleep(1)


def bbox_fn(country, city, bbox, area_id):
    return bbox


if __name__ == "__main__":
    main(sys.argv[1:])