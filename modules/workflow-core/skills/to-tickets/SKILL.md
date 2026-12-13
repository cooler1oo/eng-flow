---
name: to-tickets
description: "Break a plan, spec, or conversation into vertical tracer-bullet tickets with explicit blocking dependency edges and publish them to the issue tracker or local files. Use when invoking /to-tickets, decomposing a spec into ordered implementation tasks, or creating sub-issues for a feature. Do not use for writing the spec itself (use to-spec) or implementing tickets in code (use implement-spec). （如把规格书拆成可执行工单/任务列表）"
---
# To Tickets

Break a plan, spec, or conversation into **tracer-bullet tickets** (vertical slices), each declaring the tickets that **block** it.

Follow the unified tracker resolution policy (`~/.gemini/config/plugins/eng-flow/modules/workflow-core/skills/eng-flow/references/TRACKER-ROUTING.md`): (1) use the repository's explicitly configured issue tracker and triage labels if provided; (2) otherwise reuse the tracker where the parent map or spec already lives, or a tracker explicitly specified by the user; (3) otherwise default to `local-markdown` at `.scratch/<feature-slug>/issues/<NN>-<slug>.md`. Do NOT auto-switch to GitHub MCP merely because the tool is available or the repo is hosted on GitHub. If the selected remote tracker is temporarily unavailable, block and report instead of silently switching backends.

## Process

### 1. Gather Context and Explore

Work from conversation context; if given a spec path, issue number, or URL, fetch and read its full body and comments. Explore the codebase if needed, use the project's domain glossary, respect ADRs, and identify prefactoring slices ("make the change easy, then make the easy change").

### 2. Draft Vertical Slices

Slice autonomously without pausing to quiz the user (pause only if a genuine product-level ambiguity makes slicing impossible):

- Each slice cuts a narrow but COMPLETE vertical path across layers (schema, API, UI, tests), not a horizontal single-layer task.
- Each completed slice is independently verifiable with a concrete empirical check.
- Each slice fits cleanly in a single fresh context window; prefactoring tickets come first.
- Declare **blocking edges** for every ticket (tickets with no blockers form the initial frontier).

**Exception for wide refactors**: When a mechanical change (renaming a column, retyping a shared symbol) fans across the whole codebase, sequence it as **expand-contract**: (1) expand by adding the new form beside the old, (2) migrate call sites in blast-radius-sized batches blocked by expand, and (3) contract by deleting the old form once all migrate batches finish. If batches cannot stay green alone, share an integration branch gated by a final integrate-and-verify ticket.

### 3. Pre-Publish Validation Gate

Before creating any file or issue, verify:

1. **Acyclic graph (DAG)**: Confirm zero circular blocking dependencies and valid topological order (blockers numbered/published first).
2. **100% Spec coverage**: Confirm every acceptance criterion and user-facing requirement in the spec maps to at least one ticket.

### 4. Publish and Verify

Publish in dependency order (blockers first), never closing or modifying the parent issue:

- **Local files**: Write one file per ticket at `.scratch/<feature-slug>/issues/<NN>-<slug>.md` (never one combined file), including `**Status:** ready-for-agent` and numeric/title `Blocked by` references.
- **Issue tracker (GitHub, Linear, ...)**: Create one issue per ticket, link as sub-issue of the parent issue when supported, set native blocking edges (or `Blocked by` references), and apply `ready-for-agent`.

**Post-publish verification**: Confirm every ticket ID/file exists and all blocking edges point to valid created targets, then report a concise numbered summary (Title, Blocked by, What it delivers).

<ticket-template>

# <NN>: <Ticket title>

## Parent

Reference to the parent spec/issue (omit if none).

## What to build

End-to-end user-visible behavior delivered by this ticket (not a layer-by-layer checklist).

## Acceptance criteria

- [ ] Verifiable criterion 1
- [ ] Verifiable criterion 2

## Blocked by

- Blocking ticket numbers/IDs, or "None (can start immediately)" (omit on trackers using native blocking links).

</ticket-template>

Avoid specific file paths or code snippets that go stale; inline only compact decision-rich snippets (state machine, schema, type shape) produced by `architect` or `prototype`.
