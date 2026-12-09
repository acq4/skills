# Performance review: acq4/devices/Camera/Camera.py (mini-rig 175c16bf..claude/partial-task-results 8fe76c61)

Rates assumed: partials every 10–50 ms over runs of about 10 s, so 200 to 1000 calls to `CameraTask.partialResult()`. The camera runs at 10 to a few hundred fps, so up to a few thousand frames, at 0.25–2 MiB each. Exposure is sampled at about 10 kHz.

Per partial, the reader thread copies the frame list twice (`peekAtResult()` and then `arrived[:n]`), runs incremental exposure-edge detection over only the samples settled since the last call (`_ExposureEdges.update`), and does a bisect. At these rates all of that totals well under a millisecond per second of acquisition. The final `getResult()` adds one O(frames) identity check (`_isPrefixOf`). Runs with no `updateInterval` do no extra work. Only one item is worth reporting:

### F1. Every partial that adds a frame clears the image-stack caches, so reading the stack on each partial costs time quadratic in frame count

- **Where:** acq4/devices/Camera/Camera.py:927–947 (`_clearCaches`, `_updatePartial`), 979–1002 (`asArray`, `asMetaArray`), 1008–1092 (`frameTimes`)
- **Scope:** in-diff
- **Problem:** The live `CameraTaskResult` is handed to analysis modules and programmatic partial-result handlers. Its whole-stack accessors are `asArray()`, `asMetaArray()` and `frameTimes()`. `_updatePartial` drops all three caches whenever a frame settles, which at normal frame rates is every partial. The next call then re-concatenates every settled frame and rescans the whole exposure row, all while holding `self.lock`. A consumer that reads the stack on each partial therefore copies about P × F/2 frames per run (P partials, F frames).
  - Worked case: 512×512 uint16 frames at 100 fps for 10 s, with 50 ms partials. That is about 200 rebuilds averaging 250 MiB each, so roughly 50 GB of copying and allocation. Each rebuild takes tens of ms, so a GUI-thread consumer falls behind the 20 Hz partial stream.
  - Lock contention: `_updatePartial` only uses `tryLock()`. While a rebuild holds the lock, settlement updates are skipped and `settlement()['frames']` stalls.
  - No consumer in the tree does this today. The camera dock reads only `frames()[-1]`, and `asMetaArray()`, `asArray()` and the Scanner GUI are called only on final results. So the cost is latent, but the PR advertises this object as the API for live consumers.
- **Importance:** 2 — real cost only for a consumer that reads the whole stack per partial, which no current caller does; a docstring would steer users away from it.
- **Action:** fix
- **Solutions:**
  - **F1.1** In the `asArray`/`asMetaArray` docstrings, say that on an incomplete result they rebuild from every settled frame on each call. Point live consumers to `frames()` (the newest frame) instead.
  - **F1.2** If live whole-stack access becomes a real need, keep `_arr` and extend it only with the newly settled frames rather than clearing it in `_updatePartial`. One way is a buffer preallocated from the expected frame count that doubles when full.
