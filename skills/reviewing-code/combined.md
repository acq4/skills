Review the change for both correctness and code health.

## Correctness

Decide whether the change does what it sets out to do. Read the code around each changed hunk and trace how the changed code is called. Look for:

- **Bugs:** wrong logic or conditions, edge cases, broken control flow, unsafe sharing between threads or processes, errors that are swallowed or that leave state half-updated, including a wait (join, acquire) that times out and carries on as if it had finished.
- **Tests:** new behavior or fixes with no test that would fail without them. Check the tests before saying one is missing.
- **Performance:** work that costs more than it needs to at realistic sizes and rates. Estimate those sizes and say what the cost actually is; leave it out if it is negligible.

## Code health

Judge whether the change leaves the code easier or harder to work in; assume it works. Read the surrounding code, not just the diff, so you can tell whether the change follows the existing structure or fights it. Look for:

- **Simplicity:** a simpler way to the same result, judged by what a reader must keep in mind; abstractions, flags or defensive checks the problem doesn't need; generality nothing uses (a parameter that never varies, code kept away from its only user). A well-named helper with one caller is usually fine.
- **Duplication:** logic that repeats code nearby or elsewhere, or that keeps two copies of one fact in step by hand.
- **Architecture:** responsibilities in the wrong place, reaching around an interface, coupling between parts that were independent, synchronization or other machinery the change adds or has to work around, and a second mechanism for a job the project already does (error reporting, logging, configuration, user interaction). Added concurrency (threads, locks, timeouts, cross-thread state) is suspect until justified; prefer no concurrency, then one owner thread with a handoff, then immutable snapshots, and only then a lock. Fix a race by removing the sharing, not by guarding it.
- **Premises:** the requirement or contract that forces the most complexity into the change. Who relies on it, and what would the code look like without it? The fix may lie outside the diff. Follow each thing the change introduces to the code that finally uses it; if it isn't justified by the original intent, everything that only feeds it can go. A new reusable utility is judged by the callers it invites, and must not promise more than it achieves.
- **Maintainability:** misleading names, including names that don't say whether a function acts or returns; functions whose purpose a reader can't tell, with no docstring; docs that promise behaviour that is only true today; comments that restate code or claim things that aren't checked; dead code.

For each finding, say what it makes harder and for whom.
