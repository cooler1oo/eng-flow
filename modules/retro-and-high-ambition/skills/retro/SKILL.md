---
name: retro
description: "Analyze a completed coding session and repository guardrails to propose prioritized environment improvements, encoding recurring failures into lints, types, CI checks, or property tests before editing prose. Use when invoking /retro, running post-PR reviews, or conducting session post-mortems. Do not use for standalone repo-wide doc ablation audits (use no-prose) or auditing Agent Skill bundles (use skill-optimizer). （如会话复盘、沉淀经验为自动化检查）"
---
# Retro

Run a coding-session retrospective to improve the repository's **engineering environment** for future runs.

## Core Rule: Structure Over Prose

Apply the `no-prose` principle to every lesson: encode mechanically enforceable failures into lints, types, CI gates, or property tests (`harden-tests`) rather than appending prose to `AGENTS.md` or rules. Whenever a structural check replaces an existing prose rule, delete the prose.

## Steps

1. **Read primary sources**: Inspect the session logs, commits, or PR history specified by the user (defaulting to the current session if unspecified) and check the repo's existing check commands (`package.json`, CI workflows, test configs) first so unwired existing checks are caught instead of reinvented.
2. **Identify improvement candidates across 6 categories**:
   - **Automated checks (highest priority)**: missing or unwired lints, type checks, property tests (`harden-tests`), or filesystem checks that would have caught observed errors.
   - **Coding standards**: convert mechanical violations (syntax patterns, banned APIs, import shapes, file locations) into deterministic checks; reserve `CODING_STANDARDS.md` strictly for irreducible judgment calls.
   - **Prose bloat & no-ops (`no-prose`)**: flag stale, duplicated, or no-op rules in `AGENTS.md`, `GEMINI.md`, or docs and recommend `/no-prose` to prune them.
   - **Reusable multi-step workflows**: route genuinely recurring multi-step agent procedures to `skill-engineering` instead of bloating root docs.
   - **Navigation & architecture seams**: add concise navigation pointers if search turns were wasted; queue `improve-codebase-architecture` for the next milestone if shallow modules caused recurring bugs.
   - **Tool economy & observability**: eliminate redundant tool calls or add missing read-only status/log commands.
3. **Present prioritized proposals**: Order findings by severity and leverage (structural/automated fixes first, prose changes last) and wait for user approval before modifying repo guardrails.
4. **Conditional prose edit**: Only if the user approves editing surviving prose (`AGENTS.md`, `GEMINI.md`, `CODING_STANDARDS.md`), load `writing-for-agents` before making the edit.

## Reference

- `AGENTS.md` (or existing `AGENTS.md`) / `AGENTS.md`: always loaded; keep ultra-lean (navigation pointers and unencodable operational guardrails only).
- `CODING_STANDARDS.md`: consulted during review, not implementation.
- Skills: use for on-demand procedures rather than always-on root files.
