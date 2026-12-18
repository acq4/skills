# Performance review: claude/partial-task-results (175c16bf..84a26ece)

Lens: performance. I estimated sizes and rates from the code and the stated intent: updates every 10–50 ms. Records run from 10 s at 50 kHz (500 k samples per channel) up to about 60 s at 100 kHz (6 M samples), with 1–8 AI channels on a task.

I found nothing important. The hot paths are incremental where they need to be:
- `DaqChannelAccumulator.update` downsamples only the new bins.
- `ResultAccumulator._fill` maps and copies only newly settled values.
- `_ExposureEdges` scans each exposure sample once.
- Each partial `TaskResultArray` wraps the shared buffer without copying. `MetaArray.__init__` / `checkInfo` keeps the passed `ndarray` and the Time `values` array by reference; I checked this in `/home/martin/src/acq4/metaarray`.
- `xvals('Time')` and `row()` return views.
- The final `getResult()` path does the same number of copies as the old code: one mapped copy into the result buffer.
- The emitter merges wakes and skips emissions whose settlement did not change.
- `RepaintThrottle` and `RepaintBudget` keep only the newest repaint and cap the GUI time spent on live displays.

The two items below are minor.

### F1. Aborting a task with partial results on lets the DAQ outputs run for up to 100 ms more than before

- **Where:** acq4/drivers/nidaq/SuperTask.py:18, 356–388, 431–458 (`_READ_TICK`, `_readChunks`, `stop()` → `_joinReader()`)
- **Scope:** in-diff
- **Problem:** `stop()` first joins the reader, then stops and unreserves the NI tasks. The reader only notices the stop request between reads. Each read is a blocking `readInto(..., _READ_TICK)` that returns when its chunk is acquired or after 0.1 s. So during a run with `updateInterval` set, `stop(abort=True)`, including `Manager.abortAllTasks()`, waits up to about 100 ms plus one chunk-handler call before any NI task is stopped. Meanwhile the AO/DO command waveforms, such as a stimulus or a shutter/laser command, keep playing. Before this change, abort went straight to `DAQmxStopTask`. The PR description measured abort joins of ≤ 163 ms. Without `updateInterval` there is no reader, and abort is as fast as before.

  A shorter tick costs almost nothing. One `readInto` is four DAQmx calls: `GetTaskNumChans`, `SetReadRelativeTo`, `SetReadOffset` and the read. At a 20 ms tick that is about 200 cheap calls per second while waiting.

  [INFERENCE] A timed-out read also returns the samples it did get, and the retry re-reads them from the same offset. At a shorter tick, chunks longer than the tick are therefore re-copied more often. Even a 1 s chunk at 100 kHz × 8 channels re-copies only tens of MB/s, which is negligible.
- **Importance:** 2 — a latency and output-overrun cost, only while partial results are on, and bounded at about 0.1 s.
- **Action:** fix
- **Solutions:**
  - **F1.1** Lower `_READ_TICK` to about 10–20 ms, which bounds the extra abort delay at that value. Optionally, cap each read at one tick's worth of samples and advance `samplesRead` after each piece, so a timed-out read never re-copies.
  - **F1.2** [INFERENCE: needs checking against NI-DAQmx threading behaviour on the rig] On `abort`, issue `DAQmxStopTask` / `TaskControl(Abort)` before joining the reader, if DAQmx makes a blocking read in another thread return early when its task is stopped. Join afterwards and treat the reader's resulting read error as expected on abort.

### F2. Each live-curve repaint costs time proportional to the settled length of the record, so long fast records get few live updates

- **Where:** acq4/util/live_curve.py:21–34 (`LiveCurve.show` → `curve.setData(x[:nSettled], y[:nSettled])`); called per input channel from acq4/devices/DAQGeneric/DaqChannelGui.py:350–356 (`showLiveData`)
- **Scope:** in-diff
- **Problem:** Each repaint hands pyqtgraph the whole settled prefix. pyqtgraph then reruns clip-to-view, auto peak downsampling and bounds over all of it. Clip-to-view removes nothing, because the x range is deliberately held at the full record.

  I measured `show()` plus one repaint, using offscreen Qt with pyqtgraph in the `acq4` conda env:

  | Settled samples | Time per curve |
  | --- | --- |
  | 500 k | ~3–4 ms |
  | 2 M | ~10–14 ms |
  | 6 M | ~22–31 ms |

  `RepaintBudget` keeps this from saturating the GUI thread, and that design is sound. The cost shows up instead as fewer live updates. A MultiClamp dock plus a couple of DAQGeneric channels on a 60 s, 100 kHz record would cost roughly 100 ms per repaint frame late in the run. With `idleFactor=2`, that falls from the intended ~20 Hz to about 3 Hz. Total work over a run grows with the square of the record length. For the typical 10 s / 50 kHz case the cost is small (≤ 4 ms per curve).
- **Importance:** 2 — degrades only for long, fast records, gracefully, and needs a non-trivial change to avoid.
- **Action:** ignore
- **Solutions:**
  - **F2.1** Keep a per-curve peak-decimated envelope that is extended only by newly settled bins. Hand pyqtgraph that envelope, with `setDownsampling` off, so each repaint costs time in proportion to the screen width rather than to the record. Switch to full resolution only for the final plot.
  - **F2.2** Accept it as is. `RepaintBudget` already makes the slowdown graceful, and the typical sizes are cheap.

## Considered and not raised

These are negligible at the rates above, or are already acknowledged by the author:
- Copying the frame list in `Camera.partialResult` (`peekAtResult()[:]`) and in the dock's `frames()`.
- `np.concatenate` of the onset array as new edges arrive.
- `_PaintTimer`'s permanent Python event filter on the dock viewports.
- `WidgetGroup.state()` called on each live repaint.
- `SuperTask.getResult` now returning `raw.T`: strided per-channel rows, read once by the mapping and downsampling.
- Per-run thread creation.
- Polling DAQmx reads while waiting for a trigger.
- `IsTaskDone` being serialized behind the reader's read. The reader exits as soon as the last chunk is read, so end-of-task detection is not delayed past the end of acquisition.
