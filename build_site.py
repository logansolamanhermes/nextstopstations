"""Build the Next Stop Stations static site for GitHub Pages.

Reads data/<country>-<city>.json (one per city) and writes:
  docs/index.html            self-contained explorer (data inlined)
  docs/data.json             the same payload for programmatic use
  data/metro_stations_exits.csv   flat Country,City,Line,Station,Exit
  data/coverage.csv               per-city completeness

Nothing is invented: every row comes from the OSM extraction in data/.
"""
import csv
import glob
import json
import re
from pathlib import Path

HERE = Path(__file__).resolve().parent
DATA = HERE / "data"
DOCS = HERE / "docs"
DOCS.mkdir(exist_ok=True)


def nat(s):
    return [int(t) if t.isdigit() else (t or "").lower() for t in re.split(r"(\d+)", s or "")]


def load():
    cities = []
    for p in sorted(glob.glob(str(DATA / "*.json"))):
        if Path(p).name.startswith("_"):
            continue
        d = json.load(open(p, encoding="utf-8"))
        if d.get("stations"):
            cities.append(d)
    cities.sort(key=lambda d: (nat(d["country"]), nat(d["city"])))
    return cities


def build_payload(cities):
    tree = {}
    n_st = n_ex = n_wex = 0
    for d in cities:
        stations = []
        for st in d["stations"]:
            row = [st["name"], st["lines"]]
            if st["exits"]:
                row.append(st["exits"])
            stations.append(row)
        n_st += len(stations)
        n_ex += sum(len(st["exits"]) for st in d["stations"])
        n_wex += sum(1 for st in d["stations"] if st["exits"])
        tree.setdefault(d["country"], []).append({
            "c": d["city"],
            "n": {"s": len(stations),
                  "w": sum(1 for st in d["stations"] if st["exits"]),
                  "e": sum(len(st["exits"]) for st in d["stations"])},
            "l": sorted({l for st in d["stations"] for l in st["lines"]}, key=nat),
            "s": stations,
        })
    countries = [{"c": k, "cities": sorted(v, key=lambda c: nat(c["c"]))}
                 for k, v in sorted(tree.items(), key=lambda kv: nat(kv[0]))]
    return {
        "v": "1.0.0",
        "counts": {
            "countries": len(countries),
            "cities": len(cities),
            "stations": n_st,
            "stations_with_exits": n_wex,
            "exits": n_ex,
            "line_entries": sum(len(c["l"]) for t in countries for c in t["cities"]),
        },
        "countries": countries,
    }


def write_csvs(cities):
    rows, cov = [], []
    for d in cities:
        n = 0
        for st in d["stations"]:
            for line in (st["lines"] or [""]):
                for ex in (st["exits"] or [""]):
                    rows.append([d["country"], d["city"], line, st["name"], ex])
                    n += 1
        cov.append([d["country"], d["city"], d["stats"]["stations"],
                    d["stats"]["stations_with_exits"], d["stats"]["exits"], n])
    rows.sort(key=lambda r: tuple(nat(x) for x in r))
    with open(HERE / "metro_stations_exits.csv", "w", newline="", encoding="utf-8-sig") as f:
        w = csv.writer(f, lineterminator="\n")
        w.writerow(["Country", "City", "Line", "Station", "Exit"])
        w.writerows(rows)
    with open(HERE / "coverage.csv", "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f, lineterminator="\n")
        w.writerow(["Country", "City", "Stations", "StationsWithExits", "Exits", "Rows"])
        w.writerows(sorted(cov, key=lambda r: (nat(r[0]), nat(r[1]))))
    return len(rows)


def main():
    cities = load()
    payload = build_payload(cities)
    # Surface provenance: only cities re-verified against an official station count are
    # marked verified; the rest are flagged in the UI so nobody trusts an unverified row.
    import os as _os
    state = json.load(open(_os.path.join(HERE, "state.json"))) if _os.path.exists(
        _os.path.join(HERE, "state.json")) else {}
    total = len(json.load(open(_os.path.join(HERE, "refs.json")))) if _os.path.exists(
        _os.path.join(HERE, "refs.json")) else 216
    verified = sum(1 for v in state.values() if v.get("status") == "ok")
    payload["status"] = {"verified": verified, "total": total, "complete": verified >= total}
    for co in payload["countries"]:
        for ci in co["cities"]:
            ci["v"] = state.get(f'{co["c"]}|{ci["c"]}', {}).get("status") == "ok"
    ps = json.dumps(payload, ensure_ascii=False, separators=(",", ":"))
    (DOCS / "data.json").write_text(ps, encoding="utf-8")
    tpl = (HERE / "scripts" / "site_template.html").read_text(encoding="utf-8")
    (DOCS / "index.html").write_text(tpl.replace("__DATA__", ps), encoding="utf-8")
    n = write_csvs(cities)
    c = payload["counts"]
    print(f'{c["countries"]} countries, {c["cities"]} cities, {c["stations"]:,} stations, '
          f'{c["exits"]:,} exits, {n:,} csv rows')
    print(f'index.html {(DOCS / "index.html").stat().st_size:,} bytes')


if __name__ == "__main__":
    main()
