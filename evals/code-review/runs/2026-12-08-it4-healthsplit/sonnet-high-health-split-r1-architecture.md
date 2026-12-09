# Architecture review: acq4/devices/Camera/Camera.py (mini-rig 175c16b..claude/partial-task-results 8fe76c6)

Lens: architecture. Assumes the code works. Scope: acq4/devices/Camera/Camera.py only; I read neighbouring files (partial_results.py, DAQGeneric, mock_camera.py) only to see how the changed code is called and what it calls.

### F1. Exposure-edge detection exists twice, and the copies must agree bit for bit

- **Where:** acq4/devices/Camera/Camera.py:865-903 (`_ExposureEdges`), acq4/devices/Camera/Camera.py:1012-1060 (`CameraTaskResult._computeFrameTimes`, edge rule at 1038 onward)
- **Scope:** in-diff
- **Problem:** The change's central promise is that a frame counts as settled only when its final time is known. That is true only if the incremental edge scanner used for the gate (`_ExposureEdges`) finds exactly the same edges as the batch code that later computes the times (`_computeFrameTimes`). The docstring of `_ExposureEdges` says it "uses frameTimes()' edge rule", so the rule is now written down twice, once vectorised over the whole row and once incrementally with carried state (`_last`, `_lastOff`, the `startsHigh` special case). The two are not even written the same way. The batch code detects off-edges with `exd < 0.5`, which also matches every flat sample, while the incremental one uses `exd < -0.5`. They agree on the on-edges and on which frames get a time, but only because of how `offTimes` is consumed. Nothing in the production code ties them together, so a future change to the frame-timing rule in one place can silently make the settled-frame gate disagree with the final times. For the maintainer who touches frame timing, the part of the camera that decides "which frames are final" is now a second implementation they must know about and keep in step. The settled-equals-final contract also depends on every `frameTimes()` computation reading the same edge definition.
- **Importance:** 4 — it duplicates the core timing rule that the settled-means-final guarantee depends on, with no shared definition and no structural test tying the two together.
- **Action:** fix
- **Solutions:**
  - **F1.1** Make one edge-detection helper (for example a small function or class that takes the exposure row and the `startsHigh` flag) and have `_computeFrameTimes` call it on the whole row, so the batch result is "the incremental scanner run once". The partial and final paths then share the rule by construction.
  - **F1.2** If the two must stay separate, add a test that runs both over randomly chunked exposure rows and asserts equal on-edges, equal pulse counts, and a settled frame count that never exceeds what `_computeFrameTimes` can time precisely.

### F2. `CameraTask` reads `CameraTaskResult` caches and rebuilds its precise-timing condition from the result's internals

- **Where:** acq4/devices/Camera/Camera.py:831-837 (`_preciseTimingApplies`), acq4/devices/Camera/Camera.py:1030-1052 (condition inside `_computeFrameTimes`), acq4/devices/Camera/Camera.py:839-856 (`_settledFrameCount`)
- **Scope:** in-diff
- **Problem:** `_preciseTimingApplies` is a restatement, on the task, of a decision the result makes privately inside `_computeFrameTimes`: whether `triggerMode` is not "Normal" or `triggerProtocol` is set, and the exposure channel is present. Its docstring ("True if CameraTaskResult.frameTimes() will take frame times from the exposure channel") records the coupling. The task now carries timing policy about its own result class, and the result class carries the same policy, so the two copies can drift. This feeds both `settleSpecs` (the "frames" lag the user is told about) and `_settledFrameCount` (the actual gate). A change to the precise-timing criterion in the result silently changes the lag the task reports and the frames it publishes, or fails to. The timing policy belongs in one place, on whichever object owns frame-time derivation.
- **Importance:** 3 — a second copy of a rule with a known consumer; drift would be caught only by tests that exercise triggered cameras.
- **Action:** fix
- **Solutions:**
  - **F2.1** Move the criterion onto `CameraTaskResult` (or a small shared module-level function taking `camCmd` and `bufferedChannels`) and have the task and the result both call it.

### F3. `partialResult` mixes four jobs and holds a result-side try-lock inside a task-side try-lock

- **Where:** acq4/devices/Camera/Camera.py:793-816 (`partialResult`), acq4/devices/Camera/Camera.py:933-947 (`_updatePartial`), acq4/devices/Camera/Camera.py:764-790 (`getResult`)
- **Scope:** in-diff
- **Problem:** `CameraTask` now has two locks for one piece of state: `_partialLock` (task, non-blocking on the reader thread, blocking in `getResult`) and `CameraTaskResult.lock` (a recursive Mutex, try-locked in `_updatePartial`, blocked-on in `frames()`/`frameTimes()`/`_finish`). A reader-thread partial may silently do nothing because either lock is busy (`_updatePartial` returns without updating if a consumer holds `result.lock`), and the returned object then reports an older `settlement()['frames']`. `partialResult` also creates the result, reads the future, decides settlement, and drives the exposure scanner. The synchronisation exists because the result is shared mutably between the DAQ reader thread, GUI consumers and `getResult`. Anyone changing how a consumer reads the result (for example holding `lock` for longer in the frame-time code) changes how often partials are dropped, and nothing but timing shows it. The "never hold the lock while waiting on the camera" rule is only a comment on `_partialLock`; `getResult` does hold `_partialLock` while constructing `CameraTaskResult` and calling `_finish`, which takes `result.lock`, so the lock order is task then result in the final path and try-task then try-result in the partial path. That is consistent today but is an unwritten ordering convention.
- **Importance:** 3 — adds two layers of locking with an implicit ordering, in code that runs on a different thread from its consumers.
- **Action:** log_friction
- **Solutions:**
  - **F3.1** Collapse to one lock: have the task call `result._updatePartial(...)` without its own `_partialLock`, since the result already serialises its own state, and let `getResult` do its swap under that same lock.
  - **F3.2** Document the lock order in one place next to `_partialLock`, and add a test in which a consumer holds `result.lock` while partials arrive, to show that skipped partials are caught up by the next one.

