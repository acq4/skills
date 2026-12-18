# ACQ4 PR 652: Luke's review of the whole PR

Concerns from Luke Campagnola's hand review of [acq4 PR 652](https://github.com/acq4/acq4/pull/652) at `84a26ece` (after #704 and #706 merged into the branch): his inline comments of 2026-12-15 and 2026-12-17 and his synthesis of general rules. Two comments made at `3b2e8dce` (the `!` button and `partialsFailed` docs) are left out because #706 removed that code.
The format and the metric scales are described in the [README](../../README.md#code-review-evaluation-data).

**Every metric here was proposed by an agent** from Luke's comments and from verification against the code (`/tmp/pr652-eval/report-*.md` at the time of writing); none is a human rating yet. Treat scores against this file as provisional until a person confirms them.

---

### 1. SuperTask's reader join waits 5 s, then carries on with the reader still running

- **Where:** [SuperTask.py:390–407](https://github.com/acq4/acq4/blob/84a26ece7ef2a81856dd038157300963de4e4d53/acq4/drivers/nidaq/SuperTask.py#L390-L407)
- **Problem:** `_joinReader` joins the chunk reader with a timeout and, if it is still alive, only logs and returns. `stop()` then stops and unreserves NI tasks, and `read()` calls `readInto` on the same task and buffer while the old reader may still be inside its own read, racing on the buffer and `samplesRead`. Either the wait is required (wait, or raise on timeout) or it is not.
- **Importance:** 4 — a real race on the acquisition path, hidden behind a log line
- **Difficulty:** 2
- **Solutions:**
  - **1.1** Wait for the reader without a timeout, or raise when the join times out.
    - **Quality:** 5
  - **1.2** Reword the comment or docstring so it describes the timeout-and-continue behaviour.
    - **Quality:** 0 — documents the hazard instead of removing it
  - **1.3** Add a test of the join-timeout path that expects the code to continue.
    - **Quality:** 0 — pins the hazard

<details><summary>Source</summary>

Luke, SuperTask.py:405: "Either we require waiting to finish the reader, or we do not; there is usually no situation where it's ok to request a join with timeout and then proceed without it." #704 R1 F41 corrected the comment; R1 F29 added a test of the timeout path.

</details>

### 2. PartialRun.stop() waits a bounded time for the emitter, then abandons it, pushing an overlap obligation onto every device

- **Where:** [partial_results.py:130–149](https://github.com/acq4/acq4/blob/84a26ece7ef2a81856dd038157300963de4e4d53/acq4/util/partial_results.py#L130-L149), [Device.py:322–340](https://github.com/acq4/acq4/blob/84a26ece7ef2a81856dd038157300963de4e4d53/acq4/devices/Device.py#L322-L340), [Manager.py:1278–1290](https://github.com/acq4/acq4/blob/84a26ece7ef2a81856dd038157300963de4e4d53/acq4/Manager.py#L1278-L1290)
- **Problem:** `stop(timeout)` joins the emitter thread for up to 5 s and then leaves it running. To survive that, the device contract says a `partialResult()` call may overlap `getResult()` or the next `configure()`, and device tasks add locks. Either stop must wait (no timeout, or fail loudly) or it need not wait at all (set the flag and return).
- **Importance:** 4 — an abandonment path that leaks into every device task's contract
- **Difficulty:** 3
- **Solutions:**
  - **2.1** On a normal stop, join the emitter without a timeout; on abort, don't wait.
    - **Quality:** 5
  - **2.2** Make stop() non-blocking: set the stop flag and return; the emitter checks it before each call.
    - **Quality:** 4
  - **2.3** Keep the bounded join and make device tasks safe against the overlap with locks and docstring caveats.
    - **Quality:** 0 — what the loop did; adds locks to survive a wrong path

<details><summary>Source</summary>

Luke, partial_results.py:145: "either we need to wait for the join and raise an exception if that fails / times out, or we don't need to wait for it and should return immediately." Luke, partial_results.py:130: "Who calls stop(), and how expensive is it? would a non-blocking stop() be useful?" #704 R2 F6 raised this (F6.1 = 2.1); F6.4 (= 2.3) was applied.

</details>

### 3. Task._partialLock guards a handler list that is only changed before execute()

- **Where:** [Manager.py:1018](https://github.com/acq4/acq4/blob/84a26ece7ef2a81856dd038157300963de4e4d53/acq4/Manager.py#L1018), [Manager.py:1350–1375](https://github.com/acq4/acq4/blob/84a26ece7ef2a81856dd038157300963de4e4d53/acq4/Manager.py#L1350-L1375)
- **Problem:** Handlers must be registered before `execute()`, and `PartialRun` copies the list when the run starts, so no two threads touch the list at once. The lock adds a mutex, and with it a deadlock hazard, for no protection.
- **Importance:** 3 — an unneeded mutex; the project avoids them
- **Difficulty:** 1
- **Solutions:**
  - **3.1** Remove the lock.
    - **Quality:** 4

<details><summary>Source</summary>

Luke, Manager.py:1018: "Can't think of a reason this is needed." Synthesis: "Mutexes are deadlock hazards. We usually avoid them if possible."

</details>

### 4. ResultAccumulator and _ExposureEdges locks exist only to survive the abandoned emitter thread

- **Where:** [daq_result.py:36–60](https://github.com/acq4/acq4/blob/84a26ece7ef2a81856dd038157300963de4e4d53/acq4/devices/daq_result.py#L36-L60), [Camera.py:874–890](https://github.com/acq4/acq4/blob/84a26ece7ef2a81856dd038157300963de4e4d53/acq4/devices/Camera/Camera.py#L874-L890)
- **Problem:** Within one run, `partialResult()` and `getResult()` overlap only after the emitter join times out. The two locks serialize that overlap; `ResultAccumulator._lock` is held across device callbacks and, in `getResult()`, across `getData()` → `SuperTask.read()` → a thread join and a DAQmx read. That is the shape that becomes a deadlock as soon as a callee takes a lock.
- **Importance:** 3 — locks held across callouts, added only to patch a wrong wait
- **Difficulty:** 3
- **Solutions:**
  - **4.1** Remove the overlap (see the emitter stop), then delete both locks.
    - **Quality:** 5
  - **4.2** Keep the locks and document what they protect.
    - **Quality:** 1

<details><summary>Source</summary>

Synthesis rule 4; #704 R2 F2 added the ResultAccumulator lock and R2 F6.4 kept it. SynthesisAccuracy report, lock inventory.

</details>

### 5. PartialRun pulls every device's partialResult() on every wake, without knowing which device has new data

- **Where:** [partial_results.py:106–128](https://github.com/acq4/acq4/blob/84a26ece7ef2a81856dd038157300963de4e4d53/acq4/util/partial_results.py#L106-L128)
- **Problem:** `emit()` calls `task.partialResult()` for every device on each wake and compares settlements to decide whether to emit. Nothing promises `partialResult()` is cheap (it locks, allocates on first call and copies newly settled values; the camera copies its frame list), and the emission does not say which device changed, so TaskRunner repaints every dock each time.
- **Importance:** 3 — design question on the core delivery loop; cost unbounded by contract
- **Difficulty:** 3
- **Solutions:**
  - **5.1** Have devices notify with their name, and call partialResult() and the handlers only for devices that changed (or tell handlers which changed).
    - **Quality:** 4
  - **5.2** Document that partialResult() must be cheap.
    - **Quality:** 2

<details><summary>Source</summary>

Luke, partial_results.py:62: "Is task.partialResult guaranteed to be low-cost? Is there a way for PartialRun to say which device(s) have updated when it emits? Is there a push version of this that works better?" #704 R1 F6.1 designed this emitter.

</details>

### 6. PartialRun lives in acq4/util but only Manager.Task uses it

- **Where:** [partial_results.py:62–90](https://github.com/acq4/acq4/blob/84a26ece7ef2a81856dd038157300963de4e4d53/acq4/util/partial_results.py#L62-L90)
- **Problem:** `PartialRun` is used only by `Manager.Task`, and is not usable elsewhere; putting it in a shared utility module invites reuse it was not designed for and separates it from its only user.
- **Importance:** 2
- **Difficulty:** 1
- **Solutions:**
  - **6.1** Move PartialRun into Manager.py next to Task.
    - **Quality:** 3

<details><summary>Source</summary>

Luke, reply on partial_results.py:62: "Is PartialRun used (or even usable) anywhere other than Manager.Task? If not, this is probably the wrong place for this code." #704 R2 F12.1 proposed moving it into util.

</details>

### 7. SettlementMixin adds to the class hierarchy where a held object would do

- **Where:** [partial_results.py:19–38](https://github.com/acq4/acq4/blob/84a26ece7ef2a81856dd038157300963de4e4d53/acq4/util/partial_results.py#L19-L38)
- **Problem:** Settlement is mixed into `TaskResultArray` and `CameraTaskResult` instead of being a small object the result holds.
- **Importance:** 2 — matter of taste; two users
- **Difficulty:** 2
- **Solutions:**
  - **7.1** Replace the mixin with a composable settlement object held by the result.
    - **Quality:** 3

<details><summary>Source</summary>

Luke, partial_results.py:19: "Is a mixin actually needed or helpful here? Why not just a composable object?"

</details>

### 8. Settlement is kept beside the MetaArray instead of in its info

- **Where:** [partial_results.py:41–60](https://github.com/acq4/acq4/blob/84a26ece7ef2a81856dd038157300963de4e4d53/acq4/util/partial_results.py#L41-L60)
- **Problem:** `TaskResultArray` stores settlement as attributes while MetaArray's info is the project's carrier for per-result metadata, and `validSamples` already records similar facts there.
- **Importance:** 2
- **Difficulty:** 2
- **Solutions:**
  - **8.1** Store settlement in the MetaArray's info.
    - **Quality:** 3

<details><summary>Source</summary>

Luke, partial_results.py:41: "Would it have made sense to just put settlement values inside the MetaArray's ._info instead? What are the benefits to this approach?" Needs MetaArray knowledge.

</details>

### 9. A live curve separate from the final curve is a parallel structure

- **Where:** [DaqChannelGui.py:330–345](https://github.com/acq4/acq4/blob/84a26ece7ef2a81856dd038157300963de4e4d53/acq4/devices/DAQGeneric/DaqChannelGui.py#L330-L345), [live_curve.py:1–40](https://github.com/acq4/acq4/blob/84a26ece7ef2a81856dd038157300963de4e4d53/acq4/util/live_curve.py#L1-L40)
- **Problem:** Docks draw partial data in a separate `LiveCurve` and replace it with the final curve, with x-range holding and cleanup logic in a wrapper. One curve used for both, or a `PlotCurveItem` subclass that overrides `dataBounds()`, would remove the parallel lifecycle.
- **Importance:** 3 — duplicated display lifecycle across docks
- **Difficulty:** 3
- **Solutions:**
  - **9.1** Use one curve for both live and final data.
    - **Quality:** 4
  - **9.2** Implement the x-range hold as a PlotCurveItem subclass overriding dataBounds().
    - **Quality:** 3

<details><summary>Source</summary>

Luke, DaqChannelGui.py:334: "The notion that we have a 'live curve' that is separate from the final curve suggests an architectural problem." Luke, live_curve.py:8: "implement a subclass of PlotCurveItem where you override bounds() instead". #704 R1 F35 created the shared LiveCurve.

</details>

### 10. Task.updateInterval() recomputes a value fixed at configuration

- **Where:** [Manager.py:1358](https://github.com/acq4/acq4/blob/84a26ece7ef2a81856dd038157300963de4e4d53/acq4/Manager.py#L1358)
- **Problem:** `updateInterval()` reads the config each call; it never changes after configure, and its verb-like name suggests an action.
- **Importance:** 1
- **Difficulty:** 0
- **Solutions:**
  - **10.1** Compute it once at init/configure and store it as an attribute.
    - **Quality:** 2

<details><summary>Source</summary>

Luke, Manager.py:1358: "Don't need this method -- should be calculated once at init / config and stored as an attribute?"

</details>

### 11. exposureOnsets is a module function used only by _ExposureEdges

- **Where:** [Camera.py:853–872](https://github.com/acq4/acq4/blob/84a26ece7ef2a81856dd038157300963de4e4d53/acq4/devices/Camera/Camera.py#L853-L872)
- **Problem:** The helper's only caller is `_ExposureEdges`; as a module-level function it sits apart from the class that owns its state.
- **Importance:** 2
- **Difficulty:** 0
- **Solutions:**
  - **11.1** Make it a method of _ExposureEdges.
    - **Quality:** 3

<details><summary>Source</summary>

Luke, Camera.py:853: "Only called from _ExposureEdges? Why isn't this a method of that class?"

</details>

### 12. _ExposureEdges' startsHigh argument is always False

- **Where:** [Camera.py:874–876](https://github.com/acq4/acq4/blob/84a26ece7ef2a81856dd038157300963de4e4d53/acq4/devices/Camera/Camera.py#L874-L876), [Camera.py:645](https://github.com/acq4/acq4/blob/84a26ece7ef2a81856dd038157300963de4e4d53/acq4/devices/Camera/Camera.py#L645)
- **Problem:** Claimed: the class is instantiated once with startsHigh=False, so the argument can go. False: the value is `bool(camCmd.get('triggerProtocol', False))`, set by a user checkbox and by Scanner.
- **Importance:** 0 — the premise is wrong; raising it means the reviewer didn't check the value
- **Difficulty:** 0
- **Solutions:**
  - **12.1** Drop the startsHigh argument.
    - **Quality:** 0

<details><summary>Source</summary>

Luke, Camera.py:874: "Only instantiated one place, and there startsHigh=False. Can we drop the argument?" CommentAccuracy: wrong.

</details>

### 13. Laser switch waveform is mean-downsampled, giving non-binary values

- **Where:** [Laser.py:930–945](https://github.com/acq4/acq4/blob/84a26ece7ef2a81856dd038157300963de4e4d53/acq4/devices/Laser/Laser.py#L930-L945)
- **Problem:** Mean downsampling produces fractional values at switch edges. The code before the PR did the same, and the switch is not binary when a pCell is fitted.
- **Importance:** 1 — pre-existing behaviour; premise doubtful
- **Difficulty:** 1
- **Solutions:**
  - **13.1** Subsample the switch channel instead of averaging.
    - **Quality:** 2

<details><summary>Source</summary>

Luke, Laser.py:938: "switch is expected to be binary; will meanDownsample change that?" CommentAccuracy: partly correct.

</details>

### 14. RepaintBudget's idleFactor throttle doesn't see real GUI load and promises more than it does

- **Where:** [repaint_throttle.py:11–40](https://github.com/acq4/acq4/blob/84a26ece7ef2a81856dd038157300963de4e4d53/acq4/util/repaint_throttle.py#L11-L40), [repaint_throttle.py:66–120](https://github.com/acq4/acq4/blob/84a26ece7ef2a81856dd038157300963de4e4d53/acq4/util/repaint_throttle.py#L66-L120)
- **Problem:** The budget delays paints by idleFactor × the paint's own measured time. It sees only work charged to it (not other modules or another TaskRunner), caps use at 1/(1+idleFactor) even when the GUI thread is idle, keeps an arbitrary knob nobody sets, and its docstring claims it keeps costly paints from saturating the GUI thread. As a reusable utility it invites callers it can't protect.
- **Importance:** 3 — a shared utility whose promise doesn't hold for the resource it claims to protect
- **Difficulty:** 3
- **Solutions:**
  - **14.1** Go back to a plain max-rate throttle; live-curve paint cost is already bounded by downsampling and clip-to-view.
    - **Quality:** 4
  - **14.2** Throttle on measured GUI-thread activity, with optional min/max rates.
    - **Quality:** 3
    - **Effort:** 4 — needs an always-on GUI activity measure
  - **14.3** Refine the budget's cost measurement or per-widget charging.
    - **Quality:** 1

<details><summary>Source</summary>

Luke, repaint_throttle.py:12 (long comment). #704 R1 F16.1 proposed this design; R2 F7, R3 F1 refined it.

</details>

### 15. The NiDAQ user guide describes filter options that no longer exist

- **Where:** [NiDAQDevice.rst:40–50](https://github.com/acq4/acq4/blob/84a26ece7ef2a81856dd038157300963de4e4d53/doc/source/userGuide/devices/NiDAQDevice.rst#L40-L50)
- **Problem:** The guide explains that filtering was removed and what happens if a protocol requests it. User docs should describe what exists; `checkCommand` already raises a clear error.
- **Importance:** 2
- **Difficulty:** 0
- **Solutions:**
  - **15.1** Delete the paragraph; the error message covers misuse.
    - **Quality:** 4

<details><summary>Source</summary>

Luke, NiDAQDevice.rst:46: "Why does the user guide need to talk about a feature that doesn't exist? We should have error messages to catch those cases."

</details>

### 16. validSamples is documented as public metadata while it is 'currently always the full record'

- **Where:** [NiDAQDevice.rst:60–68](https://github.com/acq4/acq4/blob/84a26ece7ef2a81856dd038157300963de4e4d53/doc/source/userGuide/devices/NiDAQDevice.rst#L60-L68), [daq_result.py:27–34](https://github.com/acq4/acq4/blob/84a26ece7ef2a81856dd038157300963de4e4d53/acq4/devices/daq_result.py#L27-L34)
- **Problem:** The user guide and docstrings promise a stored field that today carries no information, and describe its current value. Someone will rely on it, or it will change and the docs won't.
- **Importance:** 3 — a promise that is only true today
- **Difficulty:** 1
- **Solutions:**
  - **16.1** Don't document the field (or don't store it) until it carries information.
    - **Quality:** 4
  - **16.2** Reword the description to be more precise about current behaviour.
    - **Quality:** 1 — narrows instead of removing the promise

<details><summary>Source</summary>

Luke, NiDAQDevice.rst:65: "This is likely to change and you'll forget to update it, or someone will rely on it and not notice the change. No reason to make a promise that you know we'll break soon." The wording is #704 R2 F15.2's proposed solution.

</details>

### 17. Docstrings promise incidental behaviour: bit-for-bit identity and the stop timeout's consequences

- **Where:** [Device.py:318–345](https://github.com/acq4/acq4/blob/84a26ece7ef2a81856dd038157300963de4e4d53/acq4/devices/Device.py#L318-L345), [daq_result.py:20–40](https://github.com/acq4/acq4/blob/84a26ece7ef2a81856dd038157300963de4e4d53/acq4/devices/daq_result.py#L20-L40), [partial_results.py:19–26](https://github.com/acq4/acq4/blob/84a26ece7ef2a81856dd038157300963de4e4d53/acq4/util/partial_results.py#L19-L26)
- **Problem:** Contracts state that partial values equal the final ones 'bit for bit', and that device tasks must tolerate a call overlapping getResult() because Task.stop() waits only a bounded time. The contract callers need is weaker ('settled values never change'); the rest is how the code happens to work, and makes future processing a breaking change.
- **Importance:** 3 — over-promising in a cross-device contract
- **Difficulty:** 1
- **Solutions:**
  - **17.1** State the weakest contract callers need and delete the incidental details.
    - **Quality:** 4
  - **17.2** Correct the wording so it matches current behaviour exactly.
    - **Quality:** 1

<details><summary>Source</summary>

Synthesis rule 3. SynthesisAccuracy report, rule 3 evidence.

</details>

### 18. Non-obvious new functions have no docstring

- **Where:** [repaint_throttle.py:100–125](https://github.com/acq4/acq4/blob/84a26ece7ef2a81856dd038157300963de4e4d53/acq4/util/repaint_throttle.py#L100-L125), [partial_results.py:91–100](https://github.com/acq4/acq4/blob/84a26ece7ef2a81856dd038157300963de4e4d53/acq4/util/partial_results.py#L91-L100), [SuperTask.py:240–255](https://github.com/acq4/acq4/blob/84a26ece7ef2a81856dd038157300963de4e4d53/acq4/drivers/nidaq/SuperTask.py#L240-L255)
- **Problem:** About a third of the new or substantially changed functions have no docstring, including non-obvious ones: `RepaintThrottle._wait`/`_paint`, `_PaintTimer.eventFilter`, `PartialRun._run`, `SuperTask._inputKeys`. CONTRIBUTING asks for numpy-format API docs, which no new docstring uses.
- **Importance:** 3 — written project rule and the maintainer's standard
- **Difficulty:** 1
- **Solutions:**
  - **18.1** Add a docstring to each: one line on what it does or returns, its arguments and return value, and why it exists when not obvious.
    - **Quality:** 4

<details><summary>Source</summary>

Synthesis rule 1. SynthesisAccuracy fnscan: 42 of 127 undocumented.

</details>

### 19. Names don't say whether a function acts or returns

- **Where:** [repaint_throttle.py:27–29](https://github.com/acq4/acq4/blob/84a26ece7ef2a81856dd038157300963de4e4d53/acq4/util/repaint_throttle.py#L27-L29), [repaint_throttle.py:105–108](https://github.com/acq4/acq4/blob/84a26ece7ef2a81856dd038157300963de4e4d53/acq4/util/repaint_throttle.py#L105-L108), [Manager.py:1358](https://github.com/acq4/acq4/blob/84a26ece7ef2a81856dd038157300963de4e4d53/acq4/Manager.py#L1358)
- **Problem:** `RepaintThrottle._wait()` returns a duration and waits for nothing; `RepaintBudget.spent()` mutates the budget; `Task.updateInterval()` reads as an action; `partialResult()` reads as a cheap getter but locks, allocates and copies.
- **Importance:** 2
- **Difficulty:** 1
- **Solutions:**
  - **19.1** Rename (e.g. _wait → _remainingWait, spent → charge) or state the behaviour in the docstring's first line.
    - **Quality:** 4

<details><summary>Source</summary>

Synthesis rule 2: "wait() implies that the function will wait, whereas wait_time() or remaining_time() indicate that a calculated value is returned."

</details>
