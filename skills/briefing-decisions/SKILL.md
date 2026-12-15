---
name: briefing-decisions
description: Use when a question about a code change needs a human decision and the human has not read the code; turns it into a self-contained brief with the problem, the options and their costs, and a recommendation.
---

# Briefing decisions

The reader knows what the change is for and how the system is built, but has not read this change. A brief must let them decide without opening the diff.

## Brief

**Q2 of 4: one-line question**

- **Where it sits:** what this part of the system does, in terms of the architecture the reader knows; then what the change does here. Quote the code the decision is about (path:line, trimmed to the part that matters).
- **Why it's a question:** what goes wrong or what is in tension, and when it matters. Name the intent or decision (D3) it touches.
- **Options:** a, b, c, … For each: what the code would do, what it costs (work, complexity, performance, risk), what it rules out later, and how easily it is reversed. Include leaving it as it is when that is viable.
- **Recommendation:** a letter, and why in a sentence or two.
- **What it depends on:** anything only the reader can know or check that would change the answer, if there is any.

End with: answer with a letter, add conditions if you like, or say "walk me through it". Then name the other questions still open.

## Walking through

Go one piece at a time: where it sits, then why it's a question, then each option. After each, stop and check the reader follows; answer their questions from the code. Give the recommendation only after they have seen the options.

## The answer

Return the question, the chosen option, the reader's reasons and conditions in their own words, and the options turned down.
