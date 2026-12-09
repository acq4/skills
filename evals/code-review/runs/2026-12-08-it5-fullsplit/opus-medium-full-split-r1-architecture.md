# Architecture review: acq4/devices/Camera/Camera.py (175c16bf..8fe76c61)

Lens: architecture. Scope: `acq4/devices/Camera/Camera.py` only.

### F1. The rule for when a frame is settled lives apart from the frame-timing code it has to match, and the two copies already disagree

- **Where:** acq4/devices/Camera/Camera.py:831–850 (`_preciseTimingApplies`, `_settledFrameCount`), 865–905 (`_ExposureEdges`), 1012–1080 (`CameraTaskResult._computeFrameTimes`)
- **Scope:** in-diff
- **Problem:** "Settled means final" holds for camera frames only if `CameraTask` knows exactly how `CameraTaskResult.frameTimes()` derives times from the exposure row. The change copies that knowledge instead of sharing it. `_preciseTimingApplies` restates frameTimes' trigger-mode/triggerProtocol branch, and `_ExposureEdges` re-implements its edge detection in incremental form, with a docstring saying it "uses CameraTaskResult.frameTimes()' edge rule". The copies already differ: `_ExposureEdges` counts an off-edge at `exd < -0.5` (line 895), while frameTimes uses `exd < 0.5` (line 1048), which also matches every flat sample. Today frameTimes only uses offTimes for `txLen`/`expLen`, which it never reads, so the difference does no harm yet. Even so, the docstring is false, and nothing keeps the copies in step. `getResult()` checks only that the frame objects form a prefix (`_isPrefixOf`, by identity). It never checks that published frame times stay the same. So if someone edits frameTimes later (a different edge rule, using off-edges, more trigger modes) and leaves the settlement predicate alone, frames already published as settled get new times with no error. Whoever maintains frame timing has to know that a second class depends on its internals.
- **Importance:** 4 — this breaks the PR's main guarantee for cameras, with no test or runtime check to catch the drift.
- **Action:** fix
- **Solutions:**
  - **F1.1** Put the edge detection in one place: build `_computeFrameTimes` on `_ExposureEdges`, or a shared helper, run over the whole settled row, so both paths use one edge rule. Fix or drop the docstring claim.
  - **F1.2** Move `settledFrameCount(daqResult)` onto `CameraTaskResult` next to `frameTimes()`, so the class that owns the timing rule also decides which frames have final times. `CameraTask` then only asks it.
  - **F1.3** At minimum, have `getResult()` compare the frame times of the settled prefix before and after `_finish`, and raise if they differ, as the DAQ accumulator does for values.

### F2. The camera breaks the shared "the partial result is the final result" contract its own way: it warns and swaps in a new object where the DAQ path raises

- **Where:** acq4/devices/Camera/Camera.py:764–791 (`getResult`), 793–815 (`partialResult`), 949–961 (`_isPrefixOf`, `_finish`)
- **Scope:** in-diff
- **Problem:** The stated intent and `ResultAccumulator.getResult()` (acq4/devices/DAQGeneric/resultAccumulator.py) both say that a final result which disagrees with the published partial result logs and raises rather than returning a different object. `CameraTask.getResult()` logs a warning at line 778 and returns a fresh `CameraTaskResult` instead. A consumer that kept the partial object (TaskRunner dock, an analysis module, a programmatic caller) then holds an object that never completes, and only a log line says so. The contract is also enforced separately in each device. The DAQ side keeps it in a dedicated accumulator object with its own lock, finish timeout and failure helper. The camera side builds a second version inline in `CameraTask`: `_partialLock`, `_resultComplete`, a try-acquire, and `resultObj` reuse. A change to the contract (for example the lock timeout, or how failures show up in `partialResultErrors`) now has to be made in two different designs.
- **Importance:** 3 — the failure policy is inconsistent and the machinery is duplicated, but it only shows on a mismatch path.
- **Action:** fix
- **Solutions:**
  - **F2.1** Raise on a prefix mismatch, as the accumulator does, so every device fails the same loud way.
  - **F2.2** Pull the "allocate once, fill in place, finish or fail" lifecycle into a small reusable helper shared by `ResultAccumulator` and `CameraTask`, so each device supplies only its fill and validate steps.

### F3. The camera result's public `lock` now decides whether the producer may make progress

- **Where:** acq4/devices/Camera/Camera.py:933–947 (`_updatePartial`), 798–815 (`partialResult` try-acquire)
- **Scope:** in-diff
- **Problem:** `_updatePartial` calls `self.lock.tryLock()` and silently skips the update if the lock is held. `CameraTaskResult.lock` is the same mutex that consumers take, indirectly, through `asArray()`, `asMetaArray()` and `frameTimes()`. So a consumer reading a partial result on the GUI thread suppresses the next partial update. If that happens on the last chunk, the final partial is never delivered and only `getResult()` brings the object up to date. Read-side locking is now coupled to write-side progress, and nothing shows that a skip happened. Anyone adding a locked accessor, or a long computation under the lock, changes how often partial results arrive without knowing it.
- **Importance:** 2 — the next chunk usually catches up, but it is hidden coupling in synchronisation code.
- **Action:** fix
- **Solutions:**
  - **F3.1** Use a private producer lock for frame/daqResult swaps, separate from the lock that guards the consumer caches. Or swap in an immutable snapshot (frames list plus daqResult) atomically, so readers never block writers.

### F4. Whether frames can be peeked is detected by duck typing even though the task already knows

- **Where:** acq4/devices/Camera/Camera.py:809–811, 821–822
- **Scope:** in-diff
- **Problem:** `partialResult` decides whether frames arrive incrementally with `getattr(self._future, "peekAtResult", None)`. `settleSpecs` makes the same decision from `self.fixedFrameCount`. These are two signals for one fact. The getattr version also depends on which future class `driverSupportedFixedFrameAcquisition` happens to return. If that future ever gains a `peekAtResult` (or the frame future loses it), partials and settle specs disagree without any error.
- **Importance:** 2 — a small consistency hazard with an obvious fix.
- **Action:** fix
- **Solutions:**
  - **F4.1** Branch on `self.fixedFrameCount is None` in `partialResult`, matching `settleSpecs`, and call `peekAtResult()` directly.
