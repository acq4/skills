# Tests lens

Decide whether the tests would catch this change breaking. For each new behaviour, fix or edge case, find the test that would fail without it; read the tests before saying one is missing. Look also for code paths that are meant to produce the same result but that no test compares. For each gap, say what could break unnoticed.
