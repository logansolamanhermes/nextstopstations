"""Verify the runner rejects a city whose entrance query failed (exits unknown)."""
import sys
sys.path.insert(0, '.')
import runner

stats_exits_unknown = {"stations": 162, "stations_with_line": 162, "lines": 23,
                       "exits": 0, "exits_known": False}
stats_ok = {"stations": 162, "stations_with_line": 162, "lines": 23,
            "exits": 648, "exits_known": True}

runner.REFS = {"Hong Kong": [160, 175]}
print("unknown exits ->", runner.validate(stats_exits_unknown, "Hong Kong"))
print("known exits   ->", runner.validate(stats_ok, "Hong Kong"))
print("legacy dict (no key) ->", runner.validate(
    {"stations": 162, "stations_with_line": 162, "lines": 23, "exits": 5}, "Hong Kong"))
