# Performance review: claude/partial-task-results (acq4/devices/Camera/Camera.py)

Range: `175c16bf4865ef90eb7ad8f97aedd5739e20091d..8fe76c61063b6a874f7cd31ecf585bdf91723002`, path `acq4/devices/Camera/Camera.py`. Lens: performance.

## Sizes and rates assumed

- `CameraTask.partialResult()` runs once per DAQ chunk per board's reader thread (`NiDAQ._onChunk` -> `Task.emitPartialResults`). The intent and rig runs use 50 ms (20 Hz) and 10 ms (100 Hz) update intervals, 10 s records, so 200 to 1000 calls per run.
- Camera: 10 to 100 fps, so up to about 1000 frames in a 10 s task. Frames are 0.5 MiB (512x512 uint16) to 8 MiB (2048x2048 uint16).
- Exposure row: one DAQ row at 10 to 100 kHz, so 500 to 5000 new samples per 50 ms chunk.

At these sizes the new per-partial work in `partialResult()` is cheap. That work is two list copies of at most about 1000 references (`peekAtResult()` and `arrived[:n]`), a few dict and list lookups on the DAQ result, and `_ExposureEdges.update` over only the newly settled samples (`astype`/`diff`/`flatnonzero` on at most 5000 samples, `bisect` on about 1000 edges). Together that is a few to tens of microseconds per partial, so it is left out below. The incremental edge scan is the right design. `MetaArray.asarray()` returns a view (checked in `/home/martin/src/acq4/metaarray/src/MetaArray/__init__.py`), so the exposure scan does not copy the record. `_isPrefixOf` makes one O(frames) pass, once per task.

### F1. Camera partials go stale: the frame monitor gathers frames in 100 ms batches, and `settleSpecs()` reports a 0 s delay

- **Where:** acq4/devices/Camera/Camera.py:806–813 (`partialResult` reads `peekAtResult()`), 828–829 (`SettleSpec(0.0, "camera timestamps")`), 1344–1358 and 1368–1369 (`_monitorAcquisition` poll loop with `sleep(0.1)`, `peekAtResult`)
- **Scope:** in-diff (the new partial path and its declared delay). The poll loop it depends on is outside the diff but in the in-scope file.
- **Problem:** `peekAtResult()` returns only frames the monitor thread has already moved from `_queue` into `_frames`. The monitor empties the queue and then runs `sleep(0.1)`. It is a raw `threading.Thread`, so gentletask's `sleep` falls through to `time.sleep`. At any frame rate, `_frames` therefore grows in bursts at most every 100 ms, and each frame waits 0 to 100 ms before a partial can see it. The change is the first code to read `_frames` at 20 to 100 Hz while a task runs. The result:
  - The camera dock's live image refreshes at 10 Hz or less, not the ~20 Hz the throttle allows.
  - With a 50 ms interval, about half of the camera partials carry no new frame.
  - Each live frame shows up about 50 to 100 ms later than it needs to.
  - In non-precise mode, `settleSpecs()` reports `SettleSpec(0.0, ...)` for `'frames'`. The TaskRunner "!" report shows `updateInterval + delay` as the expected lag, so it understates the real lag by up to 100 ms.

  I measured this against the head `FrameAcquisitionFuture` with a fake 50 fps camera and 50 ms peeks (`/tmp/claude-1000/s/503268760237/scratchpad/perfprobe/probe_peek_lag.py`). 28 of 55 peeks had no new frame. The newest peeked frame was 69 ms old at the median and 119 ms at worst, against a 20 ms frame period.
- **Importance:** 3. A camera dock that updates live every 50 ms is part of the stated intent. The extra lag is avoidable and the lag report is wrong, but no data is lost.
- **Action:** fix
- **Solutions:**
  - **F1.1** Wake the monitor when a frame arrives instead of sleeping a fixed 0.1 s. For example, connect `sigNewFrame` to a callback that runs `_queue.put` and then sets a `threading.Event`, and have the loop call `event.wait(0.1)` followed by `event.clear()` where it now sleeps. The `get_nowait()` stays under `_collect_lock`, so `_resolveOnStop`'s ordering guarantee is unchanged.
  - **F1.2** Shorten the poll to a few milliseconds, well below the smallest update interval (for example `sleep(0.005)`). This is a one-line change costing about 200 idle wakeups per second on one daemon thread during an acquisition.
  - **F1.3** If the poll stays, add its up-to-0.1 s collection lag to the `'frames'` SettleSpec delay (in both the non-precise and exposure branches), so the TaskRunner lag report is honest.

### F2. `asArray()` / `asMetaArray()` on a running result rebuild every settled frame each time it grows (quadratic for per-partial consumers)

- **Where:** acq4/devices/Camera/Camera.py:927–931 (`_clearCaches`), 933–947 (`_updatePartial` clears caches whenever frames grow), 979–984 (`asArray` concatenates all frames), 986–1001 (`asMetaArray`), 1012–1031 (`_computeFrameTimes` rescans the whole exposure row)
- **Scope:** in-diff
- **Problem:** The partial result is the object that the intent hands to "programmatic consumers" and to `AnalysisModule.newPartialFrame`. Every partial that adds a frame calls `_clearCaches()`. A consumer that calls `asArray()` or `asMetaArray()` on each partial then re-runs `np.concatenate` over every settled frame. Partial k copies about k/N of the record, so a run costs O(N²/2) frame copies. Example: 50 fps, 0.5 MiB frames, 10 s, 20 Hz partials. That copies about 25 GiB over 10 s and keeps a growing copy of up to 250 MiB alive. With 8 MiB frames it is about 16 times more, which cannot keep up. `frameTimes()` likewise rescans the full exposure row and runs its per-frame Python loop each time. These rebuilds hold `result.lock`, and `_updatePartial` only uses `tryLock`, so a consumer stuck in a rebuild also stops `settlement()['frames']` from advancing. That freezes the dock's live image too. No in-tree consumer does this today: the camera dock reads `frames()[-1]` and the base `newPartialFrame` does nothing. The cost is latent, for the consumers the feature invites.
- **Importance:** 2. The cost is real but hypothetical until someone polls these methods on partials, and a one-line docstring warns them off.
- **Action:** fix
- **Solutions:**
  - **F2.1** Add a docstring note on `asArray()`, `asMetaArray()` and `frameTimes()`: while the task runs, each call rebuilds from every settled frame. Partial consumers should use `frames()` / `settlement()['frames']` and process only the frames that are new to them.
  - **F2.2** If a consumer needs the array live, keep the settled-prefix array and append only frames beyond it, using a capacity-doubling buffer. Settled frames never change, so the cached prefix stays valid.
