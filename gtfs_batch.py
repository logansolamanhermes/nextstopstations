"""Batch GTFS run with a hard 4-hour box and automatic fallback.

    python3 gtfs_batch.py                # run the whole registry, time-boxed
    python3 gtfs_batch.py --minutes 240

Per city:
  1. gate the feed (gtfs_gate)           -> rejects structurally dirty feeds
  2. ingest                              -> stations, lines, GTFS exits
  3. gate the extracted count vs official (G5, ±5%)
  4. merge with whatever OSM result exists, recording provenance
  5. write data/<country>-<city>.json

Anything that does not pass is left to the OSM runner: this script never patches a
feed, never writes a per-city rule, and never deletes an OSM result because GTFS
happened to fail.
"""
import argparse
import glob
import json
import os
import sys
import time
import traceback

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import gtfs_feeds  # noqa: E402
import gtfs_gate  # noqa: E402
import gtfs_ingest  # noqa: E402
import merge  # noqa: E402
from cities import CITIES  # noqa: E402

DATA = os.path.join(HERE, "data")
RESULT = os.path.join(HERE, "gtfs-results.json")
REFS = os.path.join(HERE, "refs.json")


def slug(s):
    import re
    import unicodedata
    s = unicodedata.normalize("NFKD", s).lower()
    s = "".join(c for c in s if not unicodedata.combining(c))
    return re.sub(r"[^a-z0-9]+", "-", s).strip("-")


def osm_for(country, city):
    p = os.path.join(DATA, slug(f"{country}-{city}") + ".json")
    if not os.path.exists(p):
        return None, None
    try:
        d = json.load(open(p, encoding="utf-8"))
    except Exception:  # noqa: BLE001
        return None, p
    if d.get("scope") == "gtfs":
        return None, p          # already a GTFS result; do not merge into itself
    return d, p


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--minutes", type=int, default=240)
    ap.add_argument("--only", nargs="*")
    args = ap.parse_args()

    refs = json.load(open(REFS, encoding="utf-8")) if os.path.exists(REFS) else {}
    results = json.load(open(RESULT, encoding="utf-8")) if os.path.exists(RESULT) else {}
    by_city = {c[1]: c for c in CITIES}

    queue = [c for c in gtfs_feeds.FEEDS if not args.only or c in args.only]
    print(f"GTFS queue: {len(queue)} cities, box {args.minutes} min", flush=True)
    deadline = time.time() + args.minutes * 60

    for city in queue:
        if time.time() > deadline:
            print("time box reached; stopping (OSM runner takes the rest)", flush=True)
            break
        url, operator = gtfs_feeds.for_city(city)
        if not url:
            continue
        country = by_city.get(city, (None,))[0]
        if not country:
            print(f"{city:16} skip: not in cities.py", flush=True)
            continue
        official = refs.get(city)
        t0 = time.time()
        entry = {"city": city, "operator": operator, "url": url, "at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())}
        try:
            path = gtfs_ingest.fetch(url, operator or slug(city))
        except Exception as e:  # noqa: BLE001
            entry.update(status="fetch-failed", reason=f"{type(e).__name__}")
            results[city] = entry
            print(f'{city:16} FETCH FAIL {type(e).__name__}', flush=True)
            continue

        info, reason = gtfs_gate.gate_feed(path)
        if reason:
            entry.update(status="rejected", reason=reason)
            results[city] = entry
            print(f"{city:16} REJECT {reason}", flush=True)
            continue

        entry.update(status="parsing", gate=info)
        results[city] = entry
        json.dump(results, open(RESULT, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
        try:
            rec = gtfs_ingest.ingest(city, country, url, operator, operator)
        except Exception as e:  # noqa: BLE001
            entry.update(status="parse-failed", reason=f"{type(e).__name__}: {e}")
            results[city] = entry
            print(f"{city:16} PARSE FAIL {type(e).__name__}", flush=True)
            continue

        extracted = rec["stats"]["stations"]
        g5 = gtfs_gate.gate_count(extracted, official)
        if g5:
            entry.update(status="rejected", reason=g5, extracted=extracted, official=official)
            results[city] = entry
            print(f"{city:16} REJECT {g5}", flush=True)
            continue

        osm_rec, _ = osm_for(country, city)
        merged = merge.merge(city, country, rec, osm_rec, official=official,
                             gate_note=f"gtfs ok, {extracted} vs {official}")
        out = os.path.join(DATA, slug(f"{country}-{city}") + ".json")
        json.dump(merged, open(out, "w", encoding="utf-8"), ensure_ascii=False, indent=1)

        entry.update(status="accepted", extracted=extracted, official=official,
                     stats=merged["stats"], provenance=merged["provenance"],
                     seconds=round(time.time() - t0))
        results[city] = entry
        json.dump(results, open(RESULT, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
        p = merged["provenance"]
        print(f'{city:16} ACCEPT {merged["stats"]["stations"]:4}st '
              f'{merged["stats"]["lines"]:3}ln {merged["stats"]["exits"]:5}ex  '
              f'stations={p["station_source"]} exits={p["exit_source"] or "-"}',
              flush=True)

    json.dump(results, open(RESULT, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    ok = [c for c, v in results.items() if v.get("status") == "accepted"]
    bad = {c: v.get("reason") for c, v in results.items() if v.get("status") != "accepted"}
    print(f"\naccepted {len(ok)}: {sorted(ok)}")
    print(f"rejected {len(bad)}")
    for c, r in sorted(bad.items()):
        print(f"   {c:16} {r}")


if __name__ == "__main__":
    main()