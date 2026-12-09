# Correctness lens

Decide whether the change does what it sets out to do. Read the code around each changed hunk and trace how the changed code is called. Look for:

- **Bugs:** wrong logic or conditions, edge cases, broken control flow, unsafe sharing between threads or processes, errors that are swallowed or that leave state half-updated.
- **Tests:** new behaviour or fixes with no test that would fail without them. Check the tests before saying one is missing.
- **Performance:** work that costs more than it needs to at realistic sizes and rates. Estimate those sizes and say what the cost actually is; leave it out if it is negligible.
