---
name: skill-optimizer
description: "Independently audit, score, evaluate, and diagnose Agent Skills using static rubric reviews and empirical A/B task evaluations. Use when reviewing SKILL.md quality, checking trigger accuracy, running baseline vs with-skill evals, diagnosing regressions or redundant criteria, auditing bundle files, or verifying that a skill produces repeatable behavioral improvement. Do not use for authoring a brand-new skill from scratch (use skill-creator instead). （如对技能做静态 Rubric 评分或 A/B 实证评测）"
---
# Skill Optimizer

Independent auditing, empirical evaluation, and optimization diagnosis engine for Agent Skills in this Harness, adapted from Tessl `skill-optimizer` and `default-skill-review`.

## Role Boundary

`skill-optimizer` is the **independent auditor and evaluator**. Never trust `skill-creator` self-assessments or accept untested claims of improvement. Distinguish strictly between:

- **Review**: Static inspection of the skill bundle (`SKILL.md` + `references/` + `scripts/` + `assets/`) against structured rubrics. Checks quality of writing, structure, and routing signals; does NOT prove runtime task improvement.
- **Eval**: Empirical execution of real tasks comparing no-skill baseline against with-skill runs. Proves whether the skill actually improves agent behavior.

Release thresholds and blocking rules live exclusively in `~/.gemini/config/plugins/eng-flow/modules/skill-engineering/skills/skill-engineering/references/quality-gates.md` (single source of truth).

## Workflow A: Independent Review (Static Quality Audit)

Run Review before expensive task evals to catch structural and clarity defects early.

### Step A1: Deterministic Validation (Weight 20%)

Run the bundled validator and save JSON output:

```bash
python ~/.gemini/config/plugins/eng-flow/modules/skill-engineering/scripts/validate_skill.py <path-to-skill-dir> --json > <temp-dir>/validation.json
```

Inspect all `errors` and `warnings` (YAML validity, naming rules, invocation-aware trigger rules, broken links, orphaned bundle files, Python/JS syntax, body line count). User-invoked skills (`disable-model-invocation: true`, treated as a policy marker in this Harness rather than a platform hard block) do not require model-facing trigger wording.

### Step A2: Independent Rubric Judging (Weights: Description 40%, Content 40%)

Dispatch a fresh **Reviewer subagent** via `invoke_subagent` (isolated from authoring context) providing:

- The target `SKILL.md` and bundle file listing (read referenced files only when verifying progressive disclosure)
- `references/rubrics/description.json` (4 dimensions, scale 1 to 5: `specificity`, `trigger_term_quality`, `completeness`, `distinctiveness_conflict_risk`)
- `references/rubrics/content.json` (4 dimensions, scale 1 to 5: `conciseness`, `actionability`, `workflow_clarity`, `progressive_disclosure`)

Require the Reviewer subagent to quote verbatim phrases, match rubric anchors (using anti-drift checks on neighboring anchors), and output JSON with `description.scores`, `content.scores`, and concrete `suggestions`. Save judge output to `<temp-dir>/judge_eval.json`.

### Step A3: Compute Deterministic Score and Prioritize Findings

Run the bundled scorer:

```bash
python ~/.gemini/config/plugins/eng-flow/modules/skill-engineering/scripts/score_review.py <temp-dir>/validation.json <temp-dir>/judge_eval.json --rubrics-dir ~/.gemini/config/plugins/eng-flow/modules/skill-engineering/skills/skill-optimizer/references --threshold 85
```

Note: The Review weights (`0.2 / 0.4 / 0.4`) and rubrics are local adaptations of Tessl `default-skill-review`, and apply ONLY to static Review. The >= 85/100 release gate and Experiment A criteria weights are local project policies defined in `~/.gemini/config/plugins/eng-flow/modules/skill-engineering/skills/skill-engineering/references/quality-gates.md`, not official Tessl or Anthropic standards.

Present findings ordered by priority:

