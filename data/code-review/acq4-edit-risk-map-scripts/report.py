"""Score files from churn.json into risk tiers and roll churn up by area; run from the target repo root.

Usage: python report.py <workdir>   (reads churn.json, writes scored.json)
"""
import collections
import json
import os
import re
import subprocess
import sys

S = sys.argv[1]
d = json.load(open(f'{S}/churn.json'))
tests = [p for p in subprocess.check_output(['git', 'ls-files', 'tests', '*/tests/*'], text=True).split('\n') if p.endswith('.py')]
testtext = {t: open(t, errors='replace').read() for t in tests}


def loc(p):
    try:
        return sum(1 for _ in open(p, errors='replace'))
    except OSError:
        return 0


rows = []
for p, v in d['files'].items():
    if '/tests/' in p or p.startswith('tests/') or os.path.basename(p).startswith('test_') or not loc(p):
        continue
    v = dict(v); v['path'] = p; v['loc'] = loc(p)
    mod = os.path.splitext(p)[0].replace('/', '.')
    stem = os.path.basename(os.path.splitext(p)[0])
    v['tested'] = sum(1 for t in testtext.values() if mod in t or re.search(r'\b%s\b' % re.escape(stem), t)) if stem != '__init__' else 0
    v['fixrate'] = v['fix'] / max(v['commits'], 1)
    rows.append(v)


def pct(key):
    vals = sorted(r[key] for r in rows)
    return lambda r: vals.index(r[key]) / len(vals)


fns = [pct('recent'), pct('fixrate'), pct('authors'), pct('loc')]
w = [0.45, 0.2, 0.15, 0.2]
for r in rows:
    r['score'] = sum(wi * f(r) for wi, f in zip(w, fns))
    r['score'] *= 1.1 if r['tested'] == 0 else 1.0
rows.sort(key=lambda r: -r['score'])
for i, r in enumerate(rows):
    r['tier'] = 'RED' if i < 15 else 'ORANGE' if i < 45 else 'YELLOW' if i < 120 else 'green'
json.dump(rows, open(f'{S}/scored.json', 'w'))
print('files scored', len(rows))
print(f"{'tier':6} {'path':58} cm rec fix% au loc tests")
for r in rows[:45]:
    print(f"{r['tier']:6} {r['path']:58} {r['commits']:3} {r['recent']:3} {r['fixrate']*100:3.0f} {r['authors']:2} {r['loc']:5} {r['tested']}")
area = collections.defaultdict(lambda: [0, 0, 0])
for r in rows:
    a = '/'.join(r['path'].split('/')[:3 if r['path'].startswith(('acq4/devices', 'acq4/modules')) else 2])
    area[a][0] += r['recent']; area[a][1] += r['fix']; area[a][2] += r['loc']
print('\nAREAS by recent commits')
for a, v in sorted(area.items(), key=lambda kv: -kv[1][0])[:18]:
    print(f"{a:48} recent={v[0]:4} fix={v[1]:4} loc={v[2]}")
