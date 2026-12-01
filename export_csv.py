"""Export one CSV per city, in exactly the requested five columns.

    Country, City, Line, Station, Exit

One row per exit. A station that has no exit data still gets one row with an empty Exit,
so the station is never lost. Provenance (which source supplied stations and which
supplied exits) goes to a separate manifest, keeping the city CSVs in the exact shape
requested.
"""
import csv
import glob
import json
import os
import re
import unicodedata

HERE = os.path.dirname(os.path.abspath(__file__))
DATA = os.path.join(HERE, "data")
OUT = os.path.join(HERE, "csv")
HEADER = ["Country", "City", "Line", "Station", "Exit"]


def slug(s):
    s = unicodedata.normalize("NFKD", s).lower()
    s = "".join(c for c in s if not unicodedata.combining(c))
    return re.sub(r"[^a-z0-9]+", "-", s).strip("-")


def natural(s):
    """Sort Line 2 before Line 10."""
    return [int(t) if t.isdigit() else t.lower() for t in re.split(r"(\d+)", s or "")]


def rows_for(city_rec):
    country = city_rec.get("country", "")
    city = city_rec.get("city", "")
    out = []
    stations = sorted(city_rec.get("stations", []), key=lambda s: natural(s["name"]))
    for st in stations:
        lines = [l for l in (st.get("lines") or []) if l] or [""]
        exits = [e for e in (st.get("exits") or []) if e]
        if exits:
            for line in lines:
                for ex in exits:
                    out.append([country, city, line, st["name"], ex])
        else:
            for line in lines:
                out.append([country, city, line, st["name"], ""])
    return out


def main():
    os.makedirs(OUT, exist_ok=True)
    manifest = []
    total = 0
    for path in sorted(glob.glob(os.path.join(DATA, "*.json"))):
        try:
            rec = json.load(open(path, encoding="utf-8"))
        except Exception:  # noqa: BLE001
            continue
        if not rec.get("stations"):
            continue
        country, city = rec.get("country", ""), rec.get("city", "")
        if not country or not city:
            continue
        rows = rows_for(rec)
        if not rows:
            continue
        name = f"{slug(country)}-{slug(city)}.csv"
        with open(os.path.join(OUT, name), "w", encoding="utf-8", newline="") as fh:
            w = csv.writer(fh)
            w.writerow(HEADER)
            w.writerows(rows)
        total += len(rows)
        prov = rec.get("provenance", {})
        manifest.append({
            "country": country, "city": city, "file": name,
            "rows": len(rows),
            "stations": rec["stats"]["stations"],
            "stations_with_exits": rec["stats"].get("stations_with_exits", 0),
            "exits": rec["stats"]["exits"],
            "lines": rec["stats"]["lines"],
            "station_source": prov.get("station_source", rec.get("scope", "")),
            "exit_source": prov.get("exit_source", ""),
            "official_stations": rec.get("official_stations", ""),
            "gate_note": rec.get("gate_note", ""),
        })

    with open(os.path.join(HERE, "csv-manifest.csv"), "w", encoding="utf-8", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=list(manifest[0].keys()))
        w.writeheader()
        w.writerows(manifest)

    print(f"{len(manifest)} city CSVs, {total} rows total")
    by_src = {}
    for m in manifest:
        by_src[m["station_source"]] = by_src.get(m["station_source"], 0) + 1
    print("station sources:", by_src)
    no_exits = [m["city"] for m in manifest if m["stations_with_exits"] == 0]
    print(f"cities with no exit data at all: {len(no_exits)}")


if __name__ == "__main__":
    main()