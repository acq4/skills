# Agent skills

A collection of agent skills and tools to build and evaluate them.

## Code review

The first skill is [code review](skills/code-review/SKILL.md). It is written as a
portable `SKILL.md` and can be installed in Claude Code or OMP:

```sh
mkdir -p .claude/skills .agent/skills
cp -R skills/code-review .claude/skills/
cp -R skills/code-review .agent/skills/
```

Claude Code discovers project skills under `.claude/skills/`; OMP discovers
project skills under `.agent/skills/`.

The [PR 652 review examples](data/code-review/pr-652-camera-suggestions.md) are
an unannotated dataset for future human review. Blank verdicts are intentional:
the examples are not ground truth and must not be used as preference or tuning
labels until a human has reviewed and annotated them.
