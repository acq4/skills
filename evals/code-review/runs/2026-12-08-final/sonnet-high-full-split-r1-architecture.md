# Architecture review: acq4/devices/Camera/Camera.py (mini-rig 175c16b..claude/partial-task-results 8fe76c6)

Lens: architecture. Assumes the change works; looks at where responsibilities sit.

### F1. "Which frames have final times" is a second implementation of frameTimes()' edge logic, split across CameraTask and CameraTaskResult

- **Where:** acq4/devices/Camera/Camera.py:827–853 (`_preciseTimingApplies`, `_settledFrameCount`), 866–905 (`_ExposureEdges`), 1008–1092 (`CameraTaskResult._computeFrameTimes`)
- **Scope:** in-diff
- **Problem:** The rule that decides when a frame's time is final now lives in the task (`_preciseTimingApplies` plus `_ExposureEdges`), but the rule that computes frame times lives in the result (`_computeFrameTimes`). The result's code is the authority, and the task restates it in three places:
  - The "triggered and has an exposure channel" predicate is written once in each class. Each reads `camCmd` directly.
  - The edge detection is re-implemented. The docstring of `_ExposureEdges` says it uses "frameTimes()' edge rule", but the two already differ. `_computeFrameTimes` takes off-edges as `exd < 0.5` (every non-rising sample), while `_ExposureEdges` uses `exd < -0.5`. `_lastOff` is therefore not the quantity frameTimes() consumes. The test oracle (`completePulses`) copies the new rule, so it checks the duplicate against itself and not against frameTimes().
  - The task reaches into the DAQ result's layout by string (`listColumns("Channel").index("exposure")`, `asarray()` row indexing, `settlement().get("exposure")`).

  Anyone who changes how frame times are derived (a new trigger mode, a different edge threshold) must now change both classes. A missed change makes frames publish as settled before their times are final, which the "settled means final" contract forbids. The cost falls on whoever next touches camera timing.
- **Importance:** 4 — a core invariant (settled == final) depends on two copies of one rule staying in sync, and they have already diverged, with a docstring that claims otherwise.
- **Action:** fix
- **Solutions:**
  - **F1.1** Move the rule into `CameraTaskResult` (or one helper used by both frameTimes and the settle count): a single `timingFromExposure` predicate and one edge routine that takes a settled-prefix length. The task then asks the result "how many of these frames are final given settlement N" and no longer reads `camCmd` or the DAQ row itself.
  - **F1.2** If the incremental scan must stay separate for speed, make `_computeFrameTimes` call the same edge-detection function over the full trace, so there is one definition of on/off edges, and fix the docstring to match whichever threshold is kept.

### F2. Camera partials are driven by the DAQ reader thread, so a camera-only task gets none