1. **Critical**: Validator `errors`, broken references, unsafe shell commands, missing frontmatter.
2. **High**: Missing `Use when...` trigger clause, first/second-person description, low actionability or conciseness (<= 2/5), missing validation checkpoints on risky operations.
3. **Medium**: Orphaned bundle files, moderate rubric gaps (3/5), cross-file contradictions.
4. **Low**: Minor formatting warnings.

For each fix recommendation, provide exact `Before`, `After`, target dimension, and `Why`. Hand fixes back to `skill-creator` or apply only after explicit approval, then re-run Steps A1 to A3 to verify score delta.

## Workflow B: Empirical Evaluation (Runtime Proof)

Run TWO distinct experiments and report them separately. Never conflate them.

### Experiment A: Forced-Activation Content Eval

Purpose: Measure whether the skill's instructions genuinely improve task execution when loaded.

1. **Design realistic scenarios with structured criteria**: Create 3 to 5 concrete tasks in `evals.json` (following `contracts/schemas/evals.schema.json`) with structured `criteria` (`id`, `description`, positive finite `weight`, independent `core` and `critical` booleans). Legacy string `expectations` are supported only as `LEGACY_UNWEIGHTED` and cannot certify weighted/core/critical release gates.
2. **Run paired isolated subagents**: For each scenario (and at least 3 independent repeats before release), dispatch parallel `invoke_subagent` calls:
   - **Baseline (`without_skill`)**: Raw task prompt only.
   - **With-skill (`with_skill`)**: Task prompt plus explicit instruction to load and follow the target skill.
   - Keep model, tools, environment, and grading criteria identical.
3. **Independent Grading or Blind Comparison**:
   - **Objective Grader path**: Dispatch a Grader subagent following `references/grader.md` to write `<eval-dir>/<config>/run-<N>/grading.json` with `criterion_results` (`criterion_id`, `status` in `PASS|FAIL|NOT_MEASURED`, `evidence`).
   - **Blind Comparator path**: Dispatch a Comparator subagent following `references/comparator.md` WITHOUT revealing which output is `with_skill` or `without_skill`. Save the raw blind output to `comparison.json` (never overwrite it) and save the A/B identity mapping in a separate orchestrator-only `blind_mapping.json` (following `contracts/schemas/blind-mapping.schema.json`). Only AFTER Comparator finishes, unblind via `modules/skill-engineering/scripts/adapt_comparator.py` (or let `aggregate_benchmark.py` invoke it automatically) to produce a Canonical Evaluation Record (`contracts/schemas/canonical-record.schema.json`). Rubric-only comparisons never fabricate objective `pass_rate`.
4. **Aggregate**: Compute paired objective stats, weighted score, Core 100%, Critical zero-regression, blind comparator summary, and 4-bucket classification with:

```bash
python ~/.gemini/config/plugins/eng-flow/modules/skill-engineering/scripts/aggregate_benchmark.py <eval-workspace>/iteration-N \
  --evals-file <path/to/evals.json> \
  --skill-name <skill-name> \
  --executor-model <actual-executor-model> \
  --analyzer-model <actual-analyzer-model>
```

Omit metadata flags (or pass `--run-metadata`) if a model identifier is unknown; unknown metadata stays `null` and is never filled with placeholders like `<model-name>`. Automatic Candidate/Baseline role detection is permitted ONLY for unambiguous standard pairs (one of `with_skill`/`new_skill`/`candidate` paired with one of `without_skill`/`old_skill`/`baseline`); for any custom configuration names or >2 configurations, you MUST specify `--candidate-config` and `--baseline-config` (or declare roles in `run_metadata.json`), otherwise aggregation fails closed as `INCONCLUSIVE`.

### Experiment B: Natural-Trigger Activation Probe

Purpose: Verify whether the Harness naturally activates the skill on intended tasks and stays quiet on near-miss non-trigger tasks.

1. Prepare balanced realistic prompts:
   - **Positive triggers**: Concrete user tasks that need the skill without naming it explicitly.
   - **Near-miss negative triggers**: Prompts sharing domain keywords that should NOT invoke the skill.
