# Correctness review: acq4/devices/Camera/Camera.py (mini-rig 175c16b..claude/partial-task-results 8fe76c6)

Situations walked: first partial before any frame; non-precise timing (camera timestamps); precise timing (triggered, exposure channel); fixed frame count; partial racing getResult; finish with frames that do not extend the partial; concurrent reader and consumer access to the result.

### F1. Final result silently becomes a different object when frames don't extend the partial

- **Where:** acq4/devices/Camera/Camera.py:775-782 (getResult)
- **Scope:** in-diff
- **Problem:** Intent says that if the partial and final data disagree, getResult() logs and raises rather than return a different object. Here a non-prefix case logs a warning and returns a freshly built CameraTaskResult, so consumers holding the published partial object are left with a stale frame list that never completes and never matches the stored result.
- **Importance:** 3 — contradicts the stated loud-failure contract, but needs frames that are not a prefix, which the future's append-only list makes unlikely.
- **Action:** ask_human
- **Solutions:**
  - **F1.1** Raise after logging, as the DAQ side does.
  - **F1.2** Keep the fallback and document camera as an exception to the contract.

### F2. info() omits validFrames when the result has no frames

- **Where:** acq4/devices/Camera/Camera.py: CameraTaskResult.info (early `return {}` when len(frames)==0)
- **Scope:** in-diff
- **Problem:** Intent says every result records validFrames. A partial with zero settled frames (including every partial held back waiting on exposure pulses) returns {}, so a consumer reading info()['validFrames'] gets a KeyError or must special-case. The final result with no frames behaves the same, though that was the old behaviour.
- **Importance:** 2 — small metadata gap on an edge the intent explicitly claims to cover.
- **Action:** fix
- **Solutions:**
  - **F2.1** Return {"validFrames": 0} (and preciseTiming) for the empty case; check callers that test `info() == {}` or truthiness.

### F3. _ExposureEdges docstring claims to use frameTimes' edge rule, but the off-edge rule differs

- **Where:** acq4/devices/Camera/Camera.py: _ExposureEdges class docstring and update(); _computeFrameTimes offTimes (`exd < 0.5`)
- **Scope:** in-diff
- **Problem:** The existing frameTimes treats any non-rising sample (`exd < 0.5`) as an off-edge, while _ExposureEdges requires a fall of more than 0.5. The settled-frame count (pulses followed by a true off-edge) is therefore a deliberate tightening, not the same rule. I found no case where settled frame times change because of it, since onTimes alone set the settled frames' times, but the docstring is untrue and a later reader may "align" one rule to the other.
- **Importance:** 1 — documentation accuracy only; no wrong output found.
- **Action:** fix
- **Solutions:**
  - **F3.1** Reword the docstring to say the on-edge rule matches frameTimes and the off-edge rule is stricter on purpose.

### F4. partialResult() can return None to a reader while the final getResult holds the partial lock

- **Where:** acq4/devices/Camera/Camera.py: partialResult (`acquire(blocking=False)` then `return self.resultObj`)
- **Scope:** in-diff
- **Problem:** If getResult() is holding _partialLock when the reader thread calls partialResult() for the first time, resultObj is still None and the reader gets None back. Handlers then see no camera result for that chunk. Later chunks are unaffected and the final is correct.
- **Importance:** 1 — narrow race at end of task, no data loss.
- **Action:** ignore
- **Solutions:**
  - **F4.1** Make sure the caller treats None as "no update this chunk" (not checked here).

No other deviations found. In both timing modes, settled frames come out with the same times as the final computation, because the first k pulses fix the first k frame times and only complete pulses count. The exposure row is `(channel, time)` as `_ExposureEdges` assumes. Lock ordering (_partialLock before result.lock, with tryLock on the partial side) has no cycle.
