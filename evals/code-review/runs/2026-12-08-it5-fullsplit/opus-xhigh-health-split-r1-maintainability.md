# Maintainability review: acq4/devices/Camera/Camera.py

- Base: mini-rig @ 175c16bf4865ef90eb7ad8f97aedd5739e20091d
- Head: claude/partial-task-results @ 8fe76c61063b6a874f7cd31ecf585bdf91723002
- Lens: maintainability (misleading names, comments that restate code or claim unchecked things, silent errors and fallbacks, dead code)
- Line numbers are from the head revision.

### F1. getResult() quietly hands back a different object, though three docstrings say it never does

- **Where:** acq4/devices/Camera/Camera.py:764–791 (warning at 778), 765 (getResult docstring), 906–911 (CameraTaskResult class docstring); for comparison, acq4/devices/DAQGeneric/resultAccumulator.py `getResult`/`_fail`, and acq4/devices/Device.py `DeviceTask.partialResult` docstring
- **Scope:** in-diff
- **Problem:** If the final frame list does not begin with the frames already published, `getResult()` logs a warning and builds a new `CameraTaskResult`. Three places tell the reader this cannot happen: getResult's docstring ("the object partialResult() returned, if any"), the class docstring ("getResult() completes the same object"), and `DeviceTask.partialResult` ("Return the object getResult() will return"). The DAQ half of the same feature treats the matching case as an error: `ResultAccumulator.getResult` logs an error and raises `RuntimeError`, and the PR description promises that behaviour from every `getResult()` ("logs and raises instead of returning a different object"). So anyone holding the partial (a partial-result handler, an analysis module) keeps an object whose `isComplete()` never turns True and whose frames stop at the last partial. The only trace is a warning-level line that reads as routine. With the real `FrameAcquisitionFuture` the published frames are always a prefix of the resolved list, because `peekAtResult()` copies the same `_frames` list that `resolve()` returns. That makes this a can't-happen branch whose handling contradicts the documented contract, and a maintainer who trusts the docstrings will build on an identity guarantee that this branch breaks. `test_final_frames_that_do_not_extend_the_partial_give_a_new_object` pins the divergent behaviour.
- **Importance:** 3 — the PR's central invariant ("the partial result *is* the final result", "loud failures") is contradicted on purpose in one device, and only the code says so, not the docs.
- **Action:** fix
- **Solutions:**
  - **F1.1** Do what the DAQ side does: log an error and raise `RuntimeError`, after the camera stop/restart block so the device is still restored, and update the test to match.
  - **F1.2** If a fresh object is the intended recovery, say so in getResult's and CameraTaskResult's docstrings, log at error level, and finish or flag the abandoned partial so nobody holding it waits forever on `isComplete()`.

### F2. The settlement code copies frameTimes()' rules by hand, and its docstrings claim a match that is already wrong

- **Where:** acq4/devices/Camera/Camera.py:865–871 (`_ExposureEdges` docstring), 831–837 (`_preciseTimingApplies`), 839–852 (`_settledFrameCount`), against 1041–1049 and 1057–1059 (`_computeFrameTimes` edge and trigger logic); acq4/devices/Camera/tests/test_camera_partial_results.py:31–43 (`completePulses`)
- **Scope:** in-diff
- **Problem:** `_ExposureEdges` says it "Uses CameraTaskResult.frameTimes()' edge rule: … (an off-edge, less by more than 0.5)". frameTimes() has no such rule: its off-edge test is `exd < 0.5` (line 1048), which matches every sample that does not rise, and its result (`offTimes`) only feeds `txLen`/`expLen`, which are never used. `_preciseTimingApplies` claims to mirror when frameTimes() "will take frame times from the exposure channel", but it restates the trigger condition from 1057–1059 by hand and swaps `hasColumn('exposure')` for `'exposure' in bufferedChannels`. Nothing links the copies. The tests compare settled counts with `completePulses()`, a third hand-written copy with the same "frameTimes() would see" claim, not with frameTimes() itself. Readers will believe the frame counting and frame timing share one rule. If someone changes frameTimes(), for instance making the Normal-mode branch at 1057–1063 use exposure pulses as its comment suggests, or adjusting the edge threshold, the settlement code keeps the old rule. Partial frames then go out with times that change at the end, which breaks "settled means final", and no test compares the two rules.
- **Importance:** 3 — a false docstring on the code that decides what counts as final, plus a hand-kept duplicate whose drift no test catches.
- **Action:** fix
- **Solutions:**
  - **F2.1** Fix `_ExposureEdges`' docstring: only the on-edge rule and the starts-high first-sample rule match frameTimes(). The falling-edge rule belongs to this class, since frameTimes() uses no off-edges to compute frame times.
  - **F2.2** Put the shared facts in one place, e.g. a module-level helper for "frame times come from exposure pulses" (the trigger condition) and a named 0.5 edge threshold, used by both `_computeFrameTimes()` and the settlement code.
  - **F2.3** (outside-diff) Delete frameTimes()' unused `offTimes`/`txLen`/`expLen` (1048–1055). That removes the rule the docstring gets wrong, plus the empty-slice RuntimeWarnings that the new tests silence for the whole module with `_quietMeans`. Such warnings now come up whenever someone calls `frameTimes()`/`asMetaArray()` on an early partial.

