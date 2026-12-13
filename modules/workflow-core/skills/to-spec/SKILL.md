---
name: to-spec
description: "Synthesize the current conversation and codebase context into a structured specification with user stories, implementation decisions, and empirical testing criteria, then publish it to the issue tracker without interviewing. Use when invoking /to-spec, turning a completed design discussion into a spec, or publishing a specification issue. Do not use when product requirements still need discovery (use grill-with-docs). （如编写功能规格书 Spec、沉淀设计文档）"
---
# To Spec

Synthesize the current conversation and codebase understanding into a structured specification. Do NOT interview the user.

Follow the unified tracker resolution policy (`~/.gemini/config/plugins/eng-flow/modules/workflow-core/skills/eng-flow/references/TRACKER-ROUTING.md`): (1) use the repository's explicitly configured issue tracker and triage labels if provided; (2) otherwise use a tracker explicitly specified by the user for this task (or reuse the existing tracker if continuing from a Wayfinder map); (3) otherwise default to `local-markdown` at `.scratch/<feature-slug>/spec.md`. Do NOT auto-switch to GitHub MCP merely because the tool is available or the repo is hosted on GitHub. If the selected remote tracker is temporarily unavailable, block and report instead of silently switching backends.

## Process

1. **Explore context**: Inspect the repo if not already done. Use the project's domain glossary vocabulary and respect existing ADRs in the touched area.
2. **Select test seams autonomously**: Choose optimal seams without pausing to ask the user. Prefer existing seams over new ones, pick the highest seam possible, keep the count minimal (ideally one), and lock shared cross-module types/interfaces when multiple tickets depend on them.
3. **Draft and verify before publishing**: Write the spec using the template below. Before publishing, verify that all discussed requirements, out-of-scope items, and runnable empirical verification commands are captured and no specific stale file paths are hardcoded.
4. **Publish and confirm**: Publish the spec to the tracker (or `.scratch/<feature-slug>/spec.md`), apply the `ready-for-agent` label where supported, and verify the created issue URL or file path is readable before reporting it.

<spec-template>

## Problem Statement

The problem the user is facing, from the user's perspective.

## Solution

The solution to the problem, from the user's perspective.

## User Stories

An extensive numbered list covering all user-facing aspects of the feature (essential for giving fresh handoff sessions clear project and persona context). Format each item as:

1. As an `<actor>`, I want `<feature>`, so that `<benefit>`

## Implementation Decisions

Key implementation decisions:

- Modules to build or modify
- Interfaces, API contracts, and schema changes
- Technical clarifications, architectural decisions, and key interactions

Avoid specific file paths or full code snippets that go stale quickly. Exception: if a prototype or `architect` pass produced a compact snippet that encodes a decision more precisely than prose (state machine, reducer, schema, type shape), inline only the decision-rich parts and note its origin.

## Testing Decisions

- What makes a good test (external behavior, not implementation details)
- Runnable empirical verification commands that define done
- Modules to test and prior art in the codebase

## Out of Scope

Items explicitly excluded from this spec.

## Further Notes

Additional constraints, risks, or migration notes.

</spec-template>
