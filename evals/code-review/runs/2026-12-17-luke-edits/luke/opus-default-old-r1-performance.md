# Performance review: claude/partial-task-results (175c16bf..84a26ece)

Lens: performance. Sizes and rates assumed from the code and the stated intent: records of 0.5–10 s at 10–100 kHz (5k–1M samples per channel), a few to ~16 DAQ channels, updates every 50 ms (the GUI minimum and default), so 20 partials/s. Camera runs: tens to thousands of frames.

What holds up well, and is left out below: settled values are mapped and copied into the result buffer once per chunk (`ResultAccumulator._fill`). Partial results wrap that buffer without copying it, and MetaArray's constructor does not copy the Time axis. Exposure-edge detection is incremental (`_ExposureEdges`). The emitter skips emissions whose settlement did not change. Repaints are paced by a shared GUI-time budget. Runs without `updateInterval` do about the same work as before: one read, one mapping copy, one buffer copy, the same as the old map plus concatenate. Per-chunk DAQmx property calls, re-reads after a read timeout, and list copies of camera frames per emission are negligible at these rates.

### F1. The chunk reader sits inside a blocking DAQmx read for the whole run, which may keep a CPU core busy

- **Where:** acq4/drivers/nidaq/SuperTask.py:18, 356–388 (`_READ_TICK`, `_readChunks`). The read itself is in acq4/drivers/nidaq/nidaq.py:322–345 (`readInto`), which is outside the listed paths but in the diff.
- **Scope:** in-diff
- **Problem:** Before this change, input tasks were read once, after `isDone()`, when every sample was already in the buffer, so no thread waited inside DAQmx during acquisition. Now, whenever `updateInterval` is set, the reader thread is almost always inside `DAQmxRead*`, waiting for samples that have not arrived yet: each call waits up to 0.1 s, then the loop retries. How DAQmx waits depends on the task's Read "Wait Mode" property, which this code never sets. Its modes are Wait For Interrupt, Poll ("as fast as possible"), Yield ("repeatedly check … yield control to other threads after each check") and Sleep ([NI docs](https://documentation.help/NI-DAQmx-Properties/attr2232.html)). In an [NI forum thread](https://forums.ni.com/t5/Multifunction-DAQ/NI-DAQmx-8-3-and-CPU-usage/td-p/462448), NI support says that before Sleep mode existed, "the CPU was maxed out even at extremely slow sampling rates" while a read waited for data. [INFERENCE] If the default mode is Poll or Yield on the rig's driver, every partial-result run keeps one core busy from start to end (a 10 s run means 10 s of one core) without any data to process. The rig test reports latency (4–7 ms median) but not CPU load, and a low wake-up latency fits a polling wait. On a rig PC that is also running camera acquisition, the GUI and analysis, this competes with them for the whole run. It is not confirmed: the default wait mode was not checked, and nothing here was measured on hardware.
- **Importance:** 3 — possibly a full core for the length of every live-updating run, on the same machine as the camera, GUI and analysis; unconfirmed, and cheap to check.
- **Action:** fix
- **Solutions:**
  - **F1.1** Measure the reader thread's CPU time during a 10 s run on the rig at 50 ms updates. If it is high, set `ReadWaitMode = Val_Sleep` with `ReadSleepTime` around 1 ms on the input tasks when a chunk handler is set (`SetReadWaitMode`/`SetReadSleepTime` in `setChunkHandler` or `start`).
  - **F1.2** Stop waiting inside DAQmx: compare `GetReadTotalSampPerChanAcquired` with the chunk target, `Event.wait()` on the stop event between checks (for example for a quarter of the chunk period), and call `readInto` only for samples already acquired. This also frees DAQmx's per-task lock, so `IsTaskDone` from the task thread no longer waits on the reader (the known limit stated in the description).

### F2. Each live-curve repaint costs time proportional to the whole settled prefix, so long, fast records get choppy updates

- **Where:** acq4/util/live_curve.py:21–34 (`LiveCurve.show`), acq4/devices/DAQGeneric/DaqChannelGui.py:350–356 (`showLiveData`). The caller is acq4/devices/DAQGeneric/taskGUI.py:137–142, outside the listed paths.
- **Scope:** in-diff
- **Problem:** Every repaint calls `curve.setData(x[:nSettled], y[:nSettled])`. Because `LiveCurve` holds the x range at the whole record, `clipToView` drops nothing, and pyqtgraph redoes the finiteness scan, the bounds and the peak downsampling over the whole prefix. Only the newest chunk is new, but each repaint processes all of it. Measured here with pyqtgraph 0.14.0dev0, offscreen, one 800×400 plot, setData plus processEvents plus grab: 1.3 ms at 50k samples, 3.8 ms at 250k, 6.3 ms at 500k and 11.7 ms at 1M. A 10 s, 100 kHz record with 4 displayed channels costs about 45 ms per repaint near the end of the run. `RepaintBudget` (idleFactor 2) keeps the GUI responsive, but it does so by dropping the effective rate from 20 Hz to about 7 Hz. Over the run the total work grows with the square of the record length. Typical patch-clamp records (20 kHz, ≤1 s, ≤50k points, about 1 ms) are unaffected.
- **Importance:** 2 — limited by the budget and visible only on long, fast records with several channels shown, where the live view becomes choppy.
- **Action:** ignore
- **Solutions:**
  - **F2.1** The plot's x range is fixed at the whole record while the live curve is shown, so the peak-decimation bin width is fixed for the run. Keep a per-channel decimated (min/max per bin) array, extend it from only the newly settled samples, and give the curve that array with downsampling off. Each repaint then costs O(plot width) instead of O(nSettled).
  - **F2.2** Leave it as it is and rely on the budget. Note in `LiveCurve`'s docstring that repaint cost grows with the record.

### F3. Nothing bounds `updateInterval` from below for programmatic tasks, so a tiny interval turns the reader and emitter into busy loops

- **Where:** acq4/Manager.py:1358–1363 (`Task.updateInterval`). The chunk size it feeds is computed in acq4/devices/NiDAQ/nidaq.py:218–232 (`_chunkSize`, `_onChunk`), outside the listed paths.
- **Scope:** in-diff
- **Problem:** The TaskRunner spin box enforces a 50 ms minimum, but `Task.updateInterval()` accepts any positive value from `protocol['updateInterval']`, and `_chunkSize` rounds it up only to one downsampling bin. A programmatic consumer asking for 0.1 ms at 50 kHz gets 5-sample chunks, about 10,000 per second. Each chunk runs a Python loop iteration, five DAQmx calls (`GetTaskNumChans`, `taskType`, `SetReadRelativeTo`, `SetReadOffset`, the read), every input accumulator's update, and a notify that wakes the emitter, which then builds every device's partial result and calls the handlers. [INFERENCE] At tens of µs or more per chunk, the reader cannot keep up and runs flat out, holding the GIL for much of the run and starving the GUI thread and other Python threads. No data is lost, because the finite buffer and the final `read()` catch up, but the cost lasts the whole run and is not visible to the caller.
- **Importance:** 2 — only programmatic callers can reach it, but the API invites it and the failure is a silent CPU and GIL drain.
- **Action:** fix
- **Solutions:**
  - **F3.1** Enforce the GUI's floor in the core: have `Task.updateInterval()` clamp to a minimum (for example 10 ms, or the same 50 ms), or have `_chunkSize` enforce a minimum number of samples per chunk, and document the floor in `addPartialResultHandler`.
  - **F3.2** Raise `ValueError` at task creation for an interval below the floor, in keeping with AGENTS.md's preference for loud failures.
