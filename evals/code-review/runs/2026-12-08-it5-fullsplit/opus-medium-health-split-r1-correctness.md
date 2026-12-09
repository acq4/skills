# Correctness review: acq4/devices/Camera/Camera.py (mini-rig 175c16bf..claude/partial-task-results 8fe76c61)

What I checked. `CameraTask.partialResult`, `getResult`, `settleSpecs` and `_settledFrameCount`, and the `_ExposureEdges` and `CameraTaskResult` changes, traced against `ResultAccumulator`, `SettlementMixin`/`TaskResultArray`, `FrameAcquisitionFuture` and `Manager.Task._emitPartialResults`.

These parts look correct:
- **Settled frame times match the final times.** Unsettled DAQ samples are zeros (`np.zeros` in `ResultAccumulator._allocate`), so they add no rising edges ahead of the settled ones. `completePulses()` never counts more than the rising edges in the settled prefix. So `times[:n] = onTimes[:n]` on a partial gives the same values the final `frameTimes()` gives.
- **Edge indices match.** `_ExposureEdges` puts each edge on the same sample index that `frameTimes()` uses, for the first chunk and for later ones, and handles `startsHigh` the same way.
- **The identity prefix check holds up.** `peekAtResult` copies the future's own list, and the future only appends to it. The final `wait()` returns that same list, so `_isPrefixOf` is satisfied in practice.
- **No deadlock found.** The reader side never blocks: it uses `_partialLock.acquire(blocking=False)` and `result.lock.tryLock()`. `getResult` takes `_partialLock` and then `result.lock`, and nothing takes them the other way round.

I could not run the camera tests here. pytest-qt fails at startup (`module 'PyQt5' has no attribute 'QtCore'`), so the findings below come from reading the code.

### F1. Camera `getResult()` hands back a different object instead of failing loudly, against the PR's stated contract

- **Where:** acq4/devices/Camera/Camera.py:775–785; acq4/devices/Camera/tests/test_camera_partial_results.py:310–318
- **Scope:** in-diff
- **Problem:** The PR says that when the final data disagrees with what was published, `getResult()` "logs and raises instead of returning a different object". The DAQ side does this (`ResultAccumulator._fail`). The camera side logs a warning and returns a fresh `CameraTaskResult`, and a test locks that behaviour in.
  - Anyone holding the partial object (docks, analysis modules, `addPartialResultHandler` consumers) keeps an object that never reaches `isComplete()`.
  - They get no error, and the frames they were told were settled may not be the stored ones.
  - Today the path can only fire if the frame future reorders or replaces its list, so this is mostly about keeping the contract consistent and visible.
- **Importance:** 3 — the camera breaks the stated "settled means final, else loud failure" guarantee, quietly.
- **Action:** fix
- **Solutions:**
  - **F1.1** Log an error and raise, as `ResultAccumulator._fail` does, and update the test to expect the raise.
  - **F1.2** If returning a new object is intended, say so in the PR and the docstring, and mark the old partial object as abandoned so its holders can tell.

### F2. A failure raised by the DAQ result now skips the camera's restart and future cleanup

- **Where:** acq4/devices/Camera/Camera.py:766–790
- **Scope:** in-diff
- **Problem:** `getResult()` calls `DAQGenericTask.getResult()` first. That call can now raise `RuntimeError` in several new ways: settled values disagree, the layout doesn't match, or a chunk listener holds the lock longer than 2 s.
  - When it raises, `self._future.stop()` is skipped, and so is the `_dev_needs_restart` / `_dev_was_running` block that restarts the camera.
  - A camera that was running before the task and was stopped for it (`stopCamera()` in `stop()`) stays stopped after the failed task.
  - `_resultComplete` also stays False, so the next `getResult()` runs the whole sequence again.
- **Importance:** 2 — a rare path, but leaving the camera off after a failed task confuses the user.
- **Action:** fix
- **Solutions:**
  - **F2.1** Put the future stop and the camera restart in a `try/finally` around the result assembly.

### F3. `_ExposureEdges` docstring misstates the rule `frameTimes()` uses for falling edges

- **Where:** acq4/devices/Camera/Camera.py:865–871 (docstring), compared with 1046–1047 (`inds = np.argwhere(exd < 0.5)`)
- **Scope:** in-diff
- **Problem:** The docstring says the class "Uses CameraTaskResult.frameTimes()' edge rule … (an off-edge, less by more than 0.5)". In fact `frameTimes()` counts every sample with `exd < 0.5` as an off time, and `_ExposureEdges` uses `exd < -0.5`.
  - The behaviour is right: `offTimes` doesn't affect the frame times, and the strict rule is the conservative one.
  - But a reader who trusts the docstring may "fix" one function to match the other.
- **Importance:** 2 — an inaccurate comment about the safety reasoning, and the fix is easy.
- **Action:** fix
- **Solutions:**
  - **F3.1** Say that rising edges follow `frameTimes()`'s rule, and that falling edges are strict (`< -0.5`) on purpose, because only rising edges set frame times.

### F4. Consumers that rebuild arrays on every partial cost grows quadratically with the number of frames

- **Where:** acq4/devices/Camera/Camera.py:933–948, 979–984, 1008–1010
- **Scope:** in-diff
- **Problem:** Each time the frame count grows, `_updatePartial` clears `_arr`, `_marr` and `_frameTimes`.
  - A consumer that calls `asArray()`/`asMetaArray()` on every partial (for example an `AnalysisModule.newPartialFrame`) re-concatenates all frames each time, and `frameTimes()` re-scans the whole exposure row.
  - Example: 10 s at 100 fps with 1 MP uint16 frames, partials every 50 ms. The last partials each copy about 2 GB, so a 10 s run copies about 200 GB in total.
  - The camera dock in this PR shows only the newest frame, so it is unaffected. The cost lands only on consumers that ask for the full array.
- **Importance:** 2 — it depends on the consumer, but it is a trap for a documented public hook.
- **Action:** ignore
- **Solutions:**
  - **F4.1** Extend `_arr` with only the new frames when the old frames are a prefix, or document that consumers should use `frames()[-1]`.
