#!/usr/bin/env bash
# Build the PR 652 review fixture: a detached worktree of the PR head plus fixture.json.
# Usage: make-fixture.sh <acq4-checkout> <out-dir>
set -euo pipefail
ACQ4=$(realpath "$1"); OUT=$(realpath -m "$2")
HEAD_SHA=8fe76c61063b6a874f7cd31ecf585bdf91723002
BASE_SHA=175c16bf4865ef90eb7ad8f97aedd5739e20091d
mkdir -p "$OUT"
git -C "$ACQ4" fetch -q origin pull/652/head:refs/tmp/review-652
if [ ! -d "$OUT/worktree" ]; then
  git -C "$ACQ4" worktree add -q --detach "$OUT/worktree" "$HEAD_SHA"
fi
INTENT=$(gh pr view 652 --repo acq4/acq4 --json title,body --jq '.title + "\n\n" + .body')
python3 - "$OUT" "$BASE_SHA" "$HEAD_SHA" "$INTENT" <<'PYEOF'
import json, sys
out, base, head, intent = sys.argv[1:]
json.dump({
    "worktree": f"{out}/worktree",
    "base": {"branch": "mini-rig", "sha": base},
    "head": {"branch": "claude/partial-task-results", "sha": head},
    "scope": ["acq4/devices/Camera/Camera.py"],
    "intent": intent,
}, open(f"{out}/fixture.json", "w"), indent=2)
PYEOF
echo "$OUT/fixture.json"
