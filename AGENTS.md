# Niles

Read [README.md](README.md) and the relevant [development notes](docs/Development.md).

## Decisions

- Let the local model interpret intent and propose tools. Code validates arguments,
  permissions, confirmations, source evidence and resource limits. Never delegate consent.
- Explicit source choices win. Protect private turns before generating titles, saving
  history, loading unrelated context or sending anything externally.
- Prefer the existing tool loop and direct, verified retrieval. No extra inference,
  framework or paid service to replace a rule. Keep useful deterministic fast paths.
- Test unfamiliar paraphrases, not individual benchmark answers. Compare quality,
  model calls and median/p95 latency before removing a guard or changing routing.
  Synthetic CI checks do not replace local model runs.

## Resume Niles Simplification

For `Niles` commands, use the **Niles Simplification** milestone. Reply in German.
AP numbers refer to issue title prefixes, not GitHub issue numbers.

- `Niles Status` — report progress, blockers and the next free AP. Read only.
- `Niles Weiter` — resume the assigned AP or start the lowest free unblocked AP.
  If ownership is unclear, ask.
- `Niles AP03` — work on the specified AP if unblocked; otherwise report blockers.
- `Niles Prüfe AP03` — review each acceptance criterion with evidence as PASS,
  FAIL or UNKNOWN. Read only. Replace AP03 with the requested ID.

The [milestone](https://github.com/gerfru/Niles/milestone/1) tracks progress, not chat history.
Read the [decision record](https://github.com/gerfru/Niles/blob/927b4e2/docs/SIMPLIFICATION.md) for scope and trade-offs.
Start with [01 (baseline)](https://github.com/gerfru/Niles/issues/30) before product changes.

```sh
gh api 'repos/gerfru/Niles/issues?milestone=1&state=open' --jq 'sort_by(.title)[] | [.number,.title] | @tsv'
```

Read the relevant issues, comments and linked PRs. Check `git status -sb`
and the latest commits before resuming. If GitHub is unavailable, do not guess
completion. See [evaluation](https://github.com/gerfru/Niles/blob/4a6e85dc4be501be57edf536ff00474d0c9010fc/evaluation/README.md) and [known findings](https://github.com/gerfru/Niles/blob/927b4e2/docs/OPEN-ISSUES.md).

For non-read-only tasks, comment on the issue before pausing: branch/commit or PR, completed work,
commands and results, blockers, next concrete step. Never publish private data.
Link partial PRs without auto-closing the issue. Close only after merge and
verified acceptance; missing measurements are not a pass.

## Niles Evaluation

For `Eval` requests, use this section instead of the product workflow above.
Reply in German. Read [evaluation](docs/Evaluation.md) and
[known findings](https://github.com/gerfru/Niles/blob/927b4e2/docs/OPEN-ISSUES.md). Check GitHub issues, dependencies,
comments, branches, PRs and CI for **Niles Evaluation Simplification**.
If the relevant issue or its acceptance criteria are missing, report the gap.

- `Eval Status` — report progress, blockers and next free AP. Read only.
- `Eval Weiter` — resume the assigned AP or start the lowest free unblocked AP.
  If ownership is unclear, ask. `Eval AP03` targets that AP explicitly.
- `Eval Prüfe AP03` — review each criterion with evidence as PASS, FAIL or
  UNKNOWN. Read only. Replace AP03 with the requested ID.

Implement one AP per task. Reuse its branch and PR, otherwise branch from
current main. Preserve concurrent work, coverage, source links and original
evidence. Use isolated synthetic data. Never load .env or export holdouts.
Test the change, open or update the PR and record checks, gaps and next step
in the handoff. No auto-merge. Missing local measurements stay UNKNOWN.