### F3. Whether partial frames exist depends on an attribute check, not on fixedFrameCount

- **Where:** acq4/devices/Camera/Camera.py:809–811
- **Scope:** in-diff
- **Problem:** `partialResult()` decides whether it can peek at frames by checking `getattr(self._future, "peekAtResult", None)`. The real distinction is `self.fixedFrameCount`. `configure()`/`start()` use it to pick the future type, and `settleSpecs()` uses it to declare that frames won't update. If `FrameAcquisitionFuture.peekAtResult` is renamed or the streaming future type changes, partial frames silently become `[]`: no error, and `settleSpecs()` still promises updates. The test fakes copy the same duck-typing (`FakeFixedFuture` simply lacks the method), so they would not notice. Someone debugging a camera dock that never updates would find nothing in the logs.
- **Importance:** 2 — easy, obvious fix that turns a silent failure into a loud one.
- **Action:** fix
- **Solutions:**
  - **F3.1** `arrived = [] if self.fixedFrameCount is not None else self._future.peekAtResult()`, keeping the one-line comment about fixed-count acquisitions.

### F4. `changed = daqResult is not self._daqResult` looks like it detects new DAQ data, but never does

- **Where:** acq4/devices/Camera/Camera.py:933–947 (938)
- **Scope:** in-diff
- **Problem:** `DAQGenericTask.partialResult()` returns the same `TaskResultArray` on every call (`ResultAccumulator._ensureResult`) and fills it in place. So this identity check is only True when the DAQ result first appears, and `_frameTimes`/`_marr` are never cleared as DAQ samples settle. That is safe today only because of an invariant nobody writes down: cached frame times use only on-edges inside the settled prefix, and frames never outnumber complete pulses. A maintainer who reads the check as "DAQ data changed → caches invalidated" and then adds a DAQ-derived value, or lets the Normal-mode branch use exposure data, gets stale partial values with no warning sign.
- **Importance:** 2 — misleading code guarding an unstated invariant; small fix.
- **Action:** fix
- **Solutions:**
  - **F4.1** Assign `self._daqResult = daqResult` unconditionally, clear caches only when the frame count grows, and add one comment saying why in-place DAQ fills cannot change cached frame times.
  - **F4.2** Or clear caches on every update where the DAQ settled count advanced. It is simpler to reason about, and the recompute is cheap on partials.

### F5. partialResult()'s docstring says the opposite of how camera partials are actually driven

- **Where:** acq4/devices/Camera/Camera.py:793–798, 818–829 (828)
- **Scope:** in-diff
- **Problem:** "Called on DAQ reader threads, so there are no partials unless the task records buffered DAQ channels." In a `CameraTask` method, "the task" reads as this camera task. But a camera task with no DAQ channels does get partial frames whenever another device's DAQ drives the parent Task (`test_no_daq_channels_settles_every_arrived_frame` relies on that). What the comment means is the parent Task, and `settleSpecs()` ignores that fact. When the parent Task has no buffered DAQ channel, nothing ever calls `partialResult()`, yet frames report `SettleSpec(0.0, "camera timestamps")`. TaskRunner's `!` report only lists components with `not spec.updates`, so it stays hidden while the camera dock never updates.
- **Importance:** 2 — a one-word docstring fix stops a reader from drawing the wrong conclusion. The settleSpecs gap is a known limit, but nothing in the code points to it.
- **Action:** fix
- **Solutions:**
  - **F5.1** Say "unless the parent Task has a buffered DAQ channel" in the docstring.
  - **F5.2** (outside-diff) Have `Manager.Task.settleSpecs()` mark every component as non-updating when no device in the task drives partials, so the `!` report tells the truth for camera-only tasks.
