# Correctness review: acq4/devices/Camera/Camera.py

Change: `mini-rig` 175c16bf4865ef90eb7ad8f97aedd5739e20091d .. `claude/partial-task-results` 8fe76c61063b6a874f7cd31ecf585bdf91723002, limited to `acq4/devices/Camera/Camera.py`. To check how the code is called, I also read the code around it: `ResultAccumulator`, `DaqChannelAccumulator`, `NiDAQTask._onChunk`/`_configureChunks`, `SuperTask.start`, `Manager.Task.emitPartialResults`/`settleSpecs`, TaskRunner's `partialUpdateReport`, the camera dock, `FrameAcquisitionFuture`, and the camera tests.

### F1. Camera says frames update live even when nothing in the task will drive partial results, so TaskRunner's `!` stays hidden

- **Where:** acq4/devices/Camera/Camera.py:818–828 (`settleSpecs`), 793–797 (`partialResult` docstring admits there are no partials without buffered DAQ channels); acq4/drivers/nidaq/SuperTask.py:346 (reader thread starts only if there are input buffers); acq4/devices/NiDAQ/nidaq.py:253–268, 322–324 (DAQ declares `''` only when interval >= duration); acq4/modules/TaskRunner/TaskRunner.py:45–47 (report only when some spec has `updates == False`); acq4/devices/Camera/tests/test_camera_partial_results.py:187 (tests this case as "updates, 0 s lag")
- **Scope:** in-diff
- **Problem:** Unless the acquisition is fixed-count, `settleSpecs()` always gives `frames` a finite delay: 0.0 "camera timestamps", or the exposure channel's delay. Camera partials only happen when some NI-DAQ input chunk calls `Task.emitPartialResults()`. `SuperTask.start` creates the reader thread only when `self.raw` is non-empty, which means only when there are ai/di channels. Take a task with no recorded DAQ input. Examples: a camera triggered by a DAQ digital output with the exposure line not recorded, or a camera-only protocol. In that task `partialResult()` is never called. NiDAQ also declares nothing, because its `''` spec is set only when the chunk would be at least as long as the record. So every declared spec says "updates", `partialUpdateReport` returns `''`, and the red `!` stays hidden. The user turned on "Update every" and gets no live frames and no explanation. The `!` exists for exactly this case. There is a related case: when NiDAQ does declare `''` as inf (interval >= duration), the report still lists `Camera frames: … expected lag`, which contradicts the DAQ line.
- **Importance:** 3 — the TaskRunner "Update every" warning stays silent on a plausible DAQ-triggered camera setup.
- **Action:** fix
- **Solutions:**
  - **F1.1** In `Manager.Task.settleSpecs()`, check whether any DAQ device in the task will run a chunk reader (input channels present and chunking configured). If none will, report every component as not updating, with a reason like "no recorded DAQ input drives updates". Also have NiDAQ declare `''` as inf when it has no input channels.
  - **F1.2** Narrower and conservative: in `CameraTask.settleSpecs()`, when `DAQGenericTask.settleSpecs(self)` has no input channel, give `frames` `SettleSpec(math.inf, "updates only while a DAQ input is recorded")`. This can under-report when another device's inputs drive the partials.

### F2. The frames' declared settle delay is much shorter than when frames actually appear

