"""Diagnose why Hong Kong attaches no exits: are entrances labelled, near, or filtered?"""
import json
import sys

sys.path.insert(0, '.')
import extract_stops as E
import ovp

areas = json.load(open('areas.json'))
aid = areas['China|Hong Kong']['area_id']

rres = ovp.overpass(E.q_routes(aid), timeout=ovp.HARD_TIMEOUT)
rels = [e for e in rres['elements'] if e['type'] == 'relation']
nodes = {e['id']: e for e in rres['elements']
         if e['type'] == 'node' and e.get('lat') is not None}

# rebuild clusters the way extract() does
stations = {}
for rel in rels:
    t = rel.get('tags') or {}
    if t.get('route') not in E.ROUTE_TYPES and t.get('route') != 'train':
        continue
    lab = E.route_label(t)
    if not lab or E.EXCLUDE_ROUTE.search(lab):
        continue
    for m in rel.get('members', []):
        if m['type'] != 'node':
            continue
        if (m.get('role') or '') not in ('stop', 'stop_entry_only', 'stop_exit_only', ''):
            continue
        n = nodes.get(m['ref'])
        if not n:
            continue
        nm = E.station_name(n.get('tags') or {})
        if not nm:
            continue
        rec = stations.setdefault(m['ref'], {'name': nm, 'lat': n['lat'], 'lon': n['lon']})
print('stop nodes with names:', len(stations))

centers = [(r['lat'], r['lon'], r['name']) for r in stations.values()]

eres = ovp.overpass(E.q_entrances(aid), timeout=ovp.HARD_TIMEOUT, allow_empty=True)
els = (eres or {}).get('elements') or []
print('entrance elements:', len(els))

no_label = far = nameclash = attached = 0
min_d = 1e9
for e in els:
    if e['type'] != 'node' or e.get('lat') is None:
        continue
    lab = E.clean_exit_label(e.get('tags') or {})
    if not lab:
        no_label += 1
        continue
    ds = sorted((E.haversine((e['lat'], e['lon']), (c[0], c[1])), i) for i, c in enumerate(centers))
    if not ds or ds[0][0] > E.EXIT_NEAR:
        far += 1
        continue
    min_d = min(min_d, ds[0][0])
    if lab.lower() in centers[ds[0][1]][2].lower():
        nameclash += 1
        continue
    attached += 1

print(f'attached={attached} no_label={no_label} too_far={far} name_clash={nameclash}')
print(f'nearest attachable distance: {min_d:.0f} m')
print('EXIT_NEAR =', E.EXIT_NEAR)
print('sample tags:', json.dumps([e.get('tags') for e in els[:3]], ensure_ascii=False)[:500])
