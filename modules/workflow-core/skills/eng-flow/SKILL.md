---
name: eng-flow
description: "Route software engineering work across S, M, and L tiers with empirical verification, User-Advocate subagents, phase-boundary handoffs, and standalone high-ambition or Skill Engineering tracks. Use when starting a multi-step engineering task, feature build, refactor, multi-session project, or Agent Skill lifecycle workflow. Do not use for non-engineering chat, pure Q&A, or isolated single-skill tasks (such as diagnosing-bugs, blast-radius, or skill-optimizer alone). （如启动多步开发、新功能落地、重构或技能工程全流程）"
---
# Eng Flow

Unified software engineering workflow router replacing fixed-ceremony waterfalls with tiered routing, empirical verification, and explicit human-in-the-loop boundaries.

See `references/GLOSSARY-AND-ADRS.md` for canonical terms and architectural decision records, and `references/TRACKER-ROUTING.md` for the single-source issue tracker routing policy shared across `wayfinder`, `to-spec`, `to-tickets`, and `implement-spec`.

## Core Operating Rules

0. **Invocation must match the route**: Every skill that `eng-flow` is required to invoke autonomously must be model-invoked (omit `disable-model-invocation: true`) and have a model-facing trigger description. A user-invoked skill may be recommended to the human but must never be listed as an automatic pipeline dependency. In this Harness, `disable-model-invocation: true` is a policy marker rather than a platform hard block, so enforce it by discipline and keep this invariant covered by validation.

1. **Auto-tier and proceed**: Follow any user-specified tier (`S`, `M`, `L`) or standalone track (`perf-100x`, `cut-half`, `prove-invariants`, `harden-tests`, `skill-engineering`). Otherwise, select the route below, state the choice and reason in one opening sentence, and start immediately. Pause to confirm route only on an ambiguous high-cost boundary (such as S-tier quick fix vs. L-tier rewrite).
2. **Zero-pause engineering mechanics**: Decide `to-spec` seams, `to-tickets` granularity, and routine step transitions autonomously without quizzing the user. Pause only at the explicit gates listed in **Human-in-the-Loop Boundaries**.
3. **Be empirical**: Back every claim ("fixed", "faster", "safe", "better skill") with real executed commands, tests, `blast-radius` proofs, `benchmark-checklist` runs, or `skill-optimizer` evals. Never ship on prose confidence.

## Tier Selection and Pipelines

### S-Tier (Fast Single-Session Loop)

**When**: Single module, <= 3 files, no public interface change, clear scope, no architectural ambiguity.

**Mid-flight escalation**: If execution crosses 3 files, modifies a public interface, or reveals architectural ambiguity, stop and escalate to **M-Tier**.

1. `in-your-own-words`: 1-sentence goal and problem restatement (skip pause if scope is unambiguous and user already approved execution).
2. `diagnosing-bugs` (bugs) or `tdd` (small behavior changes): red-to-green with a tight feedback loop.
3. Empirical gate: run real verification commands plus `blast-radius` on the diff.
4. Commit or `pr`.

### M-Tier (Standard 1-2 Session Loop)

**When**: Multi-file change within one repo, new interface or behavior change, deliverable in one coherent plan without multi-ticket parallel orchestration.

1. **Clarify & align**:
   - Fuzzy vocabulary or shallow prompt: `reframe` and/or `sharpen`.
   - New feature or product intent: full `grill-with-docs` (see **Human-in-the-Loop Boundaries**).
   - Crossing module boundaries: `architect` to lock data shapes, types, and signatures; settle empirical technical forks with `prototype`.
   - Spawn a fresh **User-Advocate subagent** before locking the plan.
2. **Build**: `implement` (driving `tdd`, clean `handoff` to a fresh session after heavy design).
3. **Verify & ship**:
   - Real verification commands plus `blast-radius` (and `benchmark-checklist` for perf changes); do not re-run checks already completed in `implement`.
   - Single-pass two-axis `code-review` (Standards + Spec, P0/P1 blocking only).
   - Fresh **User-Advocate subagent** acceptance pass (plus full Windows real-machine verification if UI/OS-dependent).
   - In-place fix for P0/P1 findings, then `pr`.

### L-Tier (Multi-Session Engineering Loop)

**When**: Cross-module work, multi-ticket parallel execution, large/foggy scope, or multi-session / cloud-plus-Windows collaboration.

1. **Design session**:
   - Fuzzy vocabulary or scope: `reframe` / `sharpen`.
   - Huge or foggy scope: `wayfinder` first; otherwise full `grill-with-docs`.
   - Lock shared cross-ticket interfaces with `architect`; settle empirical technical forks with `prototype`.
   - Run a fresh **User-Advocate subagent** before locking the spec.
   - `to-spec` (keep full User Stories for fresh-session context) -> `to-tickets` (auto-slice and publish).
2. **Build session(s)** (clean `handoff` to fresh session; split into batches only when true scope exceeds one clean session):
   - `implement-spec` (parallel frontier implementers driving `tdd`).
3. **Verification session** (clean `handoff` when appropriate):
   - Real verification commands plus `blast-radius` (+ `benchmark-checklist` if perf) and single-pass two-axis `code-review` (P0/P1 blocking only), avoiding duplicate runs already completed in `implement-spec`.
   - **Conditional 1-round adversarial review**: trigger ONLY on high-risk L-tier changes (security/auth, atomic updater/installers, data migrations, pre-release major merges) or explicit user request. Every challenge must cite a reproducible counterexample or explicit Spec/standard clause; zero nitpick rounds.
   - Fresh **User-Advocate subagent** acceptance pass plus full Windows real-machine verification where applicable.
   - In-place fix for P0/P1 findings.
