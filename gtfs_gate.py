"""Admission gates for GTFS feeds. Fail = reject the feed, fall back to OSM.

These are hard, structural rules. A city never gets a bespoke fix: if a feed trips a
gate it is rejected whole, with the reason recorded. That is the cost of not building
Vienna-style regex patches.

Gates, in order:

  G1  feed parses and carries stops.txt / routes.txt / stop_times.txt
  G2  it has real metro routes: at least one route with route_type == 1 ONLY.
      Light rail (0), tram, bus (3), commuter rail (2) are never admitted. Vienna's
      feed is rejected here, before any station counting.
  G3  it has station-level hierarchy: location_type == 1 rows must exist.
      A flat feed (every stop type 0) cannot be aggregated reliably, so it is rejected
      rather than guessed at.
  G4  entrances, if present, must resolve to a station via parent_station. Feeds whose
      entrances dangle are still usable for stations but their exits are discarded.
  G5  station count must land within TOLERANCE of the official reference. This is the
      kill switch for structural pollution: Boston at -19% fails, Vienna at +300% fails.
"""
import collections
import csv
import io
import re
import zipfile

TOLERANCE = 0.05          # ±5% on station count, per the agreed rule
MIN_STATIONS = 4


class Rejected(Exception):
    """Raised when a feed must not be used. Message is the recorded reason."""


def _table(zf, name, limit=None):
    with zf.open(name) as fh:
        text = io.TextIOWrapper(fh, encoding="utf-8-sig", errors="replace", newline="")
        reader = csv.DictReader(text)
        if limit is None:
            return list(reader)
        out = []
        for i, row in enumerate(reader):
            if i >= limit:
                break
            out.append(row)
        return out


MAX_UNCOMPRESSED = 400 * 1024 * 1024   # 400 MB; larger feeds OOM-kill the box


def gate_feed(zip_path):
    """Run G1–G4. Returns (info, reject_reason_or_None)."""
    try:
        zf = zipfile.ZipFile(zip_path)
    except Exception as e:  # noqa: BLE001
        return None, f"G1 unreadable zip ({type(e).__name__})"
    try:
        # G0 — refuse feeds too large to parse on this machine. Oslo's is 559 MB packed
        # and Helsinki's stop_times alone approaches the box's RAM; the process is
        # OOM-killed mid-run, which leaves no record. Reject up front instead.
        total = sum(i.file_size for i in zf.infolist())
        if total > MAX_UNCOMPRESSED:
            return None, f"G0 feed too large ({total/1e6:.0f} MB uncompressed)"
        return _gate_open(zf)
    finally:
        zf.close()


def _gate_open(zf):
    """Gates on an open archive."""
    names = set(zf.namelist())
    for required in ("stops.txt", "routes.txt", "stop_times.txt"):
        if required not in names:
            return None, f"G1 missing {required}"

    stops = _table(zf, "stops.txt")
    routes = _table(zf, "routes.txt")
    ltypes = collections.Counter((s.get("location_type") or "0").strip() for s in stops)
    rtypes = collections.Counter((r.get("route_type") or "").strip() for r in routes)

    # G2 — metro only. route_type 1 is metro/subway; nothing else is admitted.
    metro_routes = [r for r in routes if (r.get("route_type") or "").strip() == "1"]
    if not metro_routes:
        return None, f"G2 no route_type=1 metro routes (feed has {dict(rtypes)})"

    # G3 — station hierarchy required.
    n_stations = ltypes.get("1", 0)
    if n_stations == 0:
        return None, f"G3 no location_type=1 station rows (flat feed: {dict(ltypes)})"
    if n_stations < MIN_STATIONS:
        return None, f"G3 only {n_stations} stations"

    # G4 — entrances must resolve; if they dangle, exits are dropped but feed kept.
    entrances = [s for s in stops if (s.get("location_type") or "").strip() == "2"]
    station_ids = {s["stop_id"] for s in stops
                   if (s.get("location_type") or "").strip() == "1"}
    resolved = sum(1 for e in entrances
                   if (e.get("parent_station") or "").strip() in station_ids)

    return {
        "stops": len(stops),
        "routes": len(routes),
        "metro_routes": len(metro_routes),
        "location_types": dict(sorted(ltypes.items())),
        "route_types": dict(sorted(rtypes.items())),
        "stations": n_stations,
        "entrances": len(entrances),
        "entrances_resolved": resolved,
        "exits_usable": resolved > 0 and resolved >= len(entrances) * 0.5,
    }, None


def gate_count(extracted, official):
    """G5 — the station-count kill switch."""
    if not official:
        return f"G5 no official reference for this city"
    lo, hi = (official if isinstance(official, (list, tuple)) else (official, official))
    lo, hi = lo * (1 - TOLERANCE), hi * (1 + TOLERANCE)
    if extracted < lo or extracted > hi:
        return (f"G5 {extracted} stations vs official {official} "
                f"(allowed {lo:.0f}-{hi:.0f})")
    return None