# ACQ4 edit-risk map (mini-rig @ 0aac326b2, 2026-12-01)

Source: 10,987 commits since 2009, non-merge, `*.py` only, files that still exist at HEAD.
"Recent" = last 2 years. "Fix%" = commits whose subject starts fix/bug/hotfix.
Tiers = composite of recent churn (45%), fix rate (20%), author count (15%), LOC (20%), x1.1 if no test file mentions it.

Regenerate from an acq4 checkout root (scripts in `acq4-edit-risk-map-scripts/`; `<work>` must contain `attrs`):

```bash
python ../skills/data/code-review/acq4-edit-risk-map-scripts/churn.py <work> && python ../skills/data/code-review/acq4-edit-risk-map-scripts/report.py <work>
```

## RED: edit with a plan, a reviewer who knows the area, and a rig test
| File | commits | recent | fix% | authors | LOC | test files |
|---|---|---|---|---|---|---|
| acq4/experiment/orchestrator.py | 51 | 51 | 51 | 4 | 1505 | 27 |
| acq4/devices/MicroManagerStage/mmstage.py | 33 | 21 | 18 | 6 | 379 | 0 |
| acq4/devices/Sensapex.py | 73 | 51 | 21 | 6 | 705 | 4 |
| acq4/devices/InteractionSite.py | 65 | 65 | 23 | 5 | 616 | 6 |
| acq4/Manager.py | 182 | 80 | 16 | 13 | 1504 | 54 |
| acq4/modules/Imager/Imager.py | 90 | 13 | 21 | 8 | 1284 | 1 |
| acq4/experiment/actions/fsm.py | 23 | 23 | 39 | 4 | 655 | 4 |
| acq4/motion/minirig_v1.py | 27 | 27 | 33 | 4 | 647 | 1 |
| acq4/modules/Autopatch/Autopatch.py | 67 | 67 | 45 | 3 | 1435 | 31 |
| acq4/devices/MultiClamp/multiclamp.py | 54 | 12 | 13 | 6 | 629 | 0 |
| acq4/modules/TaskRunner/TaskRunner.py | 77 | 18 | 17 | 7 | 1203 | 3 |
| acq4/modules/Autopatch/cell_panel.py | 52 | 52 | 48 | 3 | 1416 | 8 |
| tools/installer/installer.py | 56 | 56 | 14 | 3 | 4296 | 0 |
| acq4/devices/PatchPipette/states/cell_detect.py | 85 | 74 | 2 | 5 | 504 | 0 |
| acq4/devices/Stage/Stage.py | 206 | 106 | 10 | 9 | 2387 | 26 |

## ORANGE (next 30)
MultiPatch/multipatch.py, Scientifica/scientifica.py, AutomationDebug/detection.py, util/igorpro.py, Pipette/calibration.py, Pipette/pipette.py, modules/Camera/CameraWindow.py, PatchPipette/states/_base.py, util/geometry.py, MultiPatch/pipetteControl.py, OptomechDevice.py, Microscope/Microscope.py, DataManager/DataManagerModule.py, SutterMPC200, ThorlabsMFC1, Patch/PatchWindow.py, motion/planner.py, MockClamp, util/imaging/sequencer.py, NewScaleMPM.py, AutomationDebug/AutomationDebug.py, experiment/actions/device.py, util/LogWindow.py, MockStage.py, PatchPipette/patchpipette.py, devices/Camera/Camera.py, DAQSonicator.py, PatchPipette/statemanager.py, FalconTurret, Pipette/tracker.py

## Pure churn leaders (no weighting; most trustworthy signal)
All-time: Pipette/pipette.py 254, Stage/Stage.py 206, Manager.py 182, MultiPatch/multipatch.py 180, Camera/Camera.py 167.
Last 2y: AutomationDebug.py 156, util/geometry.py 153, pipette.py 141, Stage.py 106, PatchPipette/states/_base.py 105.

## Areas by recent commits
PatchPipette 664 (fix 79) · util 532 (224) · AutomationDebug 289 · experiment 233 · Autopatch 224 (fix 96) · Pipette 223 · drivers 171 (79) · Stage 132 · MultiPatch 114 · motion 100

## Hot functions (recent commits; file::function)
- PatchPipette/states/reseal.py::run 39, clean.py::run 39, approach.py::run 24, nucleus_collect.py::run 24, contact_cell.py::run 20, cell_detect.py::run 20; states/_base.py::_cleanup 20
- util/geometry.py::edge_cost 33, find_path 33 (only 2 authors: key-person risk)
- util/imaging/sequencer.py::acquire_z_stack 31
- experiment/orchestrator.py::_processCell 25 (10 fixes)
- Pipette/calibration.py::findNewPipette 20
- PatchPipette/statemanager.py::jobFinished 19
- Scientifica/scientifica.py::_doAutoZero 19
- Autopatch/cell_panel.py::clearCells 19 (8 fixes)
- Constructors: Stage 79, Pipette 78, MultiPatch 78, Manager 56, Camera 67, Sensapex 41 (all-time `__init__` totals)

## Caveats
- Function names come from git's hunk-header context (nearest preceding `def`/`class`), so `__init__` is not class-qualified and nested/class-level edits are attributed to the closest def. Treat function counts as pointers, not exact.
- Renames weren't followed: AutomationDebug is being replaced by Autopatch, so its churn is partly migration, not instability.
- "Test files" = count of test files mentioning the module name; a rough proxy, not coverage.
- Fix% is by commit-subject prefix; looser conventions undercount.
- High churn can mean actively developed (geometry.py, 153/153 recent), not fragile. High fix% plus high churn plus few authors is the real danger zone (Autopatch, cell_panel, orchestrator, fsm).

## Threads
Two threads are more likely to be a problem than any others: the `Camera` thread and the `GUI` thread.