4. **Ship & evolve**:
   - `pr` -> `retro` (apply `no-prose` to encode recurring lessons into lints, types, or tests; route recurring multi-step workflows to `skill-engineering`).

## User-Advocate Subagent Charter

Spawn with a fresh context window at design freeze and pre-delivery acceptance in M/L tiers.

- **Minimal input contract**: Pass only (a) the user-facing goal and constraints, (b) the current plan/spec or diff summary + user-visible outputs, and (c) known open UX/fallback trade-offs.
- **Perspective**: Non-technical end user who cares solely about clarity, reliability, ergonomics, and avoiding traps.
- **Autonomous authority**: Decide defaults, error-message clarity, fallback ergonomics, foolproofing, and gray-area UX trade-offs without interrupting the user; push back on engineer-centric complexity.
- **Hard red line (must escalate to user)**: Changing core product positioning, dropping user-requested features, introducing breaking changes, or adding external cost/risky dependencies.

## Pluggable Collaboration Strategy & Mounted Expert Checklists

- **Collaboration Strategy (decoupled from skills & hard gates)**:
  - `direct` (S-tier default): single agent executes end-to-end.
  - `coordinator` (M/L-tier default): PM Coordinator delegates implementation/verification to fresh-context specialist workers (`invoke_subagent`) while pausing for the user only at explicit HITL boundaries.
  - `swarm` (explicit `/swarm` only): multi-agent board coordination.
- **Mounted Expert Checklists (`~/.gemini/config/plugins/eng-flow/contracts/checklists/`, overridable via `$ENG_FLOW_PLUGIN_ROOT`)**:
  - Design / Architecture: read `~/.gemini/config/plugins/eng-flow/contracts/checklists/documentation.md` and `~/.gemini/config/plugins/eng-flow/contracts/checklists/performance.md` when touching public APIs or latency-sensitive paths.
  - Review / Security: `~/.gemini/config/plugins/eng-flow/workflows/entrypoints/code_review.workflow` mounts `contracts/checklists/security.md` and `smell-baseline.md` on the Standards axis.
  - Delivery / CI: read `~/.gemini/config/plugins/eng-flow/contracts/checklists/ci-cd.md` when modifying pipelines or release gates.
- **Native Orchestrators (`~/.gemini/config/plugins/eng-flow/workflows/entrypoints/`)**:
  - Two-axis code review -> `run_workflow(ScriptPath="~/.gemini/config/plugins/eng-flow/workflows/entrypoints/code_review.workflow", Args={"fixed_point": "<ref>", "spec_source": null, "high_risk": false})` (schema: `contracts/schemas/code-review-report.schema.json`).
  - Skill Engineering P4-P7 eval & release gate -> `run_workflow(ScriptPath="~/.gemini/config/plugins/eng-flow/workflows/entrypoints/skill_eval.workflow", Args={"skill_name": "...", "skill_dir": "...", "eval_workspace": "..."})` (schema: `contracts/schemas/skill-eval-pipeline.schema.json`).

## In-Place Fix and Circuit Breaker (`Attack the Premise`)

- **Default**: Fix P0/P1 verification or `code-review` findings in place on the current branch, add a regression or property test, and re-run empirical checks. Never restart `grill-with-docs` -> `to-spec` -> `to-tickets` for normal defects.
- **Deterministic Circuit Breaker**: Enforced by `modules/execution-gate/` (after 2 consecutive failures on the same verification fingerprint, code edits are blocked until the underlying premise is tested empirically or reset).

## Human-in-the-Loop Boundaries

Preserve full depth and pause for human input ONLY on:

1. **Product intent and new features**: Never compress or skip `grill-with-docs`; run the full interview to lock down real user value and domain clarity.
2. **Phase-boundary handoffs and real-machine verification**: Never suppress clean `handoff` between major phases. Never abbreviate required Windows real-machine testing or UI acceptance; package scriptable checks as copy-ready prompts for the local Windows agent and preserve full hands-on UI verification.
3. **Irreversible operations or tripped circuit breaker**: Merging to `main`, tagging releases, deleting data, force-push, modifying secrets/permissions, or 2 consecutive failures on the same gate.

## On-Demand Specialized Workflows (Outside S/M/L Loop)

- **4 High-Ambition Standalone Skills**: `perf-100x`, `cut-half`, `prove-invariants`, `harden-tests`. Each runs its own empirical loop; escalate to L-tier only if exploration grows into a multi-session cross-module rewrite.
- **Skill Engineering Track**: Parallel workflow for Agent Skills (never force into S/M/L code-repo tiers):
  - Full lifecycle (create, audit, benchmark, release): route to `skill-engineering`.
  - Authoring or targeted fixes only: route to `skill-creator`.
  - Independent rubric audit, trigger probing, or A/B eval: route to `skill-optimizer`.
  - Enforce `Author != Auditor`, `Review != Eval`, and the blocking release gates defined in `skill-engineering` / `skill-optimizer`.
- **`improve-codebase-architecture`**: Optional user-invoked milestone debt-paydown / pre-L-tier exploration on messy repos; because it is intentionally user-invoked, recommend it when relevant but do not attempt to fire it autonomously. Never run it as a routine PR tax.
- **`no-prose`**: Periodic or `retro` audit converting bloated agent docs into executable lints, types, and tests; pair with `skill-optimizer` when auditing skills.
