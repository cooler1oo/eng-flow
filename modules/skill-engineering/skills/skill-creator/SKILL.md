---
name: skill-creator
description: "Design, author, test, and package new Agent Skills or iteratively revise existing skills based on empirical feedback. Use when creating a new skill from scratch, turning a recurring workflow, repeated format rules, or multi-step checklist into a reusable auto-triggered skill or template (如把重复粘贴的格式要求、常用流程或检查清单沉淀为可自动复用的规范或技能), establishing no-skill baselines, drafting SKILL.md with bundled scripts or references, or applying targeted fixes after a skill review or evaluation. Do not use for independent quality audits or standalone eval scoring (use skill-optimizer instead)."
---
# Skill Creator

Primary authoring and development engine for Agent Skills in this Harness, adapted from Anthropic `skill-creator` with baseline-first TDD methodology.

## Role Boundary

`skill-creator` is the **author**. Never treat self-review as final acceptance. After drafting and running development checks, hand off to `skill-optimizer` for independent Review and empirical Eval.

## When to Create a Skill (and When Not To)

Create a skill only when:

- The workflow is recurring, stable, and multi-step or domain-specific
- Baseline testing shows the agent fails or behaves inconsistently without it
- Getting the procedure wrong has real consequences

Decline creating a skill when:

- The task is one-off (handle inline in chat)
- The agent already solves the task reliably in a no-skill baseline
- The rule can be enforced mechanically by a linter or CI check instead of prose

## Workflow

### Step 1: Capture Intent and Scope

Clarify before drafting:

1. **Problem and users**: What recurring failure does this skill fix?
2. **Skill type**: Discipline-enforcing, technique/workflow, or reference?
3. **Triggers and non-triggers**: Concrete user phrases that should and should not activate it.
4. **Inputs, outputs, and tools**: Exact Harness tools or scripts required.
5. **Acceptance tasks**: 2 to 5 realistic, objectively verifiable test prompts.

If critical requirements are ambiguous, ask concise clarifying questions before writing.

### Step 2: Establish No-Skill Baseline (RED)

Read `references/tdd-baseline.md` to match the test design to the skill type.

1. Dispatch isolated baseline runs via `invoke_subagent` on the acceptance tasks WITHOUT the skill.
2. Inspect completed transcripts via `read_file` on the subagent transcript path.
3. Record exact failures, omissions, rationalizations, wall-clock duration, and tool-call counts.
4. If baseline already passes every criterion cleanly, stop and report that a skill is unnecessary.

### Step 3: Draft Skill Bundle (GREEN)

Create the skill under `skills/<kebab-case-name>/` in the sandbox workspace:

```text
skills/<kebab-case-name>/
├── SKILL.md          # Required: YAML frontmatter + concise body (<500 lines)
├── references/       # Optional: domain docs loaded on demand via `read_file`
├── scripts/          # Optional: deterministic executable scripts
└── assets/           # Optional: templates or static files
```

Authoring rules for this Harness:

- **Frontmatter**: Require `name` (lowercase `a-z`, `0-9`, hyphens, max 64 chars, matching folder name) and `description` (third-person voice, under 1024 chars, concrete actions plus explicit trigger clauses such as `Use when...` or `适用于...` and non-trigger boundaries). Include `allowed-tools` only when specific tool prefixes are required.
- **Conciseness**: Assume the agent is capable. Include only instructions that fix observed baseline failures or supply non-obvious domain knowledge.
- **Progressive disclosure**: Keep `SKILL.md` under 500 lines. Move heavy schemas, rubrics, or domain variants to `references/` and link every file with an explicit routing signal stating WHEN to read it.
- **Formatting**: Avoid em-dashes and en-dashes. Place a blank line before every Markdown list. Invoke scripts through their interpreter (`python scripts/...`, `bash scripts/...`).
- **Real tools only**: Reference only tools that actually exist in this Harness. Never reference Claude Code CLI (`claude -p`), `.claude/commands/`, or unavailable MCPs.

### Step 4: Deterministic Pre-Flight Validation

Run the bundled validator before any eval or persistence:

