---
name: skill-engineering
description: "Orchestrate the end-to-end Skill Engineering Workflow across authoring, baseline testing, independent rubric review, empirical A/B evaluation, targeted iteration, and release gating. Use when managing the full lifecycle of creating, auditing, benchmarking, or releasing an Agent Skill using both skill-creator and skill-optimizer together. Do not use for isolated quick edits when only authoring (skill-creator) or only auditing (skill-optimizer) is requested. （如执行技能创建、审计、评测与发布全流程）"
---
# Skill Engineering Workflow

Unified orchestrator coordinating `skill-creator` (Author) and `skill-optimizer` (Independent Auditor and Evaluator) across a 7-phase, evidence-driven skill lifecycle.

## Architecture

- **Author**: `skill-creator` (requirements, baseline, drafting, targeted fixes, packaging).
- **Auditor / Evaluator**: `skill-optimizer` (static rubric Review, Experiment A content eval, Experiment B natural-trigger probe, 4-bucket diagnosis).
- **Single Policy Source**: Read `references/quality-gates.md` for all release thresholds, evidence rules, and status definitions, and `references/evaluation-protocol.md` for A/B controls and overfitting prevention.

## Standard 7-Phase Production Pipeline

Execute phases in order and maintain handoff artifacts (requirements, structured `evals.json`, baseline logs, review JSON, canonical evaluation records, `benchmark.json`, `trigger_eval.json`, and `quality_gates_report.json`) between phases.

### Phase 1: Requirements Definition (`skill-creator`)

Define problem, users, skill type (discipline vs technique vs reference), trigger and non-trigger scenarios, expected and forbidden behaviors, and structured acceptance criteria (`id`, `description`, `weight > 0`, `core`, `critical`). Clarify ambiguous requirements before authoring.

### Phase 2: No-Skill Baseline (`skill-creator`)

Run isolated `invoke_subagent` baseline tasks WITHOUT the skill. Record failures, omissions, rationalizations, duration, and tool calls. If baseline already passes cleanly, stop and avoid creating an unnecessary skill.

### Phase 3: Minimal Skill Authoring (`skill-creator`)

Draft the minimal `SKILL.md` (<500 lines) and necessary `references/` or `scripts/` addressing observed baseline failures. Run `validate_skill.py` until 0 errors remain.

### Phase 4: Independent Review (`skill-optimizer`)

Load `skill-optimizer` and run Workflow A (deterministic validation + isolated Reviewer subagent scoring adapted Tessl rubrics + `score_review.py`). Never skip this phase based on author confidence. If Review fails the gate defined in `references/quality-gates.md`, return to `skill-creator` for fixes.

### Phase 5: Empirical Eval (`skill-optimizer`)

Follow `references/evaluation-protocol.md` and run both:

- **Experiment A (Forced Activation)**: Baseline vs With-Skill paired subagent runs, graded independently (via Grader or Blind Comparator + `adapt_comparator.py`), aggregated via `aggregate_benchmark.py`, and classified into mutually exclusive Buckets A/B/C/D.
- **Experiment B (Natural Triggering)**: Fresh subagent probes on positive and near-miss negative prompts.

Repeat key scenarios at least 3 times before final release.

### Phase 6: Targeted Fix and Iterate (`skill-creator` -> `skill-optimizer`)

For each Bucket D (regression) and Bucket B (gap) finding, log: root cause, exact edit, expected impact, and verification test. Re-run Review and Eval. Stop once quality gates pass or after 2 improvement rounds (escalate to user if stuck).

### Phase 7: Release Gate and Persistence (Mandatory Blocking Gate)

Prefer running Phases 4-7 through the native Antigravity orchestrator entrypoint (plugin root defaults to `~/.gemini/config/plugins/eng-flow`, overridable via `$ENG_FLOW_PLUGIN_ROOT`):

```text
ScriptPath: ~/.gemini/config/plugins/eng-flow/workflows/entrypoints/skill_eval.workflow
Args: {"skill_name": "<name>", "skill_dir": "<abs-path>", "eval_workspace": "<abs-path>", "eval_prompts": ["..."]}
```

Or invoke the shared gate evaluator directly:

```bash
python ~/.gemini/config/plugins/eng-flow/modules/skill-engineering/scripts/evaluate_quality_gates.py \
  --review <temp-dir>/review_score.json \
  --benchmark <eval-workspace>/iteration-N/benchmark.json \
  --trigger-eval <eval-workspace>/iteration-N/trigger_eval.json \
  --output <eval-workspace>/iteration-N/quality_gates_report.json
```

Before deploying a multi-skill bundle, verify external skill dependencies with `~/.gemini/config/plugins/eng-flow/modules/skill-engineering/scripts/check_dependencies.py` against `~/.gemini/config/plugins/eng-flow/contracts/external-dependencies.json`.

**Deterministic Hard Gate**: Release persistence is enforced fail-closed by `execution-gate` (any missing/invalid report, `status != "PASS"`, or `can_persist != true` blocks persistence with a non-zero exit). Only persist when `evaluate_quality_gates.py` returns `PASS` (`can_persist: true`).

## Bundled Resources

- `references/quality-gates.md`: Single source of truth for all release thresholds, weighted/core/critical calculations, exception policy, and status labels.
- `references/evaluation-protocol.md`: Read before Phase 5 to enforce Experiment A/B separation, fair controls, and anti-overfitting splits.
- Shared scripts live under `~/.gemini/config/plugins/eng-flow/modules/skill-engineering/scripts/` (`evaluate_quality_gates.py`, `check_dependencies.py`, `validate_skill.py`, `score_review.py`, `adapt_comparator.py`, `aggregate_benchmark.py`, `package_skill.py`).
- Shared JSON Schemas live under `~/.gemini/config/plugins/eng-flow/contracts/schemas/`.
