# Estimator eval notes

- **Every config underestimates.** Difficulty bias -0.46 to -0.90, effort bias -0.54 to -1.05. MAE is 1.0-1.4 on a 0-5 scale.
- **Sonnet is the most accurate and the cheapest** (difficulty MAE 1.10-1.13 vs 1.21-1.38 for Opus; 2.5-2.8k output tokens vs 4.4-18k). More effort does not help.
- **Five concerns are underrated by 2+ points in every config:** #1 (prefix mismatch returns a different object; human 4, est. 1-2), #15 (skipped partial update leaves no trace; 4 vs 1), #16 (the mixin docstring's "from any one thread" claim; 4 vs 0), #37 (`asArray()` returned outside its lock; 3 vs 0), #34 (O(n) prefix check; 2 vs 0). The human ratings carry no explanations, so why these rate higher is not recorded; a plausible reading is that each fix means settling a threading or object-identity contract rather than editing one line.
- **The risk lookup was barely used:** 0-9 calls per agent, and two agents never called it. The skill presents it as optional ("if you have the churn data"), so agents skip it.
- Inputs: churn mined at a later mini-rig HEAD (0aac326b2); the PR head is not in that history, so the PR's own edits don't inflate risk.
