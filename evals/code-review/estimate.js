// Workflow script: runs estimating-review-effort across configs on findings built from the dataset.
export const meta = {
  name: 'estimator-eval',
  description: 'Run estimating-review-effort across model/effort configs on findings built from the PR 652 concerns',
  phases: [{ title: 'Estimate' }],
}

const A = args

const prompt = (out) => `Use the skill in ${A.skillFile}: read it and follow it.

Inputs:
- Findings to estimate: ${A.findings}
- Worktree of the change (read-only; do not edit, commit or check out anything in it): ${A.worktree}
- Risk lookup: run \`${A.riskCommand} --repo ${A.worktree} --churn ${A.churn} --human-risks ${A.humanRisks} <path>::<Name>\`

Instead of returning the annotated findings as markdown, write a JSON file to ${out} with the Write tool, shaped exactly like this:
{"findings": [{"id": "F17", "difficulty": 4, "solutions": [{"id": "F17.1", "effort": 3}]}]}
Include every finding once, with its id as given. difficulty and effort are integers 0-5. Give each solution an effort, equal to the finding's difficulty when you see no difference. Then reply with only that path.`

const results = await parallel(A.configs.map(cfg => () => {
  const key = `${cfg.model}-${cfg.effort}`
  const out = `${A.runDir}/${key}.json`
  return agent(prompt(out), { label: `estimate:${key}`, phase: 'Estimate', model: cfg.model, effort: cfg.effort })
    .then(r => (r == null ? null : { key, estimates: out }))
}))
const missing = A.configs.length - results.filter(Boolean).length
if (missing) log(`${missing} of ${A.configs.length} configs produced no result`)
return results.filter(Boolean)