### F4. The camera's partial-result path depends on an undeclared optional method of the future (`peekAtResult`) and on how fixed-count acquisition behaves

- **Where:** acq4/devices/Camera/Camera.py:808-812 (`getattr(self._future, "peekAtResult", None)`), acq4/devices/Camera/Camera.py:1368 (`peekAtResult`), acq4/devices/Camera/Camera.py:818-823 (`settleSpecs` fixed-count branch)
- **Scope:** in-diff
- **Problem:** `self._future` is one of two different kinds of object: the frame-acquisition future from `dev.acquireFrames` (which has `peekAtResult`) and the `asynch(...)` future used for driver-supported fixed-frame acquisition (which does not). `partialResult` finds out which by `getattr` with a default, and a second condition, `fixedFrameCount is not None`, appears separately in `settleSpecs`. The two must agree for the user-facing "frames arrive when acquisition ends" report to match what `partialResult` really does, but they are tested through different mechanisms (an attribute probe versus a config field). A future type that gains or loses `peekAtResult` changes camera behaviour with no failing interface. `peekAtResult` is also an unlocked read of the frame list (`self._frames[:]` while the acquisition thread appends), whose safety rests on list copy being atomic in CPython. The reaching-around is mild but it is an interface that exists by convention only.
- **Importance:** 2 — works as is, and the mismatch is covered by tests with fakes, but the interface is implicit.
- **Action:** ignore
- **Solutions:**
  - **F4.1** Give both futures a common `peekAtResult()` (returning `[]` for the fixed-count case) so `partialResult` can call it unconditionally and `settleSpecs` can drop its separate fixed-count branch.

### F5. `getResult` is a state machine now: `_resultComplete`, `resultObj`, `_isPrefixOf`, and a "return a different object" fallback

- **Where:** acq4/devices/Camera/Camera.py:764-790, acq4/devices/Camera/Camera.py:949-952 (`_isPrefixOf`)
- **Scope:** in-diff
- **Problem:** The task's contract is that the object a partial returned is the object `getResult` returns. The code supports that, but also carries a fallback for when the final frames do not extend the partial's frames: it logs a warning and builds a new `CameraTaskResult`. That fallback breaks the contract the rest of the change advertises (the intent text says disagreements raise, not return a different object) and gives docks a result that is not the one they have been holding. It is also an identity check (`a is b`) on frame objects, so it encodes an assumption about how the acquisition future hands out frame instances. Callers see three states of `resultObj` (None, partial, complete) plus a separate `_resultComplete` flag, and `getResult`, `partialResult` and `storeResult` each need to know them. This asks every future editor of these three methods to know the sequence.
- **Importance:** 3 — it is the one place where the camera's behaviour contradicts the stated "same object, loud failures" design, and it is held up by an identity assumption.
- **Action:** ask_human
- **Solutions:**
  - **F5.1** Raise instead of falling back, matching the DAQ side's loud-failure behaviour.
  - **F5.2** Keep the fallback but state it in the intent (and flag the result, e.g. in `info()`) so consumers can tell the object was replaced.

### F6. `CameraTask` forces `asArray` and `info` consumers through a result that is concurrently mutated

- **Where:** acq4/devices/Camera/Camera.py:979-985 (`asArray`, indentation fix), acq4/devices/Camera/Camera.py:1001-1004 and surrounding (`asMetaArray`), acq4/devices/Camera/Camera.py:966-976 (`info`)
- **Scope:** in-diff
- **Problem:** The result class previously had one writer (the constructor); it now has a reader-thread writer (`_updatePartial`, which swaps `_frames` and clears caches) and several readers. Some readers take `lock` (`frames()` does not; `asArray`, `frameTimes` do), others read `_frames` directly (`info()` snapshots `self._frames` once, `frames()` copies it with no lock). The design rule "readers must take the lock if they touch caches" is not written down or enforced, and `asArray` previously returned outside its `with` block, which this change corrects as a side effect. The result's thread-safety story is now split across methods rather than being a property of the class. This costs whoever adds a new accessor to `CameraTaskResult`: they must know which fields are shared with the reader thread and which lock protects them.
- **Importance:** 2 — the existing accessors look safe, but the contract is implicit.
- **Action:** log_friction
- **Solutions:**
  - **F6.1** Add a short class docstring or comment naming which attributes are written by `_updatePartial` and which lock guards them, or route all readers through one `_snapshot()` helper that takes the lock and returns `(frames, daqResult)`.
