# Performance review: acq4/devices/Camera/Camera.py (mini-rig 175c16bf..claude/partial-task-results 8fe76c61)

Sizes and rates assumed, from the code and stated intent: partials every 10–50 ms (`updateInterval`; 200 partials over a 10 s run), cameras at 10–100+ fps, so 100–10 000 frames per record, 512×512 uint16 frames (512 KB each; 500 frames = 256 MB), DAQ exposure traces of 10^5–10^6 samples. Partials are driven by every DAQ chunk, so `CameraTask.partialResult()` runs once per chunk while a task runs.

The per-partial path in this file is cheap. Each call makes two list copies of N frame pointers (`peekAtResult()`, `arrived[:n]`), and `_ExposureEdges.update` does O(new samples) work. Measured: 1000 partials with two copies of a 10k-frame list take about 30 ms in total, so that cost is negligible and not reported. Without `updateInterval`, `emitPartialResults` returns early and none of this runs.

### F1. Camera partial frames reach the result up to ~100 ms late, but `settleSpecs()` declares a 0 s delay

- **Where:** acq4/devices/Camera/Camera.py:818–829 (`settleSpecs`, `SettleSpec(0.0, "camera timestamps")`; the precise-timing branch also declares only the exposure channel's delay), acq4/devices/Camera/Camera.py:806–812 (`partialResult` reads `peekAtResult()`), acq4/devices/Camera/Camera.py:1343–1360 and 1368–1369 (`FrameAcquisitionFuture._monitorAcquisition` sleeps 0.1 s whenever its queue is empty; `peekAtResult` returns only frames the monitor has already collected)
- **Scope:** in-diff (`settleSpecs`, `partialResult`); the poll that causes the lag is outside-diff
- **Problem:** Camera frames go into the future's queue as soon as they are processed. The monitor thread moves them into `_frames` only between 0.1 s idle sleeps, and `partialResult()` sees only `_frames`. So at any frame rate, the frames a partial can settle grow in bursts about every 100 ms. The newest settled frame is up to ~100 ms + updateInterval old: ~150 ms at 50 ms updates and ~110 ms at 10 ms updates, about 3× and 11× the interval. TaskRunner reports the expected lag as `updateInterval + delay`, which is 50 ms (or 10 ms) in Normal mode, so the `!` report understates the camera's lag. The camera dock's live image changes at about 10 Hz in bursts, not at the 20 Hz repaint rate, and at 50 ms updates about every other partial brings no new frame. In precise-timing mode the poll adds the same lag on top of the exposure channel's delay. This path has not been run on real hardware (stated limits), so the rig tests could not have caught it.
- **Importance:** 3: the live camera view lags and refreshes at a fraction of the requested rate, and the lag report understates it; the data is unaffected.
- **Action:** fix
- **Solutions:**
  - **F1.1** Shorten the idle poll in `_monitorAcquisition` (e.g. `sleep(0.01)`). A 100 Hz wakeup on an idle thread costs almost nothing, and every `acquireFrames` user gets lower latency. Do not hold `_collect_lock` while waiting, because `_resolveOnStop` needs it.
  - **F1.2** If the poll stays, have `settleSpecs()` declare the real delay (`SettleSpec(0.1, "frame collection polls every 0.1 s")`, and add 0.1 to the exposure delay in the precise branch), so the report matches what users see.
  - **F1.3** Do not make `peekAtResult()` drain or snapshot the queue. Only the monitor evaluates `stopWhen` per frame, so frames peeked from the queue may not be a prefix of the final frames, and `getResult()` would then drop the partial object.

### F2. Each partial update discards every CameraTaskResult cache, so live calls to asArray/asMetaArray/frameTimes rebuild from the whole record

- **Where:** acq4/devices/Camera/Camera.py:933–946 (`_updatePartial` calls `_clearCaches()` whenever frames grow), 979–984 (`asArray` concatenates every frame), 986–1003 (`asMetaArray`), 1012–1040 (`_computeFrameTimes` rebuilds times from every frame and casts/diffs the whole exposure row, unsettled zeros included)
- **Scope:** in-diff
- **Problem:** Partial consumers get the live result object, and the API invites them to read it (`AnalysisModule.newPartialFrame`, `TaskGui.handlePartialResult`). `test_final_matches_legacy[usePartialCaches]` calls `asArray()`, `asMetaArray()` and `frameTimes()` on each growing partial. Frames grow on nearly every partial, so each of those calls starts from nothing. `asArray()` copies all settled frames. At 50 fps × 10 s of 512×512 uint16 frames, that averages 128 MB and peaks at 256 MB per call; one 500-frame concatenation measured 34–83 ms. Over 200 partials that is about 25 GB of copying and 5–15 s of CPU in a 10 s run, plus a fresh array of up to 256 MB allocated at every update. `frameTimes()` also re-scans the full exposure trace each time (O(nPts), a few ms at 10^6 samples). No in-tree consumer does this today: the camera dock reads only `frames()[-1]`. So this is a trap for the next live consumer, not a current cost.
- **Importance:** 2: no current consumer pays it, and a one-line docstring warning prevents it.
- **Action:** fix
- **Solutions:**
  - **F2.1** Say in the `CameraTaskResult` docstring (or on `asArray`/`asMetaArray`) that on a running task these rebuild from every settled frame after each update, so live consumers should read `frames()` and touch only the frames that are new.
  - **F2.2** If live array access becomes a real need, keep `_arr` as an append-only buffer with amortized doubling, sliced to the settled count, instead of clearing it on every update.
