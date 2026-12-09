# Bugs lens review: acq4/devices/Camera/Camera.py (mini-rig 175c16bf..claude/partial-task-results 8fe76c61)

No findings worth raising.

I traced each changed hunk against its callers and callees:

- `CameraTask.getResult()` and `partialResult()`: the `_partialLock` use cannot deadlock. `partialResult` only try-acquires it and then try-locks the result. `getResult` takes it only after `DAQGenericTask.getResult()`, i.e. after the DAQ reader has been joined. If `getResult` fails before `_resultComplete` is set, a retry still works.
- `_isPrefixOf`: the future's `_frames` list is append-only and `peekAtResult()` returns a copy. Partial frames are therefore always a prefix of the final frames. If they ever were not, the code logs a warning and returns a new object.
- `_ExposureEdges.update()`: the incremental on-edge and off-edge indices match the whole-array rule in `_computeFrameTimes`. I checked the first-chunk and later-chunk offsets, the `startsHigh` case, and the int32 truncation. `completePulses()` is conservative: it counts on-edges before the last off-edge.
- Frame times of settled frames in `_computeFrameTimes`: `_settledFrameCount` caps the settled frames at the number of completed pulses. Settled frames therefore take their times from `onTimes[i]`, and the extrapolation branch never touches them. A partial read of the unsettled tail of the exposure row, written in place by the reader, can only add on-edges after the settled ones. Cached frame times are cleared whenever the frame count grows.
- `_preciseTimingApplies()` repeats the trigger-mode condition of `_computeFrameTimes`, so the settle rule matches the final computation.
- `partialResult()` guards: `_future is None` (before `start()` for fixed-count acquisitions), `peekAtResult` missing (fixed-count futures), and `daqResult is None` (no buffered channels) are all handled.

Residual notes, none worth acting on (importance 1):

- `_updatePartial` is skipped when a consumer holds `result.lock`, for example during `asMetaArray` or `frameTimes`. That partial only lags, and the next partial or `_finish` catches up.
- `partialResult()` can return `None` before the result object exists. Handlers have to cope with that, and the docstring says so.