2. Dispatch fresh isolated `invoke_subagent` runs with the raw user prompt only (NO instruction to load the skill).
3. Inspect each transcript via `read_file` on the subagent transcript to observe whether the Antigravity skill loader was called on the target skill.
4. Compute Positive Trigger Recall (`TP / (TP + FN)`) and Negative Trigger Specificity (`TN / (TN + FP)`) against the policy targets and exception rules in `~/.gemini/config/plugins/eng-flow/modules/skill-engineering/skills/skill-engineering/references/quality-gates.md`. Report positive predictive precision (`TP / (TP + FP)`) separately; never label specificity as precision.

## Workflow C: Four-Bucket Triage and Root-Cause Diagnosis

Classify every evaluated criterion from Experiment A using the mutually exclusive, exhaustive priority decision tree implemented in `aggregate_benchmark.py` (threshold `0.80` on `[0.0, 1.0]` pass rates):

1. **Missing or invalid data**: If baseline or with-skill rate is missing or unpaired, classify as `INSUFFICIENT_DATA`; if out of `[0.0, 1.0]` or non-numeric, classify as `UNCLASSIFIED`. Never force incomplete data into A/B/C/D.
2. **Bucket D (Regression, highest priority)**: `with_skill < baseline`. Inspect for ambiguity, cross-file contradictions, or buried key rules; simplify or clarify rather than adding bloat.
3. **Bucket C (Redundant)**: Not D, and `baseline >= 0.80` (regardless of whether `with_skill == baseline` or `with_skill > baseline`). The agent already passes without the skill; flag for removal or harden the scenario.
4. **Bucket A (Working well)**: Not D and not C (`baseline < 0.80`), `with_skill >= 0.80`, and `with_skill > baseline`. Preserve untouched.
5. **Bucket B (Skill gap)**: All remaining valid pairs (`baseline < 0.80` and `with_skill < 0.80`, including `with_skill == baseline < 0.80`). Highest-impact fix target; add explicit, concrete instructions or bundled scripts.

Scan across all bundle files (`SKILL.md`, `references/*`) for contradictions before proposing fixes. Cap automated improvement loops at 2 iterations before reporting back to the user.

## Bundled Resources

- `references/config.json`: Adapted Tessl static Review weights (`validation_weight: 0.2`, `description: 0.4`, `content: 0.4`).
- `references/rubrics/description.json`: Adapted Tessl 1 to 5 anchored description rubric.
- `references/rubrics/content.json`: Adapted Tessl 1 to 5 anchored content rubric.
- `references/grader.md`: Independent subagent grading protocol (structured `criterion_results` + legacy compatibility).
- `references/comparator.md`: Blind A/B output comparison protocol and unblinding handoff.
- Shared JSON Schemas under `~/.gemini/config/plugins/eng-flow/contracts/schemas/` (`config`, `rubric`, `criterion`, `evals`, `grading`, `comparison`, `blind-mapping`, `canonical-record`, `benchmark`, `quality-gates`): Formal Draft 2020-12 JSON Schemas for all Review, Eval, Comparator, Benchmark, and Quality Gate artifacts.
- Shared scripts under `~/.gemini/config/plugins/eng-flow/modules/skill-engineering/scripts/`: `validate_skill.py`, `score_review.py`, `adapt_comparator.py`, `aggregate_benchmark.py`.

## Environment Limitations (Honest Disclosure)

- Tessl CLI commands (`tessl review run`, `tessl eval run`, `tessl scenario generate`, `tessl plugin lint`) and Tessl cloud sandboxes are unavailable in this Harness; all reviews and evals run locally via Python scripts and isolated `invoke_subagent` sessions.
- Cross-model comparison (`compare-skill-model-performance`) is unavailable in this single-model Harness.
- Exact per-subagent token telemetry is not returned by `invoke_subagent`; report wall-clock duration, tool-call count, and output size, and mark exact token cost as `null` (unmeasured).
