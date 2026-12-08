"""Mine git history for per-file, per-def and per-class churn; run from the target repo root.

Usage: python churn.py <workdir>   (workdir must contain `attrs`; writes churn.json there)
Defs and classes are keyed `path::Class.method`, `path::func` or `path::Class`.
"""
import ast
import collections
import json
import re
import subprocess
import sys
import time
import warnings

SCOPE_RE = re.compile(r'(?:async\s+)?(def|class)\s+(\w+)')


def line_scopes(source):
    """For each 1-based line, its enclosing classes and def as ((qualname, 'class'|'def'), ...), outermost first.

    A def nested in a def belongs to the outer def. Falls back to an indentation scan for
    source that doesn't parse, such as Python 2 files early in the history.
    """
    try:
        with warnings.catch_warnings():
            warnings.simplefilter('ignore', SyntaxWarning)  # invalid escapes, common in old revisions
            tree = ast.parse(source)
    except (SyntaxError, ValueError):
        return _scan_scopes(source.split('\n'))
    scopes = [()] * (source.count('\n') + 2)

    def visit(nodes, prefix, outer):
        for n in nodes:
            if isinstance(n, (ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef)):
                kind = 'class' if isinstance(n, ast.ClassDef) else 'def'
                chain = outer + ((prefix + n.name, kind),)
                start = min([n.lineno] + [d.lineno for d in n.decorator_list])
                scopes[start:n.end_lineno + 1] = [chain] * (n.end_lineno + 1 - start)
                if kind == 'class':
                    visit(n.body, prefix + n.name + '.', chain)
            elif isinstance(n, ast.stmt):
                visit(ast.iter_child_nodes(n), prefix, outer)

    visit(tree.body, '', ())
    return scopes


def _scan_scopes(lines):
    scopes = [()]
    stack = []  # (indent, chain)
    for text in lines:
        stripped = text.expandtabs(8).lstrip()
        if stripped and not stripped.startswith('#'):
            indent = len(text.expandtabs(8)) - len(stripped)
            while stack and indent <= stack[-1][0]:
                stack.pop()
            m = SCOPE_RE.match(stripped)
            if m:
                outer = stack[-1][1] if stack else ()
                if outer and outer[-1][1] == 'def':
                    chain = outer
                else:
                    prefix = outer[-1][0] + '.' if outer else ''
                    chain = outer + ((prefix + m.group(2), m.group(1)),)
                stack.append((indent, chain))
        scopes.append(stack[-1][1] if stack else ())
    scopes.append(())
    return scopes


class BlobReader:
    """Reads file contents by blob id through one long-running `git cat-file --batch`."""

    def __init__(self):
        self.p = subprocess.Popen(['git', 'cat-file', '--batch'], stdin=subprocess.PIPE, stdout=subprocess.PIPE)

    def read(self, sha):
        self.p.stdin.write(sha.encode() + b'\n'); self.p.stdin.flush()
        size = int(self.p.stdout.readline().split()[2])
        data = self.p.stdout.read(size); self.p.stdout.read(1)
        return data.decode('utf-8', errors='replace')


def mine(S):
    git = ['git', '-c', f'core.attributesFile={S}/attrs']
    head_files = set(subprocess.check_output(git + ['ls-files'], text=True).split('\n'))
    RECENT = time.time() - 2 * 365 * 86400

    files = collections.defaultdict(lambda: dict(commits=0, recent=0, added=0, deleted=0, authors=set(), fix=0))
    funcs = collections.defaultdict(lambda: dict(commits=0, recent=0, lines=0, authors=set(), fix=0))
    classes = collections.defaultdict(lambda: dict(commits=0, recent=0, lines=0, authors=set(), fix=0))
    blobs = BlobReader()
    p = subprocess.Popen(git + ['log', '--no-merges', '--no-renames', '--full-index', '-p', '-U0',
                                '--format=@@C %H|%at|%ae|%s', '--', '*.py'],
                         stdout=subprocess.PIPE, text=True, errors='replace')
    cur = None; path = None; blob = None; scopes = None; seen_f = set(); seen_sc = set()

    def touch(table, key, nlines):
        g = table[key]; g['lines'] += nlines
        if (table is funcs, key) not in seen_sc:
            seen_sc.add((table is funcs, key)); g['commits'] += 1; g['authors'].add(cur['ae'])
            g['recent'] += cur['at'] >= RECENT; g['fix'] += cur['fix']

    for line in p.stdout:
        if line.startswith('@@C '):
            h, at, ae, subj = line[4:].rstrip('\n').split('|', 3)
            cur = dict(at=int(at), ae=ae, fix=bool(re.match(r'(fix|bug|hotfix)', subj, re.I)))
            seen_f = set(); seen_sc = set(); path = None
        elif line.startswith('diff --git '):
            blob = None; scopes = None
        elif line.startswith('index '):
            blob = line.split()[1].split('..')[1]
        elif line.startswith('+++ '):
            path = line[6:].strip() if line.startswith('+++ b/') else None
        elif line.startswith('@@ ') and path:
            m = re.match(r'@@ -\d+(?:,(\d+))? \+(\d+)(?:,(\d+))? @@', line)
            dl, start, al = int(m.group(1) or 1), int(m.group(2)), int(m.group(3) or 1)
            f = files[path]
            f['added'] += al; f['deleted'] += dl
            if path not in seen_f:
                seen_f.add(path); f['commits'] += 1; f['authors'].add(cur['ae'])
                f['recent'] += cur['at'] >= RECENT; f['fix'] += cur['fix']
            if path not in head_files:
                continue
            if scopes is None:
                scopes = line_scopes(blobs.read(blob))
            # With no added lines, `start` is the line just before the deletion.
            touched = collections.Counter(range(start, start + al)) if al else collections.Counter({max(start, 1): 0})
            touched[min(touched)] += dl
            for lineno, nlines in touched.items():
                chain = scopes[lineno] if lineno < len(scopes) else ()
                defs = [q for q, kind in chain if kind == 'def']
                if defs or not chain:
                    touch(funcs, f'{path}::{defs[-1] if defs else "<module>"}', nlines)
                for q, kind in chain:
                    if kind == 'class':
                        touch(classes, f'{path}::{q}', nlines)
    strip = lambda table: {k: {**v, 'authors': len(v['authors'])} for k, v in table.items()}
    return dict(
        files={k: v for k, v in strip(files).items() if k in head_files},
        funcs=strip(funcs), classes=strip(classes))


def main():
    S = sys.argv[1]
    out = mine(S)
    json.dump(out, open(f'{S}/churn.json', 'w'))
    print(len(out['files']), len(out['funcs']), len(out['classes']))


if __name__ == '__main__':
    main()
