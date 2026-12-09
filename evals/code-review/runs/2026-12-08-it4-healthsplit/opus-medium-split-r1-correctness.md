# Correctness review: acq4/devices/Camera/Camera.py (mini-rig 175c16bf..claude/partial-task-results 8fe76c61)

Scope: only `acq4/devices/Camera/Camera.py`. To trace the callers I read `DAQGeneric.py`, `resultAccumulator.py`, `Manager.Task._emitPartialResults`, `FrameAcquisitionFuture`, the camera task GUI and `tests/test_camera_partial_results.py`.

What I checked and found sound:
- `_ExposureEdges` uses the same on-edge rule and indices as `frameTimes()`: `+1` on the first chunk, and `last` is prepended on later chunks. The `startsHigh` case matches too.
- `completePulses()` counts on-edges before the latest off-edge.
- The unsettled tail of the DAQ result is zero-filled (`np.zeros` in `_allocate`). New edges in that tail only show up at indices past the settled ones, so `onTimes[:k]` for settled frames is the same in a partial as in the final result.
- `_preciseTimingApplies()` is the exact negation of the `frameTimes()` "Normal, no triggerProtocol" branch.
- Lock order has no cycle: the reader takes `_partialLock` then the accumulator lock, and `getResult` takes the accumulator lock and releases it before `_partialLock`.
- `CameraTaskResult.lock` is a recursive pg `Mutex`, so `tryLock()` without a timeout does not block.
- `settleSpecs()` is only read after configure/start, so `bufferedChannels` is populated by then.

### F1. A final result that does not extend the partial is replaced silently, which contradicts the stated "loud failures" contract

- **Where:** acq4/devices/Camera/Camera.py:774–785 (`getResult`), test acq4/devices/Camera/tests/test_camera_partial_results.py:310–318
- **Scope:** in-diff
- **Problem:** The stated intent says that when settled values or layout disagree with the final data, `getResult()` "logs and raises instead of returning a different object". The DAQ accumulator does this. The camera task instead logs a warning and returns a new `CameraTaskResult`, and a test locks that behaviour in. Any partial-result consumer still holding the earlier object, such as a dock, an analysis module or a programmatic consumer that compares against the object `partialResult()` returned, keeps an object that never reaches `isComplete()`. Frames it was told were settled ("settled means final") may not be in the stored result. With `FrameAcquisitionFuture` this should not happen in normal use, so the branch exists only for a broken invariant. That is exactly the case the intent says must fail loudly.
- **Importance:** 3 — the behaviour contradicts the PR's own stated contract on a path that only runs when an invariant breaks. It is rare, but silent when it fires.
- **Action:** ask_human
- **Solutions:**
  - **F1.1** Make it raise, matching `ResultAccumulator._fail` (`logger.error` + `RuntimeError`), and update the test.
  - **F1.2** If replacing the object is intended for cameras, say so in the PR description and record it in `info()`, for example with a flag like `partialsFailed`.

### F2. Partial results make `frameTimes()`'s empty-slice and divide-by-zero RuntimeWarnings routine, and the tests hide them all

- **Where:** acq4/devices/Camera/Camera.py:1051–1077 (`txLen`/`expLen` means, `framePeriod = (times[-1]-times[0]) / (len(times)-1)`), test fixture test_camera_partial_results.py:23–28
- **Scope:** in-diff (the warnings come from older code, but the change now runs it on short settled prefixes)
- **Problem:** On a partial with only one settled pulse or frame, `expLen` takes the mean of an empty slice. With one frame and one on-edge, `framePeriod` divides by zero. Both emit numpy RuntimeWarnings, on the GUI or analysis thread that calls `frameTimes()` or `asMetaArray()` on the partial. Before this change that only happened for one-frame records. Now it happens at the start of most precise-timing runs whenever a consumer reads frame times. The test module's autouse fixture ignores every RuntimeWarning, so a new, real warning from this code would also go unnoticed.
- **Importance:** 2 — noisy logs, no wrong values: `txLen` and `expLen` are unused, and `framePeriod` is only used for frames past the on-edges, which partials never settle.
- **Action:** fix
- **Solutions:**
  - **F2.1** Guard the two means and the single-frame `framePeriod` (skip them when the slices are empty or `len(times) < 2`), then narrow the test fixture or drop it.
