# Maintainability review: acq4/devices/Camera/Camera.py

Range: mini-rig 175c16bf..claude/partial-task-results 8fe76c61. Lens: maintainability.

### F1. getResult() quietly returns a different object when final frames don't extend the partial, though its docstring and the PR promise the same object

- **Where:** acq4/devices/Camera/Camera.py:764–791 (esp. 765, 776–779)
- **Scope:** in-diff
- **Problem:** The docstring says getResult() returns "the object partialResult() returned, if any", and the PR says a disagreement between partial and final data makes getResult() "log and raise instead of returning a different object". In the `_isPrefixOf` failure branch it logs a warning and builds a new `CameraTaskResult`. The object already handed to partial consumers (TaskRunner dock, analysis modules) stays `isComplete() == False` forever and never gets the final frames. Someone debugging "my consumer never saw the task finish" will trust the docstring and look elsewhere; the only clue is one warning line. It also behaves differently from the DAQ path, which raises.
- **Importance:** 4 — a misleading contract plus a fallback that hides the failure, on the main guarantee this feature makes.
- **Action:** fix
- **Solutions:**
  - **F1.1** Raise (after logging), as the DAQ tasks do, so a broken settled prefix fails loudly.
  - **F1.2** If returning a new object is intended, say so in the docstring and the PR, and mark the stale partial object so consumers can tell it was abandoned.

### F2. `_ExposureEdges` docstring says it uses frameTimes()' edge rule, but the off-edge rules differ

- **Where:** acq4/devices/Camera/Camera.py:865–904 (docstring 866–871, off-edge 895), compared with 1041–1049
- **Scope:** in-diff
- **Problem:** The docstring says an off-edge is a sample "less by more than 0.5", and claims this is the rule `CameraTaskResult.frameTimes()` uses. frameTimes() actually uses `exd < 0.5` (line 1048), which matches every non-rising sample, flat ones included. The docstring states a parity that is false. A maintainer who changes either copy expecting them to agree, or who uses one to understand the other, will be misled. The on-edge rule and the `triggerProtocol` first-sample rule are also two independent copies that nothing ties together, so they can drift silently. (frameTimes() only uses off-times for unused `txLen`/`expLen`, so behavior happens to match today, but nothing checks that.)
- **Importance:** 3 — a comment claims something nothing checks, in subtle timing code.
- **Action:** fix
- **Solutions:**
  - **F2.1** Correct the docstring to describe its own rule and stop claiming it is the same as frameTimes(); note that frameTimes() takes frame times from on-edges only.
  - **F2.2** Pull the edge threshold rule into one shared helper used by both, so they cannot drift.

### F3. `_preciseTimingApplies()` duplicates frameTimes()' trigger condition, with a docstring that promises they agree

- **Where:** acq4/devices/Camera/Camera.py:831–837, compared with 1060–1065
- **Scope:** in-diff
- **Problem:** The docstring says it is "True if CameraTaskResult.frameTimes() will take frame times from the exposure channel". The check is a hand-copied version of frameTimes()' condition, and it differs in how it is computed: `"exposure" in self.bufferedChannels` versus `daqResult.hasColumn("Channel", "exposure")`, plus frameTimes() also needs at least one on-edge. If someone edits the trigger logic in frameTimes(), frames will be settled by the wrong rule (held back forever, or published before their times are final) and no error appears.
- **Importance:** 3 — duplicated decision logic behind a docstring nothing enforces.
- **Action:** fix
- **Solutions:**
  - **F3.1** Have frameTimes() call `self._task._preciseTimingApplies()` (or a shared predicate) for its trigger decision, so there is one source of truth.

### F4. "Fixed frame count" is detected two different ways

- **Where:** acq4/devices/Camera/Camera.py:809–811, 821–822
- **Scope:** in-diff
- **Problem:** settleSpecs() decides "frames arrive only at the end" from `self.fixedFrameCount is not None`. partialResult() reaches the same conclusion by duck typing: `getattr(self._future, "peekAtResult", None)`. A reader has to work out that these mean the same thing. If a future type gains or loses `peekAtResult` for another reason, the reported SettleSpec and the actual partial behavior will disagree without any error.
- **Importance:** 2 — easy to unify and avoids a silent mismatch.
- **Action:** fix
- **Solutions:**
  - **F4.1** Branch on `self.fixedFrameCount` in partialResult() too, and call `peekAtResult()` directly otherwise.

### F5. info()'s 'preciseTiming' depends on whether frameTimes() has run since the last cache clear

- **Where:** acq4/devices/Camera/Camera.py:927–931, 967–977
- **Scope:** in-diff
- **Problem:** The info() docstring now says it "Adds 'preciseTiming'", but the value is just the cached `_frameTimesPrecise`. `_clearCaches()` resets it to False on every partial update and on `_finish()`. So a partial consumer calling `info()` before `frameTimes()`/`asMetaArray()` sees `preciseTiming: False` even when timing is precise. storeResult() gets it right only because `asMetaArray()` runs before `info()`. That ordering dependency is written down nowhere.
- **Importance:** 2 — a confusing value that is easy to misread while debugging.
- **Action:** fix
- **Solutions:**
  - **F5.1** Have info() call `self.frameTimes()` (under the lock) before reading `_frameTimesPrecise`.

### F6. `try: ... except: raise` in the re-indented frameTimes body does nothing

- **Where:** acq4/devices/Camera/Camera.py:1020–1023
- **Scope:** in-diff (re-indented pre-existing code)
- **Problem:** A bare `except: raise` adds nothing. A reader may go looking for a reason it is there.
- **Importance:** 1 — fine to notice.
- **Action:** ignore
- **Solutions:**
  - **F6.1** Drop the try/except if the block is touched again.
