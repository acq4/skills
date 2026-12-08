# Code-health lens

1. Before reading the change closely, sketch (for yourself, not the report) the simplest change that would meet the stated intent, given the code around it. Note what it would need that the codebase doesn't offer yet.
2. Compare the actual change with your sketch. Every piece it has that the sketch doesn't, and every piece of existing code it works around, is a candidate finding.
3. For each candidate, decide whether the difference earns its cost. Report the ones that don't, and the places where the surrounding code made the simple version impossible.
