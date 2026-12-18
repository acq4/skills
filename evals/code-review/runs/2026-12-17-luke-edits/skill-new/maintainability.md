# Maintainability lens

Judge whether the next person to read, debug or change this code will understand it; assume it works. Look for misleading names, comments that restate the code or claim things nothing checks, errors and fallbacks that happen silently and leave nothing for someone debugging later, and dead code. Look also for:

- functions with no docstring whose purpose, arguments or return value a reader can't tell from the name and signature, and docstrings that break the project's own rules for them;
- names that don't say whether a function acts or returns a value (a `wait()` that returns a duration reads better as `remainingTime()`), and value-named functions that block, lock or do costly work without saying so;
- docs that promise more than callers should rely on. Separate policy the project means to keep from what happens to be true today (which thread runs a callback, bit-for-bit identity, timing, "currently always"), and recommend deleting the latter rather than correcting it. User docs describe what exists; a removed feature gets an error message, not a paragraph.

For each, say what that person would get wrong.
