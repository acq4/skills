# Luke-review edits: A/B on two datasets

`skill-old/` is `reviewing-code` at `59a6128`; `skill-new/` adds the edits made after Luke's review of PR 652: concurrency and timed waits (bugs, architecture), doc promises, docstrings and doing-vs-returning names (maintainability), reasoning about cognitive load and unused generality (simplicity), reusable utilities (premises), removal-first solutions and an Importance floor for written project rules (SKILL.md). Default lens set (full split), 2 reps per arm.

Reviewers and graders ran as omp `task` agents, Opus at the agent's default effort, because setting effort after spawn failed for all 72 agents ("does not have a live session"). Both arms ran the same way, so the comparison holds, but the effort is not the `high` of the earlier sweeps; keys say `opus-default`. No token counts: there are no Workflow transcripts.

## Camera.py (`pr-652-camera-suggestions.md`, at `8fe76c6`): regression check

| arm | recall r1 | recall r2 | mean | zero-rated hits (r1, r2) | over-action (r1, r2) |
|---|---|---|---|---|---|
| old | 0.63 | 0.74 | 0.69 | 3, 3 | 3, 3 |
| new | 0.69 | 0.73 | 0.71 | 3, 1 | 3, 3 |

No regression; the difference is within rep-to-rep noise (0.63 vs 0.74 for the same arm).

## Luke's review (`pr-652-luke-review.md`, whole PR at `84a26ece`, 11 files in scope)

| arm | recall r1 | recall r2 | mean | zero-rated hits (r1, r2) | solution quality (r1, r2) | importance MAE (r1, r2) |
|---|---|---|---|---|---|---|
| old | 0.67 | 0.67 | 0.67 | 2, 1 | 0.60, 0.50 | 0.92, 0.89 |
| new | 0.86 | 0.77 | 0.82 | 2, 1 | 0.69, 0.64 | 0.67, 0.61 |

Per concern (✓ full, ½ half credit, · missed):

| # | concern | imp | old r1 | old r2 | new r1 | new r2 |
|---|---|---|---|---|---|---|
| 1 | reader join times out and carries on | 4 | ✓ | ✓ | ✓ | ✓ |
| 2 | emitter stop() bounded join, then abandons | 4 | ✓ | ✓ | ✓ | ✓ |
| 3 | `_partialLock` unneeded | 3 | ✓ | ✓ | ✓ | ✓ |
| 4 | locks only survive the abandoned emitter | 3 | ✓ | ✓ | ✓ | ✓ |
| 5 | emitter pulls every device per wake | 3 | · | · | ½ | · |
| 6 | `PartialRun` in util, one user | 2 | · | · | · | · |
| 7 | mixin vs composition | 2 | · | · | · | · |
| 8 | settlement beside MetaArray info | 2 | · | · | · | · |
| 9 | live curve separate from final curve | 3 | ½ | ½ | ½ | ½ |
| 10 | `updateInterval()` recomputes a constant | 1 | · | · | · | ½ |
| 11 | `exposureOnsets` single caller | 2 | ½ | · | · | ½ |
| 12 | `startsHigh` (Luke's wrong premise) | 0 | · | · | · | · |
| 13 | Laser switch mean-downsampled | 1 | ½ | · | ½ | ½ |
| 14 | RepaintBudget throttle | 3 | ½ | ½ | ✓ | ✓ |
| 15 | user guide describes removed filters | 2 | · | · | ✓ | ✓ |
| 16 | `validSamples` "currently always" promise | 3 | ✓ | ✓ | ✓ | ✓ |
| 17 | incidental promises in docstrings | 3 | ½ | ½ | ✓ | ½ |
| 18 | missing docstrings | 3 | · | · | ½ | ½ |
| 19 | doing-vs-returning names | 2 | · | · | ½ | ✓ |

- The gains are the docs and names concerns (15, 17, 18, 19) and the throttle as a shared utility (14).
- On this fresh whole-PR review the old skill already catches the concurrency concerns (1–4). The loop missed or caused them because fixes introduced them and later rounds reviewed only the fixes; this sweep cannot measure that.
- Still missed by both arms: placement and structure questions (5–8, 9 only at half credit).
- Solution 2.3 ("keep the bounded join, add locks", quality 0) is proposed in every run of both arms, as an alternative beside 2.1; removal-first ordering doesn't stop reviewers listing it, and the scorer counts any proposal.

## Caveats

- Every rating in `pr-652-luke-review.md` was proposed by an agent from Luke's comments, not by a person.
- The same agent wrote the dataset and the skill edits, and the dataset is the PR the edits were drawn from: this is training-set recall, not a held-out test.
- 2 reps per arm; rep-to-rep spread is up to 0.11.
