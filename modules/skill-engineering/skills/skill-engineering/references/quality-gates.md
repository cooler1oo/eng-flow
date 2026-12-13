# Quality Gates (Single Source of Truth - Local Project Policy)

These thresholds and evaluation rules are the **single source of truth** for the local Skill Engineering Workflow release gate. They are local project policies, NOT official Anthropic or Tessl industry standards.

Machine-executable enforcement lives in `~/.gemini/config/plugins/eng-flow/modules/skill-engineering/scripts/evaluate_quality_gates.py` (output validated against `~/.gemini/config/plugins/eng-flow/contracts/schemas/quality-gates.schema.json`).

## Release Gate Table

| Gate | Policy Threshold | Measurement & Calculation | Missing / Incomplete Data Rule |
| --- | --- | --- | --- |
| Static Review score | >= 85 / 100 | `validate_skill.py` (20%) + description/content rubric judges via `score_review.py` (80%) | Missing or malformed Review JSON -> `BLOCKED` |
| Critical / severe issues | 0 unresolved | Validator `errors == 0` AND 0 unresolved Bucket D regressions (`bucket_summary.counts.D == 0` verified against `bucket_summary.items`) | Missing/malformed/contradictory `bucket_summary` or `INSUFFICIENT_DATA`/`UNCLASSIFIED` -> `BLOCKED` (never default D to 0); any validator error or Bucket D > 0 -> `FAIL` |
| Repeat stability & role integrity | >= 3 independent runs | Paired `(eval_id, run_number)` runs verified against `benchmark.runs` (`status == COMPARABLE`, `comparison.status == COMPARABLE`, `role_resolution.status == RESOLVED`, `paired_runs >= 3`, 0 validation notes) | `< 3` paired runs, ambiguous/conflicting config roles, duplicate keys, cross-artifact `skill_name` mismatch, or internal contradictions -> `BLOCKED` |
| Positive Weighted Uplift | `paired_delta > 0` | Structured criteria (`id`, finite `weight > 0`, `core`, `critical`): `WeightedScore = sum(w_i * pass_i) / sum(w_i)` across complete paired runs | `LEGACY_UNWEIGHTED`, `SUBJECTIVE_ONLY`, or coverage < 100% -> `BLOCKED`; `delta <= 0` -> `FAIL` |
| Core acceptance | 100% pass | Denominator = all `core: true` criteria across all required candidate (`with_skill`) runs. Every check must be measured and `PASS` | Any `NOT_MEASURED` or missing check -> `BLOCKED`; any `FAIL` -> `FAIL` |
| Key task regression (Critical) | 0 regressions | Paired `(eval_id, run_number)` comparison on every `critical: true` criterion: `with_skill_pass_rate >= baseline_pass_rate` | Missing pairs or `NOT_MEASURED` -> `UNKNOWN_INCOMPLETE` (`BLOCKED`); `with_skill < baseline` -> `FAIL` |
| Positive trigger recall | >= 90% target | Experiment B natural-trigger positive probes: `TP / (TP + FN)` | Missing/zero sample -> `BLOCKED`; `< 90%` requires documented exception (below) |
| Negative trigger specificity | >= 90% target | Experiment B near-miss negative probes: `TN / (TN + FP)` (report precision `TP / (TP + FP)` separately) | Missing/zero sample -> `BLOCKED`; `< 90%` requires documented exception (below) |
| Resource overhead | Recorded and assessed | Wall-clock time (`time_seconds`), tool-call count (`tool_calls`), output chars (`output_chars`) MUST be measured across all candidate paired runs; record `total_tokens` only when actually observed, else `null` (unmeasured) | Missing or null `time_seconds`, `tool_calls`, or `output_chars` -> `BLOCKED`; missing `total_tokens` alone does not block release when honestly marked `null` |

## Separation of Evidence Types

- **Review != Experiment A != Experiment B**: Static Review, forced-activation task performance (Experiment A), and natural-trigger accuracy (Experiment B) measure distinct properties and never substitute for one another.
- **Review weights != Experiment A criteria weights**: `config.json` (`0.2 / 0.4 / 0.4`) and `rubrics/*.json` dimension weights apply strictly to static Review. Experiment A uses independent per-task criterion weights defined in `evals.json`.
- **Objective Grader vs Blind Comparator**:
  - Objective Grader (`grading.json`) and Blind Comparator with structured criteria provide objective criterion pass/fail evidence.
  - Rubric-only Blind Comparator (`SUBJECTIVE_BLIND_COMPARATOR`) provides subjective pairwise quality evidence (overall score delta, win/loss/tie) and NEVER fabricates objective `pass_rate`, `weighted_score`, `core_acceptance`, or `critical_regression`. Rubric-only evidence alone cannot satisfy objective release gates (`BLOCKED`).

## Natural-Trigger Exception Policy

Natural-trigger results are mandatory evidence, while the 90% thresholds are policy targets rather than unconditional hard blockers. If recall or specificity is below 90%:

1. Record exact counts (`tp`, `fn`, `tn`, `fp`), sample sizes, recall, specificity, and precision.
2. Inspect false negatives/positives and apply a targeted fix when justified.
3. Document an explicit impact assessment.
4. Obtain explicit **user approval** (`user_approved: true`).
5. **Hard ceiling**: An unresolved high-impact trigger failure (`high_impact_unresolved: true`) is NEVER releasable, even with an exception record. Never silently relabel a target miss as a standard pass.

## Honest Status Labels & Persistence Blocking Rule

Overall release status MUST NOT be higher than the weakest required gate:

- **PASS** (`can_persist: true`): Every mandatory gate passes (with natural-trigger targets met or a valid user-approved low-impact exception). Persistence via `scripts/install_plugin.py --install --verify` or global skill publishing is allowed.
- **PARTIAL PASS** (`can_persist: false`): Core workflow runs, but specific capabilities are unverified or incomplete. Not release approval.
- **FAIL** (`can_persist: false`): One or more mandatory gates fail (Review < 85, validator critical error, Core < 100%, Critical regression, Bucket D regression, non-positive weighted uplift, or unapproved/high-impact trigger failure).
- **BLOCKED** (`can_persist: false`): Missing required evidence, `< 3` repeats, `LEGACY_UNWEIGHTED` or `SUBJECTIVE_ONLY` data lacking structured criteria, incomplete measurement coverage (`NOT_MEASURED`), or missing required external dependency.

**Mandatory Persistence Guard**: Whenever `status != "PASS"` (`can_persist == false`), DO NOT sync or persist the skill into global plugin/skill directories (enforced fail-closed by `execution-gate`).

## Machine Verification Command

```bash
python ~/.gemini/config/plugins/eng-flow/modules/skill-engineering/scripts/evaluate_quality_gates.py \
  --review <temp-dir>/review_score.json \
  --benchmark <eval-workspace>/iteration-N/benchmark.json \
  --trigger-eval <eval-workspace>/iteration-N/trigger_eval.json \
  --output <eval-workspace>/iteration-N/quality_gates_report.json
```
