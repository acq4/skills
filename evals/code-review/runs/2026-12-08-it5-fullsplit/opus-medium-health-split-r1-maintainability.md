# Maintainability review: acq4/devices/Camera/Camera.py (mini-rig 175c16bf..claude/partial-task-results 8fe76c61)

### F1. `_ExposureEdges` claims to use frameTimes()' edge rule, but the two rules already differ, and nothing keeps them in step

- **Where:** acq4/devices/Camera/Camera.py:865–871 (docstring), 893–896 (off-edge `exd < -0.5`), 1046–1047 (frameTimes off-edges `exd < 0.5`); 832–838 (`_preciseTimingApplies`) vs 1059–1066 (frameTimes trigger-mode branch)
- **Scope:** in-diff
- **Problem:** The docstring says `_ExposureEdges` "Uses CameraTaskResult.frameTimes()' edge rule" and defines an off-edge as a drop of more than 0.5. frameTimes() computes `offTimes` from `exd < 0.5`, which matches every sample that does not rise, not only falling edges. The rule that decides when a frame counts as settled is therefore not the rule that times the frame, and the docstring says it is. In the same way, `_preciseTimingApplies` ("True if CameraTaskResult.frameTimes() will take frame times from the exposure channel") copies frameTimes()' trigger-mode condition by hand. Neither copy calls a shared helper and no test pins them together. Someone fixing or changing frameTimes() (including fixing the `< 0.5` typo) will trust the docstring, assume settlement follows automatically, and silently break the "settled frames have final times" guarantee. Someone debugging a mismatch will read the docstring and look in the wrong place.
- **Importance:** 4: a false claim of equivalence sits right on the camera's core settlement invariant, and the rule exists in two places.
- **Action:** fix
- **Solutions:**
  - **F1.1** Pull the edge rule (on/off edge detection, plus the startsHigh/triggerProtocol first-sample case) and the "precise timing applies" predicate into one helper each, and have both frameTimes() and `_ExposureEdges`/`_settledFrameCount` call them.
  - **F1.2** At minimum, correct the docstring to state the real off-edge rule and how it differs from frameTimes(), and add a test that feeds the same exposure trace to both and checks that they agree on the pulse count.

### F2. When the partial result does not match, getResult() quietly hands back a different object and leaves the published one incomplete forever

- **Where:** acq4/devices/Camera/Camera.py:765 (docstring), 775–785
- **Scope:** in-diff
- **Problem:** The `getResult()` docstring says it returns "the object partialResult() returned, if any". The PR description also promises that a mismatch makes `getResult()` "log and raise instead of returning a different object". If the final frames do not extend the partial frames, the camera code only logs a warning and builds a new `CameraTaskResult`. Every consumer that kept the partial object (docks, analysis modules, programmatic handlers) now holds an object whose `isComplete()` stays False forever and whose frames stop at the last partial. Nothing on that object says it was abandoned. Someone debugging a "live view never finalized" report would have to find one warning line in the device log. The docstring and the PR contract both point them the wrong way.
- **Importance:** 4: a silent fallback that contradicts both the docstring and the stated cross-device contract.
- **Action:** ask_human
- **Solutions:**
  - **F2.1** Make the camera match the DAQ behaviour the PR describes: log and raise.
  - **F2.2** If returning a new object is deliberate for cameras, say so in the docstring, and mark the abandoned object (for example complete it with an error flag in `info()`) so that the consumers holding it can tell.

### F3. "Fixed-count acquisition" is detected two different ways

- **Where:** acq4/devices/Camera/Camera.py:809–811, 821–822
- **Scope:** in-diff
- **Problem:** `settleSpecs()` checks `self.fixedFrameCount is not None` to report that frames arrive only at the end. `partialResult()` reaches the same conclusion through `getattr(self._future, "peekAtResult", None)`, which works only because the fixed-count future happens to be an `asynch(...)` wrapper without that method. The comment names the case, but the code depends on an accident of type. If someone adds `peekAtResult` to that future, or makes a new future type without it, the two quietly disagree: the TaskRunner report says one thing and partials do another, and no error appears. It also means that any future lacking the method gives zero settled frames without a word.
- **Importance:** 3: implicit duck-typing stands in for an explicit flag the class already has.
- **Action:** fix
- **Solutions:**
  - **F3.1** Branch on `self.fixedFrameCount is not None` in `partialResult()` too, and call `self._future.peekAtResult()` directly otherwise.

### F4. Partial updates are dropped without a trace when a lock is busy

- **Where:** acq4/devices/Camera/Camera.py:802–803, 934–936
- **Scope:** in-diff
- **Problem:** `partialResult()` returns the stale result if `_partialLock` is busy, and `_updatePartial()` returns without doing anything if the result's lock is held (for example by a consumer calling `frameTimes()` or `asArray()`). Never blocking the reader thread is a reasonable design, and `_updatePartial` does note "Skipped while the lock is held". But nothing records that an update was skipped. Someone investigating "camera partials lag or freeze while the analysis module is busy" gets no log line, no counter and no `settleSpecs` reason. The skip in `partialResult()` has no comment at all.
- **Importance:** 2: intentional, but invisible when it causes symptoms.
- **Action:** fix
- **Solutions:**
  - **F4.1** Add a one-line comment at the `partialResult()` trylock explaining why the reader never blocks there, and keep a skipped-update counter (or a debug log) that the TaskRunner `!` report could surface.

### F5. A no-op `try/except: raise` was re-indented instead of removed

- **Where:** acq4/devices/Camera/Camera.py:1021–1024
- **Scope:** in-diff
- **Problem:** The diff re-indents the old `try: ... except: raise` block when frameTimes() is split into `_computeFrameTimes()`. The handler does nothing, and a reader can wrongly suspect it exists to suppress or transform errors. The change already touches these lines, so this is the cheap moment to drop it.
- **Importance:** 2: dead code on lines the change already touches.
- **Action:** fix
- **Solutions:**
  - **F5.1** Replace the block with the bare `times = np.array(...)` line.
