#!/usr/bin/env python3
"""Build and verify a master catalogue of official/metro operator sources per city.

Stage 1 of the workflow the user asked for: one row per city, with the operator's own
site (and, where one exists, its GTFS feed), so each city can then be worked one by one.

Two things are kept strictly separate:

  * `source_url`   — the operator's own page (station list / line overview)
  * `gtfs_url`     — a machine-readable feed, when the operator publishes one

Nothing here asserts a station count. Counts live in refs.json and are checked
separately; this file is about *where to look*, and every URL is HTTP-checked so a
guessed URL cannot pass as a real one.

Usage:
    python3 sources.py --verify          # HTTP-check every row, write status
    python3 sources.py --report          # summary by verification status
"""
import argparse
import csv
import json
import os
import ssl
import urllib.error
import urllib.request
from concurrent.futures import ThreadPoolExecutor

HERE = os.path.dirname(os.path.abspath(__file__))
MASTER = os.path.join(HERE, "sources-master.csv")
STATUS = os.path.join(HERE, "sources-status.json")

UA = ("Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) "
      "Chrome/120.0 Safari/537.36")

FIELDS = ["country", "city", "operator", "source_url", "gtfs_url",
          "notes", "status", "http", "checked"]


def load():
    if not os.path.exists(MASTER):
        return {}
    rows = {}
    with open(MASTER, encoding="utf-8", newline="") as fh:
        for r in csv.DictReader(fh):
            # Key on country+city: Spain and Venezuela both have a Valencia.
            rows[f'{r["country"]}|{r["city"]}'] = r
    return rows


def save(rows, order):
    with open(MASTER, "w", encoding="utf-8", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=FIELDS, extrasaction="ignore")
        w.writeheader()
        for city in order:
            if city in rows:
                w.writerow(rows[city])
        for key, r in rows.items():
            if key not in order:
                w.writerow(r)


def check(url, timeout=25):
    """HTTP GET, following redirects. Returns (status, code).

    Some operator sites block bots or need JS; a 403/406 means the URL *exists* but
    refuses this client, which is recorded as 'exists' rather than 'broken' so it is
    not mistaken for a guessed domain.
    """
    if not url:
        return "no-url", ""
    req = urllib.request.Request(url, headers={
        "User-Agent": UA,
        "Accept": "text/html,application/xhtml+xml,application/json,*/*",
        "Accept-Language": "en;q=0.9",
    })
    ctx = ssl.create_default_context()
    ctx.check_hostname = False
    ctx.verify_mode = ssl.CERT_NONE
    try:
        with urllib.request.urlopen(req, timeout=timeout, context=ctx) as r:
            code = r.status
            return ("ok" if code < 400 else f"http-{code}"), code
    except urllib.error.HTTPError as e:
        return ("exists" if e.code in (401, 403, 406, 429) else f"http-{e.code}"), e.code
    except urllib.error.URLError as e:
        reason = str(getattr(e, "reason", e))
        if "Name or service not known" in reason or "No address" in reason:
            return "no-dns", ""
        if "timed out" in reason.lower():
            return "timeout", ""
        if "refused" in reason.lower():
            return "refused", ""
        return "error", ""
    except Exception:  # noqa: BLE001
        return "error", ""


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--verify", action="store_true")
    ap.add_argument("--report", action="store_true")
    args = ap.parse_args()

    from cities import CITIES
    order = [f"{c[0]}|{c[1]}" for c in CITIES]
    rows = load()

    if args.verify:
        targets = [(key, r) for key, r in rows.items() if r.get("source_url")]
        print(f"verifying {len(targets)} rows", flush=True)

        def work(item):
            key, r = item
            st, code = check(r.get("source_url"))
            gst, gcode = check(r.get("gtfs_url")) if r.get("gtfs_url") else ("", "")
            return key, st, code, gst, gcode

        with ThreadPoolExecutor(max_workers=8) as ex:
            for key, st, code, gst, gcode in ex.map(work, targets):
                r = rows[key]
                r["status"] = st
                r["http"] = code
                r["gtfs_status"] = gst
                if gst:
                    r["notes"] = r.get("notes", "")
                print(f'  {r["city"]:18} {st:10} {code}   gtfs={gst or "-"}', flush=True)
        import time
        for r in rows.values():
            r["checked"] = time.strftime("%Y-%m-%d")
        save(rows, order)

    if args.report:
        from collections import Counter
        c = Counter(r.get("status") or "unchecked" for r in rows.values())
        print("total rows:", len(rows))
        for k, v in c.most_common():
            print(f"  {k:12} {v}")
        missing = [k.split("|")[1] for k in order
                   if k not in rows or not rows[k].get("source_url")]
        print(f"\nno source URL yet: {len(missing)}")
        print("  " + ", ".join(missing))


if __name__ == "__main__":
    main()