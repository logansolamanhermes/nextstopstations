import sys, traceback, json
sys.path.insert(0, '.')
import extract_stops as E

real = E.ovp.overpass


def flaky(q, **k):
    if 'subway_entrance' in q:
        raise TypeError("simulated entrance-query failure")
    return real(q, **k)


E.ovp.overpass = flaky
areas = json.load(open('areas.json'))
try:
    d = E.extract('China', 'HKtest', area_id=areas['China|Hong Kong']['area_id'])
    print('extract RETURNED, exits =', d['stats']['exits'], 'stations =', d['stats']['stations'])
except Exception:
    traceback.print_exc()