# Bugs lens review: acq4/devices/Camera/Camera.py (mini-rig 175c16bf..claude/partial-task-results 8fe76c61)

Scope: Camera.py only. I traced CameraTask.partialResult/getResult/settleSpecs, _ExposureEdges, and
CameraTaskResult against the legacy frameTimes() rule, the frame future (peekAtResult/stopWhen/_resolveOnStop),
ResultAccumulator and the lock order (_partialLock -> acc._lock; getResult: _partialLock -> result.lock). I found no
deadlock, no lost-sample path and no divergence between partial and final frame times for the exposure-edge logic
(edge indexing across chunk boundaries, startsHigh handling and the settled-prefix cut-off all agree with the final
computation). Tests could not be run here (the env's pytest-qt fails to import QtCore), so this is static review.

### F1. Camera getResult() quietly substitutes a different result object when the final frames do not extend the partial, contrary to the stated "loud failure" contract

- **Where:** acq4/devices/Camera/Camera.py:777-784 (CameraTask.getResult), :952-955 (_isPrefixOf)
- **Scope:** in-diff
- **Problem:** The stated intent is that if settled values or layout disagree with the final data, getResult() logs and raises instead of returning a different object. The camera path instead logs a warning, drops the partial object and builds a new CameraTaskResult. Any dock or handler still holding the earlier partial object keeps a result that never reaches isComplete() and whose frames differ from the stored data, with nothing but one log line to show for it. Frame identity (`a is b`) is also a strict test, so any change in how the future hands back its frame list (copies, wrapped frames) turns every run into this silent substitution path. The final list is the future's own `_frames`, so today it holds; the guard exists only for the case it is meant to catch.
- **Importance:** 3 — an invariant the PR advertises as loud is silent here, but it is only reachable if the future's frames change identity or order.
- **Action:** fix
- **Solutions:**
  - **F1.1** Raise RuntimeError (after logging) instead of creating a replacement object, matching ResultAccumulator._fail.
  - **F1.2** If substitution is wanted for cameras, say so in the docstring and the PR text, and mark the replaced partial (for example setComplete with a flag or a distinct warning in partialResultErrors) so consumers can tell.

### F2. A partial update is silently skipped whenever a consumer holds the result lock, and settlement lags with no signal

- **Where:** acq4/devices/Camera/Camera.py:932-945 (_updatePartial), :977-989 (asArray/asMetaArray/frameTimes hold self.lock)
- **Scope:** in-diff
- **Problem:** `_updatePartial` does `tryLock()` and returns without updating when a GUI or analysis consumer is inside asArray/asMetaArray/frameTimes (np.concatenate over all settled frames, or the whole frame-time computation, both under the same lock). The reader thread's partialResult() still returns the object as if updated, so handlers are called with the stale frame list and `settlement()['frames']`. The next chunk catches up, but the last partial of a run can be dropped this way, and the "every partial reaches every dock" claim holds only for delivery, not for state. A consumer that calls asMetaArray on every partial makes this the common case for a slow stack concatenation, and the cache clear plus re-concatenate then repeats for every new frame.
- **Importance:** 2 — self-healing at the next chunk and at getResult(), but stale state is handed to handlers without telling them.
- **Action:** ask_human
- **Solutions:**
  - **F2.1** Keep the skip but document in partialResult()/addPartialResultHandler that settlement() may lag the data by one chunk when the result is being read.
  - **F2.2** Publish frames and settlement by swapping an immutable snapshot (frames list, count) so readers never block the reader thread and nothing is skipped.

### F3. _ExposureEdges documents an off-edge rule that frameTimes() does not use

- **Where:** acq4/devices/Camera/Camera.py:866-871 (docstring), :905-906 (_lastOff), :1033-1037 (legacy offTimes uses `exd < 0.5`)
- **Scope:** in-diff
- **Problem:** The docstring says it uses frameTimes()' edge rule with an off-edge as "less by more than 0.5". frameTimes() computes offTimes with `exd < 0.5`, which matches every flat or falling sample. The on-edge rule, which is what decides frame times, does agree, and the legacy offTimes only feed txLen/expLen that are never used afterwards, so there is no behavioural bug today. The comment is nonetheless a false claim about distant code, and a reader trusting it would not notice that "complete pulse" here is a deliberately narrower notion than anything frameTimes() uses.
- **Importance:** 2 — wrong comment, no wrong behaviour.
- **Action:** fix
- **Solutions:**
  - **F3.1** Reword to say only the on-edge rule is shared, and that an off-edge is required here so a pulse counts only once it has ended.

### F4. Partial frameTimes() on a result with one settled frame divides by zero and takes means of empty slices

- **Where:** acq4/devices/Camera/Camera.py:1046-1058, :1081-1083 (_computeFrameTimes)
- **Scope:** outside-diff (legacy lines, newly reachable)
- **Problem:** With a single settled frame and a single on-edge in the exposure trace, `(times[-1] - times[0]) / (len(times) - 1)` divides by zero, and `offTimes[1:len(onTimes)]` is empty so `.mean()` warns "Mean of empty slice". Both only emit numpy RuntimeWarnings and the results are unused or ignored for one frame, but before this change they needed a one-frame final result; now every triggered run with slow frames passes through that state on its first partial.
- **Importance:** 1 — warning noise only.
- **Action:** ignore
- **Solutions:**
  - **F4.1** Guard framePeriod with `len(times) > 1` and drop the unused txLen/expLen computations.
