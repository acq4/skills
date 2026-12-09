# Premises lens

Find the requirements and contracts that force the most complexity into the change, whether they come from the stated intent or from the surrounding code. For each: who relies on it, now and plausibly later (code that much else builds on serves future callers too), what the code would look like without it or with a weaker version, and whether what it buys is worth what it costs. Report the ones whose cost is out of proportion, even when the fix lies outside the diff.
