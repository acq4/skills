# Correctness review: acq4/devices/Camera/Camera.py (175c16bf..8fe76c61)

Lens: correctness. Scope: acq4/devices/Camera/Camera.py. Read-only; nothing was changed or committed.

Situations I walked the change through (for context):
- Untriggered camera (camera timestamps): all arrived frames settle immediately; final times come from `info()["time"]`, so partial and final agree.
- Triggered camera or triggerProtocol with a recorded `exposure` channel: frame i settles only once exposure pulse i is complete. `_ExposureEdges` follows the same edge rule as `_computeFrameTimes`, and final time of frame i is `onTimes[i]`, which depends only on the settled prefix. I found no disagreement between the partial and the final times.
- Fixed frame count: no partial frames (`settleSpecs` says inf, `peekAtResult` is absent on that future), complete at getResult.
- No DAQ channels: no partials, getResult builds a complete result.
- partialResult racing getResult and consumers: lock order is `_partialLock`, then `result.lock` (try-lock), then the accumulator lock, with no cycle. A skipped `_updatePartial` is retried on the next chunk because `_ExposureEdges` keeps its own state.
- Frames in the final list are the same objects as in `peekAtResult()`, so `_isPrefixOf` holds in practice.

### F1. A raise while finalizing the DAQ result leaves the camera stopped or running, not restored

- **Where:** acq4/devices/Camera/Camera.py:764-791 (`getResult`), with `stop()` at ~742-753
- **Scope:** in-diff
- **Problem:** `getResult` calls `DAQGenericTask.getResult(self)` first, and the camera restore (`dev.stop(block=True)` / restart) comes last. This change makes that first call raise on purpose (the loud failures: settled values differ, layout or dtype mismatch, listener holds the result too long). When it raises, `self._future.stop()` and the restore block are skipped. `Manager.Task.stop` catches the exception and sets the device result to None, so nothing retries. Cost: in the `_dev_needs_restart and _dev_was_running` case, `stop()` has already called `stopCamera()`, so the camera is left stopped for the rest of the session. In the `not _dev_was_running` case the camera is left running. Before, this path needed a DAQ read error; now there are new deliberate raises.
- **Importance:** 3 — failure path only, but the damage is hardware state that outlives the task
- **Action:** fix
- **Solutions:**
  - **F1.1** Run the camera restore in a `finally` that covers the DAQ finalization too, so it runs whether or not the DAQ result raises.
  - **F1.2** Call the DAQ `getResult` after the future stop and camera restore, keeping the existing order for everything else.

### F2. A camera result that no longer extends the partial is swapped for a new object with only a warning

- **Where:** acq4/devices/Camera/Camera.py:774-782
- **Scope:** in-diff
- **Problem:** The stated contract is that `getResult()` logs and raises, rather than return a different object, if the final data disagrees with what was published as settled. The DAQ side does this. The camera side only logs a warning and returns a new `CameraTaskResult` when `_isPrefixOf` fails. A consumer holding the partial object keeps frames that are not in the final result, and that object never becomes complete. Settled frame times are also never compared with the final times (only identity of the frame objects). From my reading the prefix check cannot fail today: the future's list is append-only and `wait()` returns that same list. So this is a contract gap, not a live bug.
- **Importance:** 2 — unreachable today, but inconsistent with the stated guarantee
- **Action:** ask_human
- **Solutions:**
  - **F2.1** Log an error and raise `RuntimeError` here, as `ResultAccumulator._fail` does.
  - **F2.2** Leave the fallback and document it as the camera's deliberate exception to the contract.

### F3. `validFrames` is missing from results with no frames

- **Where:** acq4/devices/Camera/Camera.py: `CameraTaskResult.info()` (~lines 960-972)
- **Scope:** in-diff
- **Problem:** The stated intent is that every result records `validFrames` for cameras. `info()` returns `{}` when there are no frames, so a partial with 0 settled frames, or a final with 0 frames, carries no `validFrames`. A consumer that reads `info()['validFrames']` gets a KeyError for exactly the cases where the answer is 0. `storeResult` also writes no frame metadata in that case.
- **Importance:** 2 — small and easy to fix
- **Action:** fix
- **Solutions:**
  - **F3.1** Return `{"validFrames": 0}` (plus `preciseTiming`) when there are no frames, if existing callers of `info()` tolerate a non-empty dict there. Check for any code that tests `info() == {}` first.
