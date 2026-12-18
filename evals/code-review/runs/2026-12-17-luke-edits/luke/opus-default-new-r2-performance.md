# Performance review: claude/partial-task-results (175c16bf..84a26ece), in-scope paths

Sizes and rates assumed from the code and intent: DAQ records 0.2–10 s at 10–100 kHz, 1–8 channels per NI task (up to ~1M samples per channel); partials every 50 ms (TaskRunner lower bound `1/MAX_REPAINT_RATE`), programmatic consumers possibly 10 ms; camera up to ~100 fps (~1000 frames per 10 s run).

Overall: the data path costs no more than it needs to. Each sample is copied once from DAQmx into the run's raw buffer (`readInto`, `Val_GroupByScanNumber`, no intermediate buffer). Settled values are mapped into the result buffer once, incrementally (`ResultAccumulator._fill` only copies `[prev:n]`). Partial results wrap that buffer without copying it (`TaskResultArray`, `row()`, `xvals`). Exposure edges are scanned once per sample (`_ExposureEdges`). Compared with the base, the final DAQGeneric result does one copy fewer (it used to be `mapFromDaq` plus `np.concatenate` on every `getResult()` call), and repeated `getResult()` calls no longer recompute anything. I found nothing at importance 2 or above. One item at importance 1, with measurements, follows.

### F1. Each live-curve repaint redoes O(settled samples) work, so late repaints of long records cost ~11 ms per channel

- **Where:** acq4/util/live_curve.py:22–35 (`LiveCurve.show` → `curve.setData(x[:nSettled], y[:nSettled])`); caller acq4/devices/DAQGeneric/taskGUI.py `handlePartialResult` (out of scope, context only)
- **Scope:** in-diff
- **Problem:** Every throttled repaint gives pyqtgraph the whole settled prefix again. pyqtgraph then recomputes bounds (nanmin/nanmax over x and y), peak-downsamples the visible range (the whole prefix, because the x range is held at the full record), and rebuilds the path. Measured offscreen with this branch's `LiveCurve` (pyqtgraph 0.14.0dev0, acq4 env):
  - 200k-sample record: 2.0 / 3.7 / 6.7 ms per update at 10% / 50% / 100% settled. A 200-partial run costs about 0.7 s of GUI thread per channel.
  - 1M-sample record: 2.1 / 5.6 / 10.7 ms per update. About 3.4 ms of that is `setData`; the rest is drawing. A 200-partial run costs about 1.7 s per channel.
  - `skipFiniteCheck=True` saves only ~0.3 ms, so there is no cheap fix.

  The total over a run grows quadratically with record length. In practice `RepaintBudget` (idleFactor 2) caps live displays at about a third of the GUI thread, so the cost shows up as a falling live update rate on long, many-channel records (4 × 1M-sample channels near the end: ~45 ms per repaint, ~7 Hz), not as a frozen GUI. That is the degradation the budget was designed to give.
- **Importance:** 1 — bounded by the existing budget, no easy fix in pyqtgraph, and it only matters for long, high-rate, many-channel live views.
- **Action:** ignore
- **Solutions:**
  - **F1.1** Leave as is; the budget already turns the cost into fewer repaints.
  - **F1.2** If long-record live views ever feel sluggish, decimate the settled prefix incrementally (keep per-bin min/max of settled samples and append only the new bins), and plot that instead of the raw prefix. This makes each repaint O(new samples + pixels).

## Checked and not raised (negligible at the rates above)

- **Strided per-channel views (`raw.T`) feeding mapping and downsampling.** The raw buffer is `(nPts, nChans)` C-order, so each channel row is strided. Measured fill cost compared with contiguous rows: 4.5 vs 2.6 ms at 4 ch × 500k, 47 vs 15 ms at 8 ch × 1M, 119 vs 24 ms at 16 ch × 1M. It runs once per run, at the end or spread across chunks, and it is the price of the zero-copy chunked read.
- **`readInto` overheads.** It issues `GetTaskNumChans`, `SetReadRelativeTo` and `SetReadOffset` on every read. On a `DAQReadTimeout` (chunks longer than `_READ_TICK` = 0.1 s) it re-reads the partly delivered chunk. At a 20 Hz chunk rate this is microseconds and a few MB/s of memcpy.
- **`PartialRun` waking on its interval timer as well as on `notify()`.** Timer wakes with no new data cost one cheap `partialResult()` per device and are then dropped by the settlement comparison. With a camera they can roughly double emissions. Each emission is a few small objects plus one queued Qt signal, and dock repaints are throttled anyway.
- **Per-partial allocations.** Each partial allocates a `CameraTaskResult` and copies the frame list (`peekAtResult()[:]`, `frames()`). A `TaskResultArray` costs two axis dicts and no array copy. Both are O(frames) or O(1) per emission.
- **Camera live image.** `ImageView.setImage` auto-levels and recomputes the histogram on each throttled repaint. This is subsampled in pyqtgraph and charged to the budget through `liveDisplayWidgets()`.
- **Memory held between runs.** The raw buffers plus the result buffer are retained until the next `configure()`/`start()`. That is the same footprint as the base, where `SuperTask.result` plus the result MetaArray were retained.
