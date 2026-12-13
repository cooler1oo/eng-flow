# Evaluation Protocol

## Separation of Concerns

1. **Review != Eval**: Review checks static quality of the skill bundle. Eval tests real agent behavior on tasks.
2. **Author != Auditor**: `skill-creator` drafts and edits; `skill-optimizer` reviews, runs evals, and diagnoses gaps.
3. **Experiment A != Experiment B**:
   - **Experiment A (Forced Activation)**: Explicitly loads the skill and compares baseline vs with-skill task performance.
   - **Experiment B (Natural Triggering)**: Gives fresh subagents raw user prompts without naming the skill and inspects their transcripts via `read_file` to verify whether the target skill was loaded appropriately.

## Fair Comparison Controls

Keep constant across baseline and with-skill runs:

- Identical task prompt and input fixtures
- Identical model and Harness environment
- Identical tool permissions
- Identical grading rubric evaluated by an independent Grader subagent

## Preventing Overfitting

- When scenario count permits (>= 6 tasks), split into **Dev** (for drafting/fixes), **Validation** (for iteration checks), and **Held-out Test** (touched only at final release gate).
- When evaluating small sample sets, explicitly document limited statistical power rather than claiming broad generalization.
- Run at least 3 independent repeats on key tasks before release to measure variance.