- **Where:** acq4/devices/Camera/Camera.py:793–816 (`partialResult` docstring and `DAQGenericTask.partialResult(self)` call), 818–830
- **Scope:** in-diff
- **Problem:** The camera already has its own event source (`sigNewFrame`, the future's frame queue), but delivery of settled frames is hooked to the DAQ chunk cadence through `Task.emitPartialResults()` on DAQ reader threads. A camera task without buffered DAQ channels, which is the common imaging case, never produces a partial. When it does produce one, frame latency is tied to DAQ chunk size and not to frame arrival. The camera task also has to call into `DAQGenericTask.partialResult` first, to obtain a DAQ array it needs only for timing. That makes partial-result support for frames depend on the DAQ half of an inheritance relationship. A change to DAQ chunking or reader-thread scheduling changes camera behaviour.
- **Importance:** 3 — acknowledged in the PR as a limit; it constrains the feature rather than breaking it.
- **Action:** log_friction
- **Solutions:**
  - **F2.1** Add a device-neutral trigger (for example, the device task asks the parent Task to emit when it has new settled data), so a camera can drive its own partials.
  - **F2.2** Keep DAQ-driven emission, but record this in `docs/architecture-friction.md` as the reason camera-only tasks are excluded.

### F3. Three locks and skip-on-contention in-place mutation guard one result object that GUI and reader threads both touch

- **Where:** acq4/devices/Camera/Camera.py:629–631 (`_partialLock`), 774–785 (`getResult` under `_partialLock`), 797–816, 933–950 (`_updatePartial` with `tryLock`), 1008–1010 (`frameTimes` now holds the lock for the whole compute), 963–977 (`info()` reads `_frames` and `_frameTimesPrecise` unlocked)
- **Scope:** in-diff
- **Problem:** The design hands one mutable object to consumers and then updates it in place from another thread. That requires the machinery added here:
  - A task-level `_partialLock`, taken non-blocking by partials and blocking by `getResult`.
  - A result-level recursive lock that `_updatePartial` only try-locks.
  - The existing `CameraTask.lock`.

  Skipping an update when a consumer happens to be inside `frameTimes()` or `asMetaArray()` makes a partial's content depend on what the consumer was doing, not on the acquisition. `frameTimes()` now holds the lock for the entire computation (previously it released it for the heavy part), which lengthens the window in which updates are dropped. `info()` and `frames()` mix locked and unlocked reads of the same fields. For anyone modifying the result class, the thread-safety contract is now implicit and spread over three places.
- **Importance:** 3 — works, but is the kind of synchronisation that is hard to extend safely.
- **Action:** log_friction
- **Solutions:**
  - **F3.1** Publish immutable snapshots: each partial builds a new small result view, or swaps one reference atomically, and consumers never see a half-updated object. This removes the try-lock skip.
  - **F3.2** Keep the in-place design, but document the lock order (`_partialLock` then result lock) once, on the class, and take the lock in `info()` as well.

### F4. CameraTask probes its future for an optional `peekAtResult` and re-derives "fixed count" in two places

- **Where:** acq4/devices/Camera/Camera.py:808–812, 818–824; acq4/devices/Camera/Camera.py:1368–1369 (`peekAtResult` copies `_frames` without `_collect_lock`)
- **Scope:** in-diff (the fixed-count future class is outside the diff)
- **Problem:** `getattr(self._future, "peekAtResult", None)` infers a capability from the future's concrete type. The fact that fixed-count acquisitions deliver frames only at the end is then encoded twice: in `settleSpecs` (`fixedFrameCount is not None`) and in `partialResult` (the getattr fallback). The two can disagree if a future class gains or loses the method. `peekAtResult` reads the collector's list without the `_collect_lock` its writer uses, and it copies the whole list on every partial.
- **Importance:** 2 — small and local; it reaches around the future's interface rather than extending it.
- **Action:** fix
- **Solutions:**
  - **F4.1** Give every frame-future a `peekAtResult()` (returning `[]` for fixed-count acquisitions) and delete the getattr.
  - **F4.2** Have `settleSpecs` and `partialResult` both consult one `_framesArriveLive()` predicate.

### F5. Final-vs-partial identity is quietly broken by the `_isPrefixOf` fallback

- **Where:** acq4/devices/Camera/Camera.py:776–781, 951–954
- **Scope:** in-diff
- **Problem:** The feature rests on "the partial result is the final result" (consumers may hold the partial object and expect it to complete). When the final frames don't extend the partial's frames, `getResult` logs a warning and returns a new object. A dock or analysis module holding the old partial then keeps a different, stale object, with no failure signal beyond a log line. The PR states that other device paths raise loudly in this case. The prefix check also walks all frames on every `getResult`.
- **Importance:** 2 — the situation should be rare, but the camera is the one place that breaks the stated contract instead of raising.
- **Action:** ask_human
- **Solutions:**
  - **F5.1** Raise, matching the DAQ result's "loud failure" behaviour.
  - **F5.2** Keep the fallback, but mark the replaced object (for example, `isComplete()` stays False, plus a flag) so consumers can detect it.
