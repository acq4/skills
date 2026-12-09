### F1. `_ExposureEdges` docstring claims it uses `frameTimes()`' edge rule, but the off-edge rule differs

- **Where:** acq4/devices/Camera/Camera.py:866-873 (docstring), 888-900 (`update`); compare `_computeFrameTimes` off-edge selection (`np.argwhere(exd < 0.5)`)
- **Scope:** in-diff
- **Problem:** The docstring says an off-edge is "less by more than 0.5" and that this is `frameTimes()`' rule. `frameTimes()` still selects offTimes with `exd < 0.5`, which also matches every flat sample (diff 0). Nothing checks the two agree, and the code that decides which frames are settled is the code that must match the final-time computation. A reader trusting the comment will assume settled counts match final frame times, and will "fix" one side to match the other. Only the on-edge rule is shared.
- **Importance:** 3 — an unverified rationale comment on logic that must match another function exactly
- **Action:** fix
- **Solutions:**
  - **F1.1** Reword the docstring to state the on-edge rule is shared and that the off-edge rule is stricter than `frameTimes()` (and why that is acceptable). Or extract one edge-detection helper used by both.

### F2. `resultObj` changes meaning but keeps its name; "not None" no longer means "computed"

- **Where:** acq4/devices/Camera/Camera.py:629-631, 762-791
- **Scope:** in-diff
- **Problem:** `resultObj` was a cache of the finished result, so `resultObj is not None` meant "done". It can now hold an incomplete, still-filling result, and completion is tracked by the separate `_resultComplete`. A later reader or caller who checks `resultObj` (the public name) will treat a partial as final. The trailing comment only partly warns of this. No other in-repo reader exists today, so the risk is for future code.
- **Importance:** 2 — easy to misuse later, no current caller affected
- **Action:** ignore
- **Solutions:**
  - **F2.1** Rename to `_resultObj`, or note on the attribute that it may be incomplete and `_resultComplete` is the completion flag.

### F3. Silent fallbacks in `partialResult` leave nothing to debug with

- **Where:** acq4/devices/Camera/Camera.py:799-814, 936-946 (`_updatePartial`)
- **Scope:** in-diff
- **Problem:** Three paths return or skip without logging: the lock is busy and the previous object is returned, `_future` is missing so `self.resultObj` (possibly `None`) is returned, and `_updatePartial` skips when `self.lock.tryLock()` fails. If a dock shows stale or no camera frames, nothing records why. The first two are justified by the docstring. The `tryLock` skip is a real drop of an update with no counter or log. The `None` return before the future exists is also easy to miss.
- **Importance:** 2 — documented intent, but no trace when it misbehaves
- **Action:** ignore
- **Solutions:**
  - **F3.1** Add a debug-level log or a skipped-update counter in the skip paths.

### F4. `frameTimes()` is now a thin wrapper over `_computeFrameTimes`, which relies on the caller holding the lock

- **Where:** acq4/devices/Camera/Camera.py:1008-1013
- **Scope:** in-diff
- **Problem:** `_computeFrameTimes` mutates `_frameTimes` and `_frameTimesPrecise` and is correct only when called with `self.lock` held. Nothing says so. `asMetaArray` reaches it through `frameTimes()` while holding the (recursive) lock, so it works today. A future caller of `_computeFrameTimes` directly would race with `_updatePartial`/`_clearCaches`.
- **Importance:** 2 — a non-obvious constraint that is easy to state
- **Action:** fix
- **Solutions:**
  - **F4.1** Add a one-line docstring on `_computeFrameTimes` saying the caller must hold `self.lock`.
