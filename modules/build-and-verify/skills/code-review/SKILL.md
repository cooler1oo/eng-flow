---
name: code-review
description: "Review code changes since a fixed point (commit, branch, tag, or merge-base) along two parallel axes: Standards (documented repo standards plus Fowler smell baseline) and Spec (requirements compliance). Use when invoking /code-review, reviewing a branch, PR, or work-in-progress diff, or asking to review changes since a baseline. Do not use for runtime blast-radius proofs (use blast-radius) or repo-wide architecture scans (use improve-codebase-architecture). （如代码评审、检查分支或 PR 改动质量与规格一致性）"
---
# Code Review

Two-axis single-pass review of the diff between `HEAD` and a fixed point:

- **Standards**: conformance to documented repo coding standards plus the Fowler smell baseline.
- **Spec**: faithful implementation of the originating issue or specification.

Run both axes in **parallel fresh-context subagents** via Antigravity native `run_workflow`:

```text
ScriptPath: ~/.gemini/config/plugins/eng-flow/workflows/entrypoints/code_review.workflow
Args: {"fixed_point": "<ref>", "spec_source": "<path-or-null>", "high_risk": false}
```

Output is validated against `~/.gemini/config/plugins/eng-flow/contracts/schemas/code-review-report.schema.json`, and the Standards axis automatically mounts `contracts/checklists/security.md`, `references/smell-baseline.md`, and the target repository's `CODING_STANDARDS.md` (if present). Override the plugin root via `ENG_FLOW_PLUGIN_ROOT` or `Args.plugin_root` when running from a custom checkout.

Use the repository's configured issue tracker if provided; otherwise fall back automatically to GitHub MCP (for GitHub repos) or local spec files under `docs/`, `specs/`, or `.scratch/`.

## Severity Classification (Blocking vs. Non-Blocking)

Tag every finding on both axes:

- **P0 / P1 (Blocking - fix in place before merge)**: objectively reproducible bug, security/authorization flaw, violation of explicit Spec/acceptance criteria, violation of a hard documented repo standard, silent error swallowing, or weakened/deleted test assertions.
- **P2 (Non-blocking - log only)**: subjective style preference, optional micro-optimization, or out-of-scope refactor. Never block merge or trigger rework on P2.

## Process

### 1. Pin the Fixed Point

Use the user-supplied ref (commit SHA, branch, tag, `HEAD~5`). If omitted, default automatically to the default branch (`main` or `master`) merge-base without pausing.

Capture `git diff <fixed-point>...HEAD` and `git log <fixed-point>..HEAD --oneline`. Confirm `git rev-parse <fixed-point>` succeeds and the diff is non-empty before spawning subagents.

### 2. Locate the Spec Source

Search in order without pausing:

1. Issue references in commit messages (`#123`, `Closes #45`, `!67`) via the tracker or GitHub MCP.
2. A path passed by the user.
3. A matching spec file under `docs/`, `specs/`, or `.scratch/`.
4. If none is found, automatically skip the Spec subagent and record `no spec available` in the final report.

### 3. Locate Standards Sources and Smell Baseline

Find all repo coding-standard files (`CODING_STANDARDS.md`, `CONTRIBUTING.md`, etc.). Pair them with the **Fowler smell baseline** in `references/smell-baseline.md` (covering Mysterious Name, Duplicated Code, Feature Envy, Data Clumps, Primitive Obsession, Repeated Switches, Shotgun Surgery, Divergent Change, Speculative Generality, Message Chains, Middle Man, and Refused Bequest). Read `references/smell-baseline.md` before spawning the Standards subagent.

Two binding rules for the baseline:

- Documented repo standards always override the smell baseline.
- Smells default to `P2` unless they cause a real defect or violate a hard documented standard; skip anything tooling already enforces.

### 4. Spawn Parallel Subagents

Dispatch both subagents together:

- **Standards subagent**: Pass the diff command, commit list, discovered repo standard files, and the full contents of `references/smell-baseline.md`. Brief: report per-file/hunk documented standard violations (citing file + rule) and baseline smells (quoting hunk), tagging each `[P0/P1]` or `[P2]`, skipping tooling-enforced checks, under 400 words.
- **Spec subagent** (if spec found): Pass the diff command, commit list, and spec contents/path. Brief: report missing/partial requirements, unrequested scope creep, and wrong implementations, quoting the spec line and tagging `[P0/P1]` or `[P2]`, under 400 words.

### 5. Aggregate

Present both reports under `## Standards` and `## Spec` without merging or reranking across axes. End with a two-line summary:

- Blocking (`P0/P1`) count and worst issue per axis.
- Non-blocking (`P2`) count per axis (logged only).
