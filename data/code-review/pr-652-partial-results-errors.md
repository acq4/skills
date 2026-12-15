# ACQ4 PR 652 partial results: error routing and settle specs

Concerns about how [acq4 PR 652](https://github.com/acq4/acq4/pull/652) reports partial-result failures and declares settling (`SettleSpec`), across the whole PR. Locations are at the PR head (`8fe76c6`).
The format and the metric scales are described in the [README](../../README.md#code-review-evaluation-data).

Five review-loop rounds on this PR ([#704](https://github.com/acq4/acq4/pull/704)) missed both concerns, and their fixes made the code worse along these lines. A person caught them afterwards, in a [review comment on #652](https://github.com/acq4/acq4/pull/652#discussion_r4924180384), and [#706](https://github.com/acq4/acq4/pull/706) fixed them. Keep these concerns in mind when reading the ratings of [the Camera.py file](pr-652-camera-suggestions.md)'s concerns 28 and 30: both polish `settleSpecs()`, and concern 2 below deletes it.

Every metric here is a proposal written by an agent. Each one is marked `?` until a person rates it, with the proposed number in its explanation.

---

## A. Where runtime failures go

### 1. Runtime partial-result failures go to a TaskRunner-only error list instead of acq4's usual error path

- **Where:** [Manager.py:995](https://github.com/acq4/acq4/pull/652/files#diff-5383183a068fa78ccd9165bb479538fbd39f2c8f0932580e76e06db445360d20R995), [Manager.py:1027–1028](https://github.com/acq4/acq4/pull/652/files#diff-5383183a068fa78ccd9165bb479538fbd39f2c8f0932580e76e06db445360d20R1027-R1028), [Manager.py:1382–1446](https://github.com/acq4/acq4/pull/652/files#diff-5383183a068fa78ccd9165bb479538fbd39f2c8f0932580e76e06db445360d20R1382-R1446) (`emitPartialResults`, `partialResultErrors`), [nidaq.py:270–296](https://github.com/acq4/acq4/pull/652/files#diff-84f82f020c9c869a0bdb44e0daef6b1b9f4207b860dfaa11f9b5ef29df91a69eR270-R296), [nidaq.py:370–386](https://github.com/acq4/acq4/pull/652/files#diff-84f82f020c9c869a0bdb44e0daef6b1b9f4207b860dfaa11f9b5ef29df91a69eR370-R386) (`partialsFailed`), [SuperTask.py:380–388](https://github.com/acq4/acq4/pull/652/files#diff-e9f49eb1e4a215bf09b3252afdb39058dc7efbe0886da3063d78235c61ef8ec7R380-R388), [TaskRunner.py:33–66](https://github.com/acq4/acq4/pull/652/files#diff-3e2bde63607c7f3cfbf779b8bdf582db2556b6be7ead4e476841d0e811f1d653R33-R66) (`partialUpdateReport`), [TaskRunner.py:928–960](https://github.com/acq4/acq4/pull/652/files#diff-3e2bde63607c7f3cfbf779b8bdf582db2556b6be7ead4e476841d0e811f1d653R928-R960), [TaskRunner.py:1086–1087](https://github.com/acq4/acq4/pull/652/files#diff-3e2bde63607c7f3cfbf779b8bdf582db2556b6be7ead4e476841d0e811f1d653R1086-R1087), [TaskRunner.py:1289–1296](https://github.com/acq4/acq4/pull/652/files#diff-3e2bde63607c7f3cfbf779b8bdf582db2556b6be7ead4e476841d0e811f1d653R1289-R1296)
- **Problem:** A failure in a device's `partialResult()`, a partial-result handler or a DAQ channel accumulator is caught, the part that failed is disabled for the run, and a message goes into `Task.partialResultErrors`. TaskThread copies that list to TaskRunner when the task ends, and TaskRunner shows it in the tooltip of the red `!` button. These failures are bugs or hardware faults, not problems with the user's settings. acq4's convention (`AGENTS.md`, "Error handling") is to let exceptions reach the user through the usual path: the log window, and `getResult()` failing through `Manager.Task`/`TaskThread`. A catch is allowed only when it restores a valid state, "not that it keeps the program running". Here the run carries on, and the error goes to a side channel that only TaskRunner reads, that a scripted caller would have to poll, and that shows up only after the run. After a channel's update fails, `getData()` re-runs `update()` on an accumulator that may be half-updated, and the result is marked only by `info['partialsFailed']`. Making this channel work takes the error list, its reset, the three-strike handler counter, a TaskThread signal, the merging and capping in TaskRunner, and the `!` button.
- **Importance:** ? — proposed 5: runtime errors bypass the project's error reporting, against a written project rule, and a large share of the PR's machinery exists only to support that
- **Difficulty:** ? — proposed 3: mostly deletion across about 20 files ([#706](https://github.com/acq4/acq4/pull/706): +230 / −1055), but it changes which failures fail the run
- **Solutions:**
  - **1.1** Remove `partialResultErrors` and everything that feeds or shows it. Log failures with `logger.exception`, stop partial results for the run, and let a failure of the DAQ reader make `read()`, and so `stop()`/`getResult()`, raise through the existing paths.
    - **Quality:** ? — proposed 5: the fix in #706
  - **1.2** Keep the `!` button only for warnings about the user's options, computed from the current settings before Run, and send runtime failures to the log.
    - **Quality:** ? — proposed 4: the direction in [#705](https://github.com/acq4/acq4/issues/705); right about the errors, but keeps a mechanism that #706 found unnecessary
  - **1.3** Consolidate the five catch layers into one disable-and-report policy that still reports to `partialResultErrors`.
    - **Quality:** ? — proposed 2: #704's D2; less code, but every failure now goes to the `!`
  - **1.4** Send the failures that are only logged (listener, `_ensureResult`, chunk-read errors, dock paints) to `partialResultErrors` as well, so the `!` report is complete.
    - **Quality:** ? — proposed 0: #704 round 1 F8 and round 2 F1; moves more errors off the usual path
  - **1.5** Deliver new errors with each partial frame, so the `!` shows them during the run.
    - **Quality:** ? — proposed 0: #704 round 2 F34 and round 3 F1; more plumbing for the side channel

<details><summary>Source</summary>

- Raised by: the PR's author, in review of #652 after #704 merged; [#705](https://github.com/acq4/acq4/issues/705) raised it in part (1.2)
- Check: at `8fe76c6`, `partialResultErrors` is read only by `TaskThread._emitPartialResultErrors` (TaskRunner.py:1289–1296), whose signal feeds only `partialUpdateReport`.
- Missed by: all five #704 rounds. Round 1 F9 and round 2 F8 applied the `AGENTS.md` rule only to catch-alls that return defaults.

**Author, on TaskRunner.py:981 of #652:**
> The "!" button exists only to warn the user if requested partial updates will not be fulfilled, and explain why (before running the task). All errors that occur during normal operation should be reported like any other error. I suspect getting rid of this error handling actually releases a lot of code and structure to be deleted in the nidaq layers and elsewhere.

**#704 round 1 F8** (the opposite fix, applied):
> Several partial-result failures are only logged; they never reach `partialResultErrors` / `partialsFailed` or the `!` report

</details>

## B. What settle specs are for

### 2. `SettleSpec` and every device's `settleSpecs()` exist only to feed the `!` tooltip, which is computed after Run and so cannot warn

- **Where:** [partial_results.py:11–30](https://github.com/acq4/acq4/pull/652/files#diff-291b2995c75cbe0c979a1116c6f9178cc346540879409574430229c1f4783c5dR11-R30), [Device.py:331–336](https://github.com/acq4/acq4/pull/652/files#diff-6282d743364e3e5dfdb528296a71eaacfd6ced1f1ab919ade1683770a293145cR331-R336), [Manager.py:1366–1380](https://github.com/acq4/acq4/pull/652/files#diff-5383183a068fa78ccd9165bb479538fbd39f2c8f0932580e76e06db445360d20R1366-R1380), [nidaq.py:263–267](https://github.com/acq4/acq4/pull/652/files#diff-84f82f020c9c869a0bdb44e0daef6b1b9f4207b860dfaa11f9b5ef29df91a69eR263-R267), [nidaq.py:322–324](https://github.com/acq4/acq4/pull/652/files#diff-84f82f020c9c869a0bdb44e0daef6b1b9f4207b860dfaa11f9b5ef29df91a69eR322-R324), [accumulator.py:80](https://github.com/acq4/acq4/pull/652/files#diff-8131f0ab1cb405028a06737231782ab8247f5cb1694ae059ebe80519d364f0d8R80), [resultAccumulator.py:71–81](https://github.com/acq4/acq4/pull/652/files#diff-fda8543ad7f8b65b12d27c5cef3beec620b570c00c9bcbcf60db6ccf502a8aedR71-R81), [Camera.py:818–828](https://github.com/acq4/acq4/pull/652/files#diff-ac3187e06b685bd2050fa39c69bb6cfffb6f236eb6879495e9573caa17fb8424R818-R828), [Laser.py:919–920](https://github.com/acq4/acq4/pull/652/files#diff-ba1342f2ccf63960fbb88b69169154c9cbff7f8ebbd882936dc44b6a28ac5b6bR919-R920), [TaskRunner.py:33–66](https://github.com/acq4/acq4/pull/652/files#diff-3e2bde63607c7f3cfbf779b8bdf582db2556b6be7ead4e476841d0e811f1d653R33-R66), [TaskRunner.py:1218](https://github.com/acq4/acq4/pull/652/files#diff-3e2bde63607c7f3cfbf779b8bdf582db2556b6be7ead4e476841d0e811f1d653R1218), [TaskRunner.py:1280–1287](https://github.com/acq4/acq4/pull/652/files#diff-3e2bde63607c7f3cfbf779b8bdf582db2556b6be7ead4e476841d0e811f1d653R1280-R1287)
- **Problem:** Every device task gains `settleSpecs()`, returning a per-component `SettleSpec(delay, reason)`, and the NiDAQ, DAQGeneric, MultiClamp, Camera and Laser tasks and the channel accumulator implement it. `Manager.Task.settleSpecs()` gathers them, and TaskThread sends them to TaskRunner after `execute()`. Their only consumer is `partialUpdateReport`, the `!` tooltip, which lists components that won't update and their expected lag, and appears only when some component won't update. A warning that requested updates won't happen is useful only before the user presses Run. These specs exist only once a task has been configured and started, and the button is cleared when the next run starts, so the warning arrives after the run it was about. Nothing else reads the delays, except the camera, which copies one into another spec. The warnings worth giving (update interval against record length; a camera's fixed frame count) can be computed from the dock settings and need no per-device protocol.
- **Importance:** ? — proposed 4: a cross-device interface whose only consumer cannot do its job; every new device task inherits the obligation
- **Difficulty:** ? — proposed 2: deletion; a predictive warning, if one is wanted, is a separate small feature
- **Solutions:**
  - **2.1** Delete `SettleSpec`, `DeviceTask.settleSpecs()` and every implementation, `Task.settleSpecs()`, `sigSettleSpecs` and the `!` report.
    - **Quality:** ? — proposed 5: the fix in #706
  - **2.2** Replace the specs with a check computed from the current dock settings whenever they change (update interval against record length; a camera's fixed frame count), shown before Run.
    - **Quality:** ? — proposed 4: keeps the warning the button was for, without a per-device protocol
  - **2.3** Reduce `settleSpecs()` to `{component: reason}` for the components that won't update, dropping the delays.
    - **Quality:** ? — proposed 2: #704 round 1 F38.1; trims the field but keeps the interface and the late warning
  - **2.4** Have `LaserTask.settleSpecs()` return `{'': SettleSpec(math.inf, …)}` so the report lists it.
    - **Quality:** ? — proposed 0: #704 round 1 F10, applied; extends the interface this concern removes

<details><summary>Source</summary>

- Raised by: the PR's author, after #704 (same comment as concern 1); fixed in #706. [#705](https://github.com/acq4/acq4/issues/705) noted that the warnings appear only after Run.
- Check: at `8fe76c6`, `SettleSpec.delay`, `.reason` and `.updates` are read only in `partialUpdateReport` (TaskRunner.py:33–66), and by `CameraTask.settleSpecs()` to build its frames spec (Camera.py:825).
- Nearest miss: #704 round 1 F38, rated Importance 2, reviewer action "ignore":
> `SettleSpec.delay`, for example `(ds-1)/rate` for mean downsampling, is computed and passed from every device to TaskRunner. Its only use is the "expected lag" line in the `!` tooltip, and that tooltip appears only when some component has `delay == inf`.

</details>
