"""Overpass client with a wall-clock deadline that actually holds.

The previous version used `urlopen(timeout=T)` plus `thread.join(T)`. Neither is a
wall-clock guarantee:

  * `urlopen`'s timeout applies per socket operation, so a mirror dribbling a byte
    every few seconds resets it indefinitely.
  * `thread.join(T)` returns after T but the handler keeps the socket; measured, a
    request with timeout=5 took 34 s to return.

Fix: run each attempt in a worker thread and let the *caller* own the deadline. When the
deadline passes the attempt is abandoned and the next mirror is tried. Abandoned threads
are daemons, so they cannot hold the process open.
"""
import json
import threading
import time
import urllib.error
import urllib.parse
import urllib.request

UA = {"User-Agent": "nextstopstations/1.0 (OSM extraction; logan@logansolamanhermes.dev)"}
MIRRORS = [
    "https://overpass-api.de/api/interpreter",
    "https://overpass.kumi.systems/api/interpreter",
    "https://maps.mail.ru/osm/tools/overpass/api/interpreter",
    "https://overpass.private.coffee/api/interpreter",
    "https://overpass.osm.ch/api/interpreter",
]

ATTEMPT_DEADLINE = 150    # hard wall-clock seconds for one mirror attempt
TOTAL_BUDGET = 420        # hard wall-clock seconds for a whole overpass() call
HARD_TIMEOUT = ATTEMPT_DEADLINE   # for callers that pass a timeout explicitly
FAILS = {"n": 0}
_state = {"i": 0, "dead_until": {}}


def _attempt(url, query, deadline_s):
    """One HTTP attempt under a wall-clock deadline. Returns (data|None, error|None)."""
    box = {}
    done = threading.Event()

    def work():
        try:
            req = urllib.request.Request(
                url, data=urllib.parse.urlencode({"data": query}).encode(), headers=UA
            )
            with urllib.request.urlopen(req, timeout=deadline_s) as r:
                box["data"] = json.loads(r.read().decode())
        except Exception as e:  # noqa: BLE001
            box["err"] = e
        finally:
            done.set()

    th = threading.Thread(target=work, daemon=True)
    t0 = time.time()
    th.start()
    if not done.wait(deadline_s):
        return None, TimeoutError(
            f"{url} exceeded {deadline_s:.0f}s wall clock (ran {time.time() - t0:.0f}s)")
    if "err" in box:
        return None, box["err"]
    return box.get("data"), None


def overpass(query, attempts=None, timeout=None, allow_empty=False):
    """Run a query with mirror failover under a total wall-clock budget.

    A stale replica can answer HTTP 200 with an empty element list, which is
    indistinguishable from "this area has no such objects". Unless the caller says
    an empty answer is legitimate (`allow_empty=True`), that counts as a failure and
    the next mirror is tried.
    """
    attempts = attempts or len(MIRRORS) * 2
    per_attempt = min(timeout or ATTEMPT_DEADLINE, ATTEMPT_DEADLINE)
    start = time.time()
    last = "no attempt made"

    for n in range(attempts):
        elapsed = time.time() - start
        if elapsed > TOTAL_BUDGET:
            raise RuntimeError(
                f"overpass total budget {TOTAL_BUDGET}s exhausted; last: {last}")

        now = time.time()
        live = [u for u in MIRRORS if _state["dead_until"].get(u, 0) <= now]
        if not live:
            time.sleep(5)
            live = [u for u in MIRRORS if _state["dead_until"].get(u, 0) <= now] or MIRRORS[:1]

        url = live[_state["i"] % len(live)]
        _state["i"] += 1
        budget_left = TOTAL_BUDGET - (time.time() - start)
        this_deadline = max(10.0, min(per_attempt, budget_left))

        data, err = _attempt(url, query, this_deadline)
        if err is not None:
            last = f"{url} {type(err).__name__}"
            _state["dead_until"][url] = time.time() + (
                10 if isinstance(err, TimeoutError) else 5)
            continue

        if not allow_empty and not data.get("elements") and "remark" not in data:
            last = f"{url} empty 200 (stale replica)"
            _state["dead_until"][url] = time.time() + 10
            continue

        FAILS["n"] = 0
        return data

    raise RuntimeError(f"overpass failed after {attempts} attempts: {last}")