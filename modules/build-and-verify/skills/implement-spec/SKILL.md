---
name: implement-spec
description: "Execute a multi-ticket spec across its blocking frontier using parallel implementer subagents in git worktrees, merger subagents onto an integration branch, and a final empirical verification gate. Use when invoking /implement-spec, implementing a full multi-ticket spec, or executing L-tier parallel builds. Do not use for single-ticket or single-branch work (use implement). （如按规格书多工单并行推进实现）"
---
# Implement Spec

Execute an entire multi-ticket spec on a single **integration branch**, driving the task graph frontier with parallel fresh-context subagents.

Follow the unified tracker resolution policy (`~/.gemini/config/plugins/eng-flow/modules/workflow-core/skills/eng-flow/references/TRACKER-ROUTING.md`): (1) use the repository's explicitly configured issue tracker if provided; (2) otherwise reuse the tracker where the spec and tickets already live, or a tracker explicitly specified by the user; (3) otherwise default to `local-markdown` under `.scratch/<feature-slug>/`. Do NOT auto-switch to GitHub MCP merely because the tool is available or the repo is hosted on GitHub. If the selected remote tracker is temporarily unavailable, block and report instead of silently switching backends.

Communicate with subagents via sparse **context pointers** (spec, tickets, research notes, commit SHAs) rather than duplicating large text blocks. Start every subagent with a fresh context window and run **implementer subagents** in parallel whenever the frontier allows.

## Steps

1. **Load task graph**: Read the spec and all tickets to map the dependency DAG and initial unblocked frontier.
2. **Optional exploration**: If tickets need shared codebase or API discovery, dispatch an **exploration subagent** that saves concise notes outside the repo so implementers stay focused on building.
3. **Create integration branch**: Create the integration branch from the base branch. If the tracker closes work via PRs (or the user requested one), open a draft PR after the first merge in Step 5 linking the spec and tickets.
4. **Execute frontier in parallel worktrees**: Dispatch **implementer subagents**, each in its own git worktree and branch. Each implementer must:
   - confirm its worktree is based on the latest integration branch (rebasing/resetting onto it if not);
   - call `tdd` against the locked types and seams;
   - run real verification commands and merge the integration branch tip into its branch before reporting done.
5. **Merge to integration branch**: After each implementer completes, dispatch a **merger subagent** to merge its branch into the integration branch. If a merge conflict occurs, resolve it carefully and re-run the test suite on the integration branch before advancing the frontier.
6. **Advance frontier**: Whenever a merge unblocks downstream tickets, immediately dispatch new **implementer subagents** for the newly unblocked frontier.
7. **Final empirical verification gate**: Once all tickets are merged onto the integration branch:
   - Run the full test suite, typecheck/lint gates, and end-to-end verification commands (plus `benchmark-checklist` if performance-sensitive).
   - Run `blast-radius` on the integration diff and a single-pass two-axis `code-review`. (When orchestrated inside `eng-flow`, report these outputs so the Verification session does not run them twice.)
   - Fix all P0/P1 issues in place in a single **implementer subagent**, add regression/property tests, and re-run empirical checks (trip `Attack the Premise` only if the same gate fails after 2 consecutive fix attempts). Log P2 items without blocking.
8. **Finalize PR or tickets**: Mark any draft PR ready for review, or resolve each ticket per the tracker's workflow, and report the integration branch.
9. **Safe worktree cleanup**: Verify every implementer worktree has zero unmerged commits (`git branch --merged`) before removing worktrees and temporary branches.
