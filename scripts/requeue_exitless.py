"""Requeue every city whose recorded result has no exits (stale entrance failure)."""
import json

STATE = 'state.json'
s = json.load(open(STATE))
moved = []
for k, v in list(s.items()):
    if v.get('status') == 'ok' and v.get('stats', {}).get('exits', 0) == 0:
        s.pop(k)
        moved.append((k, v.get('stats', {}).get('stations')))
json.dump(s, open(STATE, 'w'), ensure_ascii=False, indent=1)
print('requeued:', moved)
print('remaining state entries:', len(s))