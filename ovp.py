"""Overpass client shared by the metro-exit pipeline (with endpoint failover)."""
import json
import time
import urllib.error
import urllib.parse
import urllib.request

UA = {"User-Agent": "hermes-metro-exit-catalogue/1.0 (osm analysis)"}
MIRRORS = [
    "https://overpass-api.de/api/interpreter",
    "https://overpass.kumi.systems/api/interpreter",
    "https://maps.mail.ru/osm/tools/overpass/api/interpreter",
    "https://overpass.private.coffee/api/interpreter",
    "https://overpass.osm.ch/api/interpreter",
]

_state = {"i": 0, "dead_until": {}}
HARD_TIMEOUT = 130  # seconds for a single Overpass call
FAILS = {"n": 0}
MAX_FAILS = 4  # consecutive hard failures before giving up on a city


def post(url, query, timeout):
    import threading

    box = {}

    def work():
        try:
            req = urllib.request.Request(
                url, data=urllib.parse.urlencode({"data": query}).encode(), headers=UA
            )
            with urllib.request.urlopen(req, timeout=timeout) as r:
                box["data"] = json.loads(r.read().decode())
        except Exception as e:  # noqa: BLE001
            box["err"] = e

    th = threading.Thread(target=work, daemon=True)
    th.start()
    th.join(timeout)
    if th.is_alive():
        raise TimeoutError(f"{url} hard timeout after {timeout}s")
    if "err" in box:
        raise box["err"]
    return box["data"]


def overpass(query, attempts=None, timeout=HARD_TIMEOUT, allow_empty=False):
    """Run a query, failing over between mirrors.

    A stale replica can answer HTTP 200 with an empty element list, which is
    indistinguishable from "this area has no such objects". Unless the caller says
    an empty answer is legitimate (`allow_empty=True`), that counts as a failure and
    the next mirror is tried.
    """
    attempts = attempts or len(MIRRORS) * 2
    last = None
    for _ in range(attempts):
        now = time.time()
        live = [u for u in MIRRORS if _state["dead_until"].get(u, 0) <= now]
        if not live:
            time.sleep(8)
            live = [min(MIRRORS, key=lambda u: _state["dead_until"].get(u, 0))]
        url = live[_state["i"] % len(live)]
        _state["i"] += 1
        try:
            r = post(url, query, timeout)
            if not allow_empty and not r.get("elements") and "remark" not in r:
                last = f"{url} empty 200"
                _state["dead_until"][url] = time.time() + 10
                continue
            FAILS["n"] = 0
            return r
        except urllib.error.HTTPError as e:
            last = f"{url} HTTP {e.code}"
            code = e.code
            _state["dead_until"][url] = time.time() + (15 if code == 429 else 5)
        except Exception as e:  # noqa: BLE001
            last = f"{url} {type(e).__name__}"
            _state["dead_until"][url] = time.time() + 4
        if _ == attempts - 1:
            raise RuntimeError(f"overpass failed after {attempts} attempts: {last}")