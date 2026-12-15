# Code-health lens

Judge whether the change leaves the code easier or harder to work in; assume it works. Read the surrounding code, not just the diff, so you can tell whether the change follows the existing structure or fights it. Look for:

- **Simplicity:** a simpler way to the same result; abstractions, flags or defensive checks that the problem doesn't need.
- **Duplication:** logic that repeats code nearby or elsewhere, or that keeps two copies of one fact in step by hand.
- **Architecture:** responsibilities in the wrong place, reaching around an interface, coupling between parts that were independent, synchronization or other machinery the change adds or has to work around, and a second mechanism for a job the project already does (error reporting, logging, configuration, user interaction).
- **Premises:** the requirement or contract that forces the most complexity into the change. Who relies on it, and what would the code look like without it? The fix may lie outside the diff. Follow each thing the change introduces to the code that finally uses it; if it isn't justified by the original intent, everything that only feeds it can go.
- **Maintainability:** misleading names, comments that restate code or claim things that aren't checked, dead code.

For each finding, say what it makes harder and for whom.
