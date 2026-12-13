---
name: no-prose
description: "Audit repository agent-facing prose (AGENTS.md, CLAUDE.md, rules, architecture/spec docs), replace mechanically enforceable rules with executable lints, types, or tests, and prune surviving text via blinded ablation. Use when invoking /no-prose or slimming bloated repo agent instructions. Do not use for auditing or scoring Agent Skill bundles against rubrics (use skill-optimizer) or running session retrospectives (use retro)."
disable-model-invocation: true
---
# No Prose

Replace mechanically enforceable agent-facing prose in scope with executable code, types, lints, or tests, and keep only surviving prose that proves its value under blinded ablation.

Scope defaults to the repository root, or to the directories and files named by the caller.

## Core Principle

Encode every repeatable rule in structure (lint, type, typed API, runtime check, or test) and delete the replaced prose completely so no duplicate text remains. Reserve prose strictly for concise, irreducible judgment calls with concrete failure examples.

## 1. Inventory and Classify

List every unstructured agent-facing file in scope (`AGENTS.md`, `GEMINI.md`, rules, docs). Record each file's byte size and total bytes before edits. Classify each individual claim into:

- **Restates code or types**: delete.
- **Mechanically enforceable**: convert into a check, then delete.
- **Irreducible judgment call**: candidate to keep if concise.

## 2. Enforce First and Delete Dead Prose

1. Delete claims that restate code, types, package scripts, or rules an existing linter/compiler already enforces.
2. Convert remaining mechanically enforceable claims into types, typed APIs, lints whose error messages name the replacement, or tests.
3. **Verification gate**: Run each new check against a real or synthetic violation to prove it fails loud, then delete the replaced prose. Never delete an operational, runtime, or security guardrail until real enforcing code exists and passes verification.
4. Shrink always-on root files (`AGENTS.md`, `GEMINI.md`) to concise unencodable guardrails; move task-specific judgment calls to on-demand skills or path-scoped rules.

If zero substantial prose survives Step 2, skip to Step 4 (post-edit verification and report).

## 3. Blinded Ablation Eval on Surviving Prose

Whenever substantial surviving prose remains to justify, read `references/ablation-protocol.md` and execute the 3-condition blinded ablation (Conditions A/B/C, 3 isolated replicates each, transcript leak audit, and counterbalanced blinded grading) with a pre-registered prune rule.

## 4. Gate, Prune, and Post-Deletion Verification

1. **Integrity gate**: If Step 3 detected any cross-condition leak or blinding defect, **invalidate the experiment and re-run cleanly; do NOT prune or delete any file based on tainted results**.
2. Report the scorecard across Conditions A, B, and C (medians, replicate spreads, probe pass rates, byte sizes before/after) and list every unopened file.
3. Delete every doc or rule that fails the pre-registered prune rule; convert recurring replicate failure modes into tests, types, or lints.
4. **Post-deletion verification**: Scan the repo for broken links or dangling references to deleted docs, run the repository lint/typecheck/test suite to prove zero regressions, and report before/after byte totals.
