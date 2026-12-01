"""Unattended city-by-city pipeline with retry, resume and validation.

Runs the whole queue itself and never asks for a nudge:

    python3 runner.py            # work through every pending city, looping until done
    python3 runner.py --only "Hong Kong" "Tokyo"
    python3 runner.py --retry-failed

Per city, in order:
  1. area-scoped route-membership extraction (extract_stops)
  2. if that fails -> bbox fallback, marked scope=bbox
  3. validate: >= 2 stations, >= 1 line, and (when a reference count exists) within
     tolerance of the official station count
  4. write data/<country>-<city>.json, record the outcome in state.json
Failures are parked with an attempt counter and retried on later passes; a city is
abandoned only after MAX_ATTEMPTS, and abandonment is recorded with the reason.
"""
import argparse
import fcntl
import glob
import json
import os
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import extract_stops  # noqa: E402
import ovp  # noqa: E402
from cities import CITIES  # noqa: E402

DATA = os.path.join(HERE, "data")
STATE = os.path.join(HERE, "state.json")
AREAS = os.path.join(HERE, "areas.json")
REFS_PATH = os.path.join(HERE, "refs.json")
REFS = {}   # loaded in main()
MAX_ATTEMPTS = 4
TOLERANCE = 0.35   # |extracted - official| / official
LOCK = os.path.join(HERE, ".runner.lock")
_LOCK_FH = None    # keep the fd open for the life of the process


