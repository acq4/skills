# Performance review: acq4/devices/Camera/Camera.py (mini-rig 175c16bf..claude/partial-task-results 8fe76c61)

No findings.

## Sizes and rates assumed

- `CameraTask.partialResult()` runs once per DAQ chunk on the reader thread: every 10 to 50 ms over runs of about 10 s, so roughly 200 to 1000 calls.
- Frame counts: tens to a few thousand frames per run (for example 100 fps for 10 s is 1000 frames).
- Exposure channel: one row of the DAQ result, of which each chunk settles a few hundred to a few thousand new samples.

## Hot-path costs checked (all negligible at these rates)

- `_ExposureEdges.update` (Camera.py ~882–899) is incremental. Each call scans only the newly settled samples `[_scanned, nSettled)`, and `completePulses()` is a bisect. `daqResult.asarray()` returns the backing array, and the `TaskResultArray` is filled in place, so it is the same object on every call. Total edge-detection work over a run is linear in the number of samples.
- `partialResult()` copies the frame list once in `peekAtResult()` and once in `arrived[:n]`, both shallow lists of references. At 1000 frames and 200 partials that comes to about 400k pointer copies per run, a few milliseconds in total.
- `_updatePartial` drops the cached array and frame times only when the settled frame count grows or the DAQ result object changes. The DAQ result object stays the same while the task runs. During the run the camera dock reads only `frames()[-1]`, keyed on `(id, settled count)` and throttled to about 20 Hz. Nothing calls `asArray()` or `frameTimes()` per partial, so the drop never forces repeated full concatenation. `AnalysisModule.newPartialFrame` has no override that would do so.
- The `_partialLock` acquire is non-blocking, so a busy `getResult()` makes the reader skip the update rather than stall. `getResult()` calls `_isPrefixOf` once, which is O(frames).
- `frameTimes()` now holds `self.lock` for the whole computation. It runs once per final result, and `_updatePartial` uses `tryLock`, so the reader thread never waits on it.