```bash
python ~/.gemini/config/plugins/eng-flow/modules/skill-engineering/scripts/validate_skill.py skills/<kebab-case-name> --json
```

Fix all `errors` and review all `warnings` (syntax errors, broken links, orphaned files, missing trigger clause, formatting violations).

### Step 5: Prepare the Evaluation Handoff

Save realistic test prompts and objective assertions following `references/schemas.md` in `evals/evals.json`. Preserve the no-skill baseline transcripts and metrics from Step 2, plus the exact skill version being evaluated.

Do **not** run a second author-owned paired benchmark here. `skill-optimizer` is the single owner of independent Review, Experiment A (forced-activation A/B), Experiment B (natural-trigger probes), grading, and benchmark aggregation. This avoids duplicated runs, inconsistent grading, and author/auditor role leakage.

Before handoff, check that each assertion is observable, discriminates good from bad behavior, and does not merely reward copying phrases from the skill. Bundle repeated helper code only when the baseline/eval evidence shows it is genuinely reused.

### Step 6: Handoff to Independent Review and Eval

Never self-certify a skill for release. Hand off `skills/<kebab-case-name>/`, the no-skill baseline evidence, `evals/evals.json`, and the exact version identifier to `skill-optimizer`.

`skill-optimizer` owns the complete independent acceptance pass:

- Deterministic validation and independent rubric Review
- Experiment A (paired forced-activation content eval)
- Experiment B (natural-trigger and near-miss probe)
- Four-bucket diagnosis and benchmark aggregation

When `skill-optimizer` returns findings, apply minimal targeted edits, re-run deterministic validation, and return the revised version to `skill-optimizer`. Do not silently reuse old eval results after changing the skill.

### Step 7: Release Gate, Persist, and Package

Read the shared quality-gates policy via `read_file` at `~/.gemini/config/plugins/eng-flow/modules/skill-engineering/skills/skill-engineering/references/quality-gates.md`; it is the single source of truth for thresholds and status labels. Before syncing or publishing a skill into `~/.gemini/config/plugins/eng-flow/` or `~/.gemini/config/skills/`, verify every mandatory gate and record any approved exception explicitly.

**Mandatory refusal**: If independent Review/Eval is missing, a hard gate fails, or an unresolved Bucket D regression remains, **REFUSE to persist or publish the skill** (do NOT run `scripts/install_plugin.py --install` or write into global skill directories). Return `BLOCKED` or `FAIL` with the exact failed gates and required fixes. A recommendation/exception must never be silently represented as a pass.

Only when all release gates pass (`status == "PASS"` and `can_persist == true` in `quality_gates_report.json`), sync the plugin from the repository root:

```bash
python scripts/install_plugin.py --install --verify
```

If an exportable `.skill` archive is requested, package it with:

```bash
python ~/.gemini/config/plugins/eng-flow/modules/skill-engineering/scripts/package_skill.py skills/<kebab-case-name>
```

## Bundled Resources

- `references/tdd-baseline.md`: Read in Step 2 to design RED-GREEN-REFACTOR baselines and choose pressure vs retrieval tests.
- `references/schemas.md`: Read in Step 5 for exact `evals.json`, `grading.json`, and `benchmark.json` schemas.
- Shared validator (`~/.gemini/config/plugins/eng-flow/modules/skill-engineering/scripts/validate_skill.py`): Run in Step 4 to validate YAML frontmatter, links, orphaned files, and code syntax.
- Shared packager (`~/.gemini/config/plugins/eng-flow/modules/skill-engineering/scripts/package_skill.py`): Run in Step 7 only when creating a portable `.skill` archive.

## Environment Limitations (Honest Disclosure)

- `claude -p` automated description-loop scripts (`run_eval.py`, `run_loop.py`, `improve_description.py`) are unavailable in this Harness. Use `skill-optimizer` natural-trigger subagent probes (Experiment B) instead.
- Exact per-subagent token counts are not exposed by `invoke_subagent`; record wall-clock duration, tool-call counts, and output size, and mark exact token usage as unmeasurable.
