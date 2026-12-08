"""Mine git history for per-file and per-function churn; run from the target repo root.

Usage: python churn.py <workdir>   (workdir must contain `attrs`; writes churn.json there)
"""
import collections
import json
import re
import subprocess
import sys
import time

def mine(S):
    git = ['git', '-c', f'core.attributesFile={S}/attrs']
    head_files = set(subprocess.check_output(git + ['ls-files'], text=True).split('\n'))
    RECENT = time.time() - 2 * 365 * 86400

    files = collections.defaultdict(lambda: dict(commits=0, recent=0, added=0, deleted=0, authors=set(), fix=0))
    funcs = collections.defaultdict(lambda: dict(commits=0, recent=0, lines=0, authors=set(), fix=0))
    p = subprocess.Popen(git + ['log', '--no-merges', '--no-renames', '-p', '-U0', '--format=@@C %H|%at|%ae|%s', '--', '*.py'],
                         stdout=subprocess.PIPE, text=True, errors='replace')
    cur = None; path = None; seen_f = set(); seen_fn = set()
    for line in p.stdout:
        if line.startswith('@@C '):
            h, at, ae, subj = line[4:].rstrip('\n').split('|', 3)
            cur = dict(at=int(at), ae=ae, fix=bool(re.match(r'(fix|bug|hotfix)', subj, re.I)))
            seen_f = set(); seen_fn = set(); path = None
        elif line.startswith('+++ '):
            path = line[6:].strip() if line.startswith('+++ b/') else None
        elif line.startswith('@@ ') and path:
            m = re.match(r'@@ -\d+(?:,(\d+))? \+\d+(?:,(\d+))? @@ ?(.*)', line)
            dl, al, ctx = int(m.group(1) or 1), int(m.group(2) or 1), m.group(3).strip()
            f = files[path]
            f['added'] += al; f['deleted'] += dl
            if path not in seen_f:
                seen_f.add(path); f['commits'] += 1; f['authors'].add(cur['ae'])
                f['recent'] += cur['at'] >= RECENT; f['fix'] += cur['fix']
            mm = re.match(r'(?:async\s+)?(?:def|class)\s+(\w+)', ctx)
            key = f'{path}::{mm.group(1) if mm else "<module>"}'
            g = funcs[key]; g['lines'] += al + dl
            if key not in seen_fn:
                seen_fn.add(key); g['commits'] += 1; g['authors'].add(cur['ae'])
                g['recent'] += cur['at'] >= RECENT; g['fix'] += cur['fix']
    return dict(
        files={k: {**v, 'authors': len(v['authors'])} for k, v in files.items() if k in head_files},
        funcs={k: {**v, 'authors': len(v['authors'])} for k, v in funcs.items() if k.split('::')[0] in head_files})


def main():
    S = sys.argv[1]
    out = mine(S)
    json.dump(out, open(f'{S}/churn.json', 'w'))
    print(len(out['files']), len(out['funcs']))


if __name__ == '__main__':
    main()