- **Where:** acq4/devices/Camera/Camera.py:823–828, 839–851, 901–903 (a frame settles only after its pulse's falling edge has settled and the frame has arrived); 1333–1356 (`FrameAcquisitionFuture._monitorAcquisition` sleeps 0.1 s whenever its queue is empty); 1368–1369 (`peekAtResult` sees only frames the monitor has collected)
- **Scope:** in-diff
- **Problem:** TaskRunner prints `updateInterval + delay` as "expected lag".
  - **Precise timing:** the delay is only the exposure channel's downsampling delay. But a frame counts only after its exposure pulse has ended, that falling edge has reached settled DAQ data, and the frame has arrived after readout. So the real lag is longer by at least the exposure time plus readout. For a 200 ms exposure at 50 ms updates, the report says about 50 ms.
  - **Camera-timestamp mode:** the delay is 0.0. But frames reach `peekAtResult()` only when the monitor thread wakes, and it sleeps 100 ms each time the queue runs dry. Frames therefore publish in batches about every 100 ms, plus transfer time.

  This only affects what the report says, and the report is shown only when some component won't update or there are errors. Settled values stay correct.
- **Importance:** 2 — misleading lag text in a report that appears only sometimes.
- **Action:** fix
- **Solutions:**
  - **F2.1** Add the camera's configured exposure time and the monitor's 0.1 s poll to the `frames` delay, or say in the reason that the figure is a lower bound.

### F3. If the final frames don't extend the partial ones, `getResult()` returns a different object with only a warning, against the PR's loud-failure contract

- **Where:** acq4/devices/Camera/Camera.py:775–783; acq4/devices/Camera/tests/test_camera_partial_results.py:310–318 (tests this behaviour)
- **Scope:** in-diff
- **Problem:** The PR says that on any such disagreement, `getResult()` "logs and raises instead of returning a different object". `ResultAccumulator` does raise. The camera instead logs a warning and builds a new `CameraTaskResult`. Anyone holding the partial object (handlers, programmatic consumers waiting on `isComplete()`) keeps an object that never completes, while the stored result is different. With today's futures this path can't be reached: `peekAtResult()` copies the same list that `wait()` returns, and the fixed-count future never shows frames early. So the cost is an inconsistent contract and a test that makes the inconsistency official, not wrong data.
- **Importance:** 2 — the code contradicts the stated contract, but the path can't currently be reached.
- **Action:** ask_human
- **Solutions:**
  - **F3.1** Log an error and raise `RuntimeError`, as `ResultAccumulator._fail` does, and update the test.
  - **F3.2** Keep it, and document the camera exception in the partial-result contract.

### F4. The `_ExposureEdges` docstring says it uses `frameTimes()`'s off-edge rule; `frameTimes()` uses a different (buggy) one

- **Where:** acq4/devices/Camera/Camera.py:865–872, 895; compare 1043–1049
- **Scope:** in-diff (docstring); outside-diff (the `frameTimes()` line)
- **Problem:** The docstring says it follows `frameTimes()`'s edge rule, with an off-edge being a drop of more than 0.5. Only the on-edge rule matches. `frameTimes()` finds off-edges with `np.argwhere(exd < 0.5)`, which matches every sample that isn't a rise, so `offTimes` is almost every sample. Frame times depend only on on-edges, and `offTimes` feeds only `txLen`/`expLen`, which are never used. So settled-equals-final still holds. The risk is a maintainer trusting the docstring and "aligning" one rule with the other. The unused `.mean()` calls also produce the "Mean of empty slice" / divide-by-zero RuntimeWarnings on short traces. Both camera test modules hide those with an autouse `simplefilter('ignore', RuntimeWarning)`, and partials make short traces routine.
- **Importance:** 2 — a false claim about a correctness-relevant rule; harmless today.
- **Action:** fix
- **Solutions:**
  - **F4.1** Reword: "On-edges follow `frameTimes()`'s rule (int32 rise of more than 0.5; with *startsHigh*, sample 0 if above 0.5). A pulse is complete once a falling edge (a drop of more than 0.5) follows it."
  - **F4.2** (outside-diff, optional) Remove the unused `txLen`/`expLen`/`offTimes` from `frameTimes()`, or change the test to `exd < -0.5`. Then the RuntimeWarning suppression in the camera tests can go.

## Notes

- **Checked and found correct:**
  - The partial frame-count rule and `frameTimes()`'s frame-to-pulse mapping. For the first n settled frames, the on-edge indices, the startsHigh handling and the time-axis arithmetic are the same in the partial and the final result. The partial time axis comes from `accs[0].outputRate` / `numOutput`, which equal the final `meta['rate']` / `numPts`.
  - The prefix property with the real `FrameAcquisitionFuture`.
  - Lock order (`_partialLock`, then the accumulator `_lock`, then `result.lock` with tryLock): no inversion.
  - The double-checked `_resultComplete`.
  - The ordering between DAQ settlement writes and reads.
  - Per-partial cost: two list copies of at most a few thousand frames, plus incremental edge scanning. Negligible.
- **Tests not run here:** this environment has no PyQt5 and no installed `gentletask`. With PyQt6, pyqtgraph's `Mutex(recursive=True)` fails (`QMutex.Recursive` doesn't exist), so 34 of the camera tests failed and 9 errored at `CameraTaskResult` construction. That is an environment problem; the base code uses the same Mutex. The findings come from reading the code.
