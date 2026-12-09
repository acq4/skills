// Workflow script: runs reviewing-code across configs and lens variants, then grades each review.
export const meta = {
  name: 'code-review-sweep',
  description: 'Run reviewing-code across model/effort configs and lens variants, then grade each review against the PR 652 concerns',
  phases: [{ title: 'Review' }, { title: 'Grade', model: 'opus' }],
}

const A = args
const fx = A.fixture
const items = []
for (const cfg of A.configs)
  for (const [variant, lenses] of Object.entries(A.variants))
    for (let rep = 1; rep <= (A.reps || 1); rep++)
      items.push({ cfg, variant, lenses, rep, key: `${cfg.model}-${cfg.effort}-${variant}-r${rep}` })

const reviewerPrompt = (lens, out) => `Use the reviewing-code skill files in ${A.skillDir}: read SKILL.md, then the lens file ${lens}, and follow them.

Inputs:
- Worktree (read-only; do not edit, commit or check out anything in it): ${fx.worktree}
- Base: branch ${fx.base.branch} at ${fx.base.sha}
- Head: branch ${fx.head.branch} at ${fx.head.sha}
- Paths in scope: ${fx.scope.join(', ')}
- Stated intent:
${fx.intent}

Write your full report to ${out} with the Write tool, then reply with only that path.`

const results = await pipeline(
  items,
  it => parallel(it.lenses.map(lens => () => {
    const out = `${A.runDir}/${it.key}-${lens.replace(/\.md$/, '')}.md`
    return agent(reviewerPrompt(lens, out), {
      label: `review:${it.key}-${lens.replace(/\.md$/, '')}`, phase: 'Review',
      model: it.cfg.model, effort: it.cfg.effort,
    }).then(r => r == null ? null : out)
  })),
  (reviews, it) => {
    const ok = reviews.filter(Boolean)
    if (ok.length < it.lenses.length) {
      throw new Error(`${it.key}: only ${ok.length} of ${it.lenses.length} lens reviews came back`)
    }
    const out = `${A.runDir}/${it.key}.matches.json`
    return agent(`Follow the grading instructions in ${A.graderPrompt}.\n\nDataset JSON: ${A.datasetJson}\nReview files (one review, possibly in several parts): ${ok.join(', ')}\nWrite the matches JSON to: ${out}\n\nReply with only that path.`,
      { label: `grade:${it.key}`, phase: 'Grade', model: 'opus', effort: 'xhigh' })
      .then(r => {
        if (r == null) throw new Error(`${it.key}: grader produced no matches file`)
        return { key: it.key, reviews: ok, matches: out }
      })
  },
)
const missing = items.length - results.filter(Boolean).length
if (missing) log(`${missing} of ${items.length} items produced no result`)
return results.filter(Boolean)