def acquire_lock():
    """Take the single-writer lock. Returns (ok, holder_pid).

    state.json is held in memory and rewritten whole via os.replace(), so two
    runners on the same queue silently clobber each other's results. Only one
    runner may write at a time; a second invocation reports and exits.
    """
    global _LOCK_FH
    fh = open(LOCK, "a+")
    try:
        fcntl.flock(fh, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        fh.seek(0)
        holder = fh.read().strip() or "unknown"
        fh.close()
        return False, holder
    fh.seek(0)
    fh.truncate()
    fh.write(str(os.getpid()))
    fh.flush()
    _LOCK_FH = fh
    return True, str(os.getpid())


def other_runner_pids():
    """PIDs of any other live `runner.py` on this queue (legacy, unlocked ones too)."""
    found = []
    for entry in os.listdir("/proc"):
        if not entry.isdigit() or int(entry) == os.getpid():
            continue
        try:
            with open(f"/proc/{entry}/cmdline", "rb") as fh:
                argv = fh.read().split(b"\0")
        except OSError:
            continue
        if any(a.endswith(b"runner.py") for a in argv) and b"metro-exits" in _cwd_of(entry):
            found.append(int(entry))
    return found


def _cwd_of(pid):
    try:
        return os.readlink(f"/proc/{pid}/cwd").encode()
    except OSError:
        return b""


def slug(s):
    import re
    import unicodedata
    s = unicodedata.normalize("NFKD", s).lower()
    s = "".join(c for c in s if not unicodedata.combining(c))
    return re.sub(r"[^a-z0-9]+", "-", s).strip("-")


def load(path, default):
    if os.path.exists(path):
        try:
            return json.load(open(path, encoding="utf-8"))
        except Exception:  # noqa: BLE001
            return default
    return default


def save(path, obj):
    tmp = path + ".tmp"
    json.dump(obj, open(tmp, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    os.replace(tmp, path)


def validate(stats, city):
    """Return (ok, reason)."""
    if stats["stations"] < 2:
        return False, f'only {stats["stations"]} stations'
    if stats["lines"] < 1:
        return False, "no lines resolved"
    # A large network with zero exits is a failed entrance query, not a real result.
    # OSM may genuinely lack exits for a small system, so only large networks fail here.
    if stats.get("exits", 0) == 0 and stats["stations"] >= 40:
        return False, f'{stats["stations"]} stations but 0 exits (entrance query failed)'
    blank = 1.0 - (stats.get("stations_with_line", 0) / max(stats["stations"], 1))
    if blank > 0.5:
        return False, f"{blank:.0%} of stations unmapped to a line"
    ref = REFS.get(city)
    if not stats.get("exits_known", True):
        return False, "entrance query failed; exits unknown"
    if ref is None:
        return True, "ok (no reference)"
    # A reference is either a point value or [low, high] where published sources disagree.
    if isinstance(ref, (list, tuple)):
        low, high = ref
        if low <= stats["stations"] <= high:
            return True, f'ok ({stats["stations"]} in {low}-{high})'
        return False, f'{stats["stations"]} stations outside official range {low}-{high}'
    if ref > 5:
        diff = (stats["stations"] - ref) / ref
        # Over-counting is a structural bug (whole foreign route pulled in via an
        # unclipped relation member fetch), so it fails earlier than a short count,
        # which is usually just an unreferenced extension or a boundary mismatch.
        if diff > 0.25:
            return False, f'{stats["stations"]} stations vs official {ref} ({diff:.0%} over — foreign route members?)'
        if diff < -TOLERANCE:
            return False, f'{stats["stations"]} stations vs official {ref} ({-diff:.0%} short)'
    return True, "ok"


def run_city(country, city, bbox, area_id, attempts):
    notes = []
    if area_id:
        try:
            d = extract_stops.extract(country, city, area_id=area_id)
            d["stats"]["stations_with_line"] = sum(1 for s in d["stations"] if s["lines"])
            ok, why = validate(d["stats"], city)
            notes.append(f"area: {d['stats']['stations']}st/{d['stats']['lines']}ln {why}")
            if ok:
                return d, notes
        except Exception as e:  # noqa: BLE001
            notes.append(f"area failed: {type(e).__name__}")
    try:
        d = extract_stops.extract(country, city, area_id=None, bbox=bbox)
        d["stats"]["stations_with_line"] = sum(1 for s in d["stations"] if s["lines"])
        ok, why = validate(d["stats"], city)
        notes.append(f"bbox: {d['stats']['stations']}st/{d['stats']['lines']}ln {why}")
        if ok:
            return d, notes
    except Exception as e:  # noqa: BLE001
        notes.append(f"bbox failed: {type(e).__name__}")
    return None, notes


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--only", nargs="*")
    ap.add_argument("--retry-failed", action="store_true",
                    help="re-open cities whose last attempt failed (never redoes verified cities)")
    ap.add_argument("--redo", action="store_true",
                    help="re-extract even cities already verified")
    ap.add_argument("--passes", type=int, default=6)
    args = ap.parse_args()

    locked, holder = acquire_lock()
    others = [p for p in other_runner_pids() if int(holder) != p] if locked else []
    if not locked or others:
        live = others or ([int(holder)] if holder.isdigit() else [])
        print(f"another runner is already working this queue (pid "
              f"{', '.join(map(str, live)) or holder}); not starting a second writer",
              flush=True)
        return 0

    global REFS
    REFS = load(REFS_PATH, {})
    areas = load(AREAS, {})
    state = load(STATE, {})

    if args.only:
        queue = [c for c in CITIES if c[1] in args.only]
    else:
        queue = []
        for country, city, bbox in CITIES:
            st = state.get(f"{country}|{city}", {})
            if st.get("status") == "abandoned":
                continue
            # An ok city is done and stays done. --retry-failed only re-opens cities
            # that failed; --redo re-extracts verified ones on purpose.
            if st.get("status") == "ok" and not args.redo:
                path = os.path.join(DATA, slug(f"{country}-{city}") + ".json")
                if os.path.exists(path):
                    continue
            queue.append((country, city, bbox))

    print(f"queue: {len(queue)} cities", flush=True)
    for p in range(args.passes):
        if not queue:
            break
        print(f"\n===== pass {p + 1}: {len(queue)} cities", flush=True)
        pending = []
        for country, city, bbox in queue:
            key = f"{country}|{city}"
            st = state.get(key, {"attempts": 0})
            path_existing = os.path.join(DATA, slug(f"{country}-{city}") + ".json")
            if st.get("status") == "ok" and os.path.exists(path_existing) and not args.redo:
                continue
            area = (areas.get(key) or {}).get("area_id")
            # refs.json is edited between runs; reload per city so a long pass does
            # not validate later cities against references that have since changed.
            REFS = load(REFS_PATH, {})
            t0 = time.time()
            d, notes = run_city(country, city, bbox, area, st["attempts"])
            if d and st.get("status") == "ok" and os.path.exists(path_existing) and \
                    st.get("stats", {}).get("stations") == d["stats"]["stations"]:
                continue
            st["attempts"] = st.get("attempts", 0) + 1
            st["last_notes"] = notes
            st["seconds"] = round(time.time() - t0)
            if d:
                path = os.path.join(DATA, slug(f"{country}-{city}") + ".json")
                # Never clobber an official GTFS result with an OSM one. GTFS is the
                # higher-trust source; OSM only fills cities GTFS did not accept.
                prior = {}
                if os.path.exists(path):
                    try:
                        prior = json.load(open(path, encoding="utf-8"))
                    except Exception:  # noqa: BLE001
                        prior = {}
                if prior.get("scope") == "gtfs":
                    st["status"] = "ok"
                    st["stats"] = {
                        "stations": prior["stats"]["stations"],
                        "stations_with_line": prior["stats"]["stations"],
                        "exits": prior["stats"]["exits"],
                        "lines": prior["stats"]["lines"],
                    }
                    st["scope"] = "gtfs"
                    st["kept"] = "gtfs result retained; OSM not written"
                    state[key] = st
                    save(STATE, state)
                    print(f'{city:16} KEPT gtfs result (OSM discarded)', flush=True)
                    continue
                save(path, d)
                st["status"] = "ok"
                st["stats"] = {k: d["stats"][k] for k in
                               ("stations", "stations_with_line", "exits", "lines")}
                st["scope"] = d["scope"]
                print(f'{city:18} OK  {d["stats"]["stations"]:4}st '
                      f'{d["stats"]["lines"]:3}ln {d["stats"]["exits"]:5}ex '
                      f'[{d["scope"]}] {st["seconds"]}s', flush=True)
            else:
                st["status"] = "failed"
                print(f'{city:18} --  {notes} ({st["seconds"]}s)', flush=True)
                if st["attempts"] < MAX_ATTEMPTS:
                    pending.append((country, city, bbox))
                else:
                    st["status"] = "abandoned"
                    print(f"{city:18} abandoned after {st['attempts']} attempts", flush=True)
            state[key] = st
            save(STATE, state)
            time.sleep(1)
        queue = pending

    ok = sum(1 for v in state.values() if v.get("status") == "ok")
    bad = sum(1 for v in state.values() if v.get("status") == "abandoned")
    print(f"\ndone: {ok} ok, {bad} abandoned, {len(queue)} still pending", flush=True)


if __name__ == "__main__":
    main()