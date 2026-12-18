# Premises lens

Find the requirements and contracts that force the most complexity into the change, whether they come from the stated intent or from the surrounding code. For each: who relies on it, now and plausibly later (code that much else builds on serves future callers too), what the code would look like without it or with a weaker version, and whether what it buys is worth what it costs. Report the ones whose cost is out of proportion, even when the fix lies outside the diff.

Follow each thing the change introduces (a type, a method every implementer must provide, a signal, a control the user sees) to the code that finally uses it, and ask whether that use achieves what the intent says it is for. If the end use cannot do its job, does a job that isn't needed, or does a job the project already does elsewhere, then it and everything that exists only to feed it can go. Rate such a finding by the reduced complexity, not just by the cost where you found it.

A new reusable utility or base interface is a foundation: judge it by the callers it invites, not only by its first one. Check that its name and docs promise only what it achieves; a heuristic with a tuning knob nobody sets, presented as solving the problem, is a finding.
