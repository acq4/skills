# Performance review — claude/partial-task-results (175c16bf..84a26ece)

Lens: performance. Sizes and rates assumed from the code and intent: records of 0.5–60 s at 10–200 kHz (so 5k–12M samples per channel), 1–4 input channels per DAQ task (sometimes up to 16), partial updates every 50 ms (the TaskRunner minimum, `1 / MAX_REPAINT_RATE`) or faster for programmatic consumers, dock repaints capped at 20 Hz and paced by `RepaintBudget` (idleFactor 2, so at most about 1/3 of the GUI thread).

The data path while the task runs does no repeated work. `SuperTask` reads each chunk once into the run's buffer. `DaqChannelAccumulator.update` and `ResultAccumulator._fill` each touch only new samples. `TaskResultArray` wraps the buffer without copying, and `row()` / `xvals()` return views. `_ExposureEdges` scans each exposure sample once. `getResult()` no longer recomputes the mapping and concatenation on every call. The only costs that grow with record length are the two below.

### F1. Each live-curve repaint costs time proportional to the settled length, so a run's total repaint cost grows with the square of the record length

- **Where:** acq4/util/live_curve.py:21–34; acq4/devices/DAQGeneric/DaqChannelGui.py:350–356; acq4/devices/DAQGeneric/taskGUI.py:137–142 (outside the paths in scope; this is the caller)
- **Scope:** in-diff
- **Problem:** `LiveCurve.show` calls `curve.setData(x[:nSettled], y[:nSettled])` on every throttled repaint. pyqtgraph then works through the whole settled prefix again each time: `_getArrayBounds` takes nanmin and nanmax of x and y, and `_getDisplayDataset` does the clip-to-view and peak downsampling. After that comes `drawPath`. Settled values never change (the change's own contract), but each repaint still rescans everything settled so far.
  - Measured offscreen with this branch's `LiveCurve` (acq4 env, 200 updates, per channel, near the end of the record):
    - 100k samples: about 0.5 ms for setData and 3.4 ms for the paint.
    - 1M samples (10 s at 100 kHz): about 4.2 ms setData and 4.2 ms paint.
    - 5M samples (for example 50 s at 100 kHz): about 23 ms setData and 5 ms paint.
  - `RepaintBudget` keeps this from freezing the GUI. Instead the update rate falls: a MultiClamp dock (primary trace) plus two DAQGeneric input channels at 5M samples costs about 85 ms per repaint round. The budget then allows about 4 repaints per second, using about a third of the GUI thread for the rest of the run.
  - The dock also redraws a channel whose settlement has not changed. `PartialRun.emit` sends every device's result whenever any device changed (for example new camera frames), and `handlePartialResult` → `showLiveData` → `setData` repeats the full rescan.
  - At typical patch-clamp sizes (≤500k samples) each repaint costs a few milliseconds, so this mostly affects long, high-rate records.
- **Importance:** 2 — bounded by the repaint budget and small at typical sizes, but on long records the live display degrades to a few updates per second.
- **Action:** fix
- **Solutions:**
  - **F1.1** Have `LiveCurve` keep an append-only min/max envelope of the settled samples over a fixed number of bins across the record (a few thousand). Fold in only the samples from the last shown `nSettled` up to the new one, and plot the envelope with pyqtgraph's own downsampling and clipping turned off. Each repaint then costs time proportional to the bin count, not the record length. This relies on settled values being final, which the change already guarantees. It is the only option that removes the cost that grows with record length. The cost: while the run is going, zooming in shows the envelope rather than the raw samples, and the final plot replaces it anyway.
  - **F1.2** In `LiveCurve.show`, return early when `nSettled` equals the count already shown. This removes only the redundant redraws when another device changed. Repaints that do have new samples keep the full rescan, so this is a partial fix rather than an alternative to F1.1.

### F2. Input data is now stored interleaved by scan on every task, which makes per-channel processing up to 6× slower for DAQ tasks with many channels

- **Where:** acq4/drivers/nidaq/SuperTask.py:250–257 (`_allocateRaw`), 272–281 (`rawChannelData`), 414–429 (`read` returns `raw.T`)
- **Scope:** in-diff
- **Problem:** `_allocateRaw` gives every input task a `(nPts, nChans)` buffer read with `Val_GroupByScanNumber`. This also applies to the default path with no `updateInterval`, where the whole record is read once at the end.
  - Every per-channel consumer therefore gets a strided column view: `DaqChannelAccumulator.update` / `meanDownsample`, `ResultAccumulator._fill`'s `mapping(settled[...])`, and `getData()`'s `data` without downsampling. Each channel pass reads the whole interleaved buffer.
  - Measured map-and-copy into a contiguous row for 2M samples per channel, strided vs. contiguous:
    - 2 channels: 6 ms vs. 4 ms.
    - 4 channels: 18 ms vs. 11 ms.
    - 8 channels: 61 ms vs. 21 ms.
    - 16 channels: 216 ms vs. 36 ms.
  - The cost lands once per task, at `getResult()` before the data is stored, or spread over the chunks when partial results are on. It is negligible for the usual 1–4 channels and becomes noticeable only on wide, long records.
  - The interleaved layout is what lets a chunk be read at an offset straight into the buffer without a copy. The whole-record read does not need it.
- **Importance:** 1 — real, but negligible at typical channel counts.
- **Action:** ignore
- **Solutions:**
  - **F2.1** When no chunk handler is set, allocate `(nChans, nPts)` and read the whole record with `Val_GroupByChannel`, so the default path keeps contiguous per-channel rows as before. The cost is a second buffer layout to maintain in `SuperTask` and the accumulators.
