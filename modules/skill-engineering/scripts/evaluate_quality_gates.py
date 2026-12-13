#!/usr/bin/env python3
"""Machine-executable Release Quality Gates evaluator (Fail-Closed).

Single policy source of truth:
  modules/skill-engineering/skills/skill-engineering/references/quality-gates.md

Evaluates:
  1. Static Review score >= 85/100 (within [0, 100]) and validator critical_errors == 0
  2. Experiment A Benchmark Integrity, Role Resolution & Repeat stability >= 3 independent paired runs
  3. Experiment A Structured Criteria + 100% measurement coverage + Positive Weighted Uplift (> 0)
  4. Experiment A Core Acceptance == 100% pass across all required candidate runs
  5. Experiment A Critical Criteria Zero Regression (with_skill >= baseline)
  6. Experiment A Zero unresolved Bucket D regressions (Fail-Closed on missing/corrupt/contradictory bucket_summary)
  7. Experiment A Resource Overhead recorded & disclosed (time_seconds, tool_calls, output_chars required; tokens may be unmeasured/null)
  8. Experiment B Natural-Trigger Recall >= 90% and Specificity >= 90% (or valid user-approved low-impact exception)

Fail-Closed invariants:
  - Missing, malformed, out-of-range, or mutually contradictory evidence NEVER defaults to PASS.
  - Cross-artifact skill_name conflicts block release.
  - Outputs status in {PASS, PARTIAL PASS, FAIL, BLOCKED} and `can_persist` boolean.
  - Exit codes: 0=PASS, 2=FAIL, 3=BLOCKED, 4=PARTIAL PASS.
"""

from __future__ import annotations

import argparse
import json
import math
import sys
from pathlib import Path
from typing import Any

POLICY_SOURCE = (
    "modules/skill-engineering/skills/skill-engineering/references/quality-gates.md"
)
REVIEW_THRESHOLD = 85.0
MIN_REPEATS = 3
TRIGGER_TARGET = 0.90
REQUIRED_RESOURCE_METRICS = ("time_seconds", "tool_calls", "output_chars")


def _read_json(path: Path | None) -> tuple[dict | None, str | None]:
    if path is None:
        return None, None
    try:
        obj = json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return None, f"File not found: {path}"
    except (OSError, json.JSONDecodeError) as exc:
        return None, f"Invalid JSON in {path}: {exc}"
    if not isinstance(obj, dict):
        return None, f"JSON root must be an object in {path}"
    return obj, None


def _as_dict(val: Any) -> dict | None:
    return val if isinstance(val, dict) else None


def _finite(val: Any) -> float | None:
    if isinstance(val, bool) or not isinstance(val, (int, float)):
        return None
    f = float(val)
    return f if math.isfinite(f) else None


def _nonneg_int(val: Any) -> int | None:
    if isinstance(val, bool) or not isinstance(val, int) or val < 0:
        return None
    return val


def _has_nonempty_duplicates(dupes: Any) -> bool:
    if isinstance(dupes, dict):
        return any(bool(v) for v in dupes.values())
    if isinstance(dupes, list):
        return len(dupes) > 0
    return dupes is not None


def _verify_runs_consistency(
    benchmark: dict,
    cand_cfg: str,
    base_cfg: str,
    declared_paired: int,
) -> str | None:
    """Verify benchmark['runs'] matches declared paired_runs without duplicates."""
    runs = benchmark.get("runs")
    if not isinstance(runs, list) or not runs:
        return (
            "Benchmark 'runs' list is missing or empty; cannot verify paired run counts"
        )

    cand_keys: list[tuple[str, int]] = []
    base_keys: list[tuple[str, int]] = []
    for idx, r in enumerate(runs):
        if not isinstance(r, dict):
            return f"Malformed run entry at runs[{idx}]"
        cfg = r.get("configuration")
        ev_id = r.get("eval_id")
        run_num = _nonneg_int(r.get("run_number"))
        if (
            not isinstance(cfg, str)
            or ev_id is None
            or isinstance(ev_id, bool)
            or run_num is None
            or run_num < 1
        ):
            return f"Malformed run metadata at runs[{idx}]"
        key = (str(ev_id), run_num)
        if cfg == cand_cfg:
            cand_keys.append(key)
        elif cfg == base_cfg:
            base_keys.append(key)

    if len(cand_keys) != len(set(cand_keys)) or len(base_keys) != len(set(base_keys)):
        return "Duplicate (eval_id, run_number) entries detected in benchmark.runs"

    actual_paired = len(set(cand_keys) & set(base_keys))
    if set(cand_keys) != set(base_keys):
        return f"Unbalanced runs between candidate ({len(cand_keys)}) and baseline ({len(base_keys)}) in benchmark.runs"
    if actual_paired != declared_paired:
        return f"Declared paired_runs ({declared_paired}) contradicts benchmark.runs actual paired count ({actual_paired})"

    # Cross-check run-level criteria_mode when summary declares STRUCTURED
    ca = _as_dict(benchmark.get("criteria_analysis"))
    if ca and ca.get("criteria_mode") == "STRUCTURED":
        for r in runs:
            if r.get("configuration") in (cand_cfg, base_cfg) and r.get(
                "criteria_mode"
            ) not in (None, "STRUCTURED"):
                return f"Contradictory criteria_mode in benchmark.runs ({r.get('criteria_mode')!r}) vs summary ('STRUCTURED')"
    return None


def _verify_weighted_runs_consistency(
    benchmark: dict,
    cand_cfg: str | None,
    base_cfg: str | None,
    declared_paired: int | None,
    ws_summary: dict,
    declared_delta: float,
) -> str | None:
    """Verify run-level weighted_score and measurement_coverage substantiate declared paired_delta (no silent skip)."""
    if not cand_cfg or not base_cfg or declared_paired is None or declared_paired <= 0:
        return "Cannot verify weighted_score paired_delta without resolved config roles and positive paired_runs"

    runs = benchmark.get("runs")
    if not isinstance(runs, list) or not runs:
        return "Benchmark 'runs' list is missing or empty; cannot verify weighted_score paired_delta"

    ws_paired = _nonneg_int(ws_summary.get("paired_runs"))
    if ws_paired is None or ws_paired != declared_paired:
        return (
            f"Contradictory weighted_score.paired_runs ({ws_summary.get('paired_runs')!r}) "
            f"vs comparison.paired_runs ({declared_paired})"
        )

    cand_ws: dict[tuple[str, int], float] = {}
    base_ws: dict[tuple[str, int], float] = {}
    for idx, r in enumerate(runs):
        if not isinstance(r, dict):
            return f"Malformed run entry at runs[{idx}]"
        cfg = r.get("configuration")
        if cfg not in (cand_cfg, base_cfg):
            continue
        ev_id = r.get("eval_id")
        run_num = _nonneg_int(r.get("run_number"))
        if ev_id is None or isinstance(ev_id, bool) or run_num is None or run_num < 1:
            return f"Malformed run metadata at runs[{idx}]"
        key = (str(ev_id), run_num)
        res_obj = _as_dict(r.get("result"))
        if res_obj is None:
            return f"Missing result object at runs[{idx}] for {cfg} {key}"
        w_val = _finite(res_obj.get("weighted_score"))
        if w_val is None or not (0.0 <= w_val <= 1.0):
            return f"Missing or out-of-range result.weighted_score ({res_obj.get('weighted_score')!r}) at runs[{idx}]"
        m_cov = _finite(res_obj.get("measurement_coverage"))
        if m_cov is None or not math.isclose(m_cov, 1.0, rel_tol=0.0, abs_tol=1e-9):
            return (
                f"Run-level measurement_coverage ({res_obj.get('measurement_coverage')!r}) at runs[{idx}] "
                f"is incomplete or contradicts 100% summary coverage"
            )
        target = cand_ws if cfg == cand_cfg else base_ws
        if key in target:
            return (
                f"Duplicate (eval_id, run_number) key {key} for {cfg} in benchmark.runs"
            )
        target[key] = w_val

    if set(cand_ws) != set(base_ws) or len(cand_ws) != declared_paired:
        return (
            f"Paired run weighted_score count mismatch: candidate={len(cand_ws)}, "
            f"baseline={len(base_ws)}, declared paired_runs={declared_paired}"
        )

    recomputed_delta = sum(cand_ws[k] - base_ws[k] for k in cand_ws) / declared_paired
    if not math.isclose(recomputed_delta, declared_delta, rel_tol=1e-4, abs_tol=1e-4):
        return (
            f"Contradictory weighted_score paired_delta: summary declares {declared_delta:.6f} "
            f"but benchmark.runs recomputes to {recomputed_delta:.6f}"
        )
    return None


def _verify_critical_regression_consistency(
    crit: dict,
    bucket_items: Any,
) -> str | None:
    """Fail-closed positive consistency check for NO_REGRESSION / NOT_APPLICABLE critical_regression."""
    crit_st = crit.get("status")
    crit_cnt = _nonneg_int(crit.get("critical_criteria_count"))
    reg_list = crit.get("regressed_criteria")
    inc_list = crit.get("incomplete_criteria")
    per_crit = crit.get("per_criterion")

    if crit_cnt is None:
        return "Missing or invalid non-negative integer critical_criteria_count"
    if not isinstance(reg_list, list) or len(reg_list) != 0:
        return (
            "regressed_criteria must be an empty list when status claims no regression"
        )
    if not isinstance(inc_list, list) or len(inc_list) != 0:
        return (
            "incomplete_criteria must be an empty list when status claims no regression"
        )
    if not isinstance(per_crit, list) or len(per_crit) != crit_cnt:
        return (
            f"per_criterion must be a list matching critical_criteria_count "
            f"(got {len(per_crit) if isinstance(per_crit, list) else type(per_crit).__name__}, expected {crit_cnt})"
        )
    if crit_st == "NOT_APPLICABLE" and crit_cnt != 0:
        return f"Status NOT_APPLICABLE contradicts critical_criteria_count={crit_cnt}"
    if crit_st == "NO_REGRESSION" and crit_cnt == 0:
        return "Status NO_REGRESSION requires critical_criteria_count > 0 (use NOT_APPLICABLE when 0)"

    per_crit_keys: set[tuple[str, str]] = set()
    for idx, entry in enumerate(per_crit):
        if not isinstance(entry, dict):
            return f"Malformed per_criterion[{idx}] entry"
        ev_id = entry.get("eval_id")
        cid = entry.get("criterion_id")
        if (
            ev_id is None
            or isinstance(ev_id, bool)
            or not isinstance(cid, str)
            or not cid.strip()
        ):
            return f"Missing eval_id or criterion_id in per_criterion[{idx}]"
        key = (str(ev_id), cid.strip())
        if key in per_crit_keys:
            return f"Duplicate critical criterion entry {key} in per_criterion"
        per_crit_keys.add(key)

        if entry.get("status") != "NO_REGRESSION":
            return f"Contradictory per_criterion[{idx}] status={entry.get('status')!r} under top-level {crit_st}"
        miss = _nonneg_int(entry.get("missing_pairs"))
        paired = _nonneg_int(entry.get("paired_count"))
        base_r = _finite(entry.get("baseline_pass_rate"))
        cand_r = _finite(entry.get("candidate_pass_rate"))
        if miss != 0 or paired is None or paired < 1:
            return f"Incomplete pairing in per_criterion[{idx}] (paired_count={paired}, missing_pairs={miss})"
        if (
            base_r is None
            or cand_r is None
            or not (0.0 <= base_r <= 1.0)
            or not (0.0 <= cand_r <= 1.0)
        ):
            return f"Missing or out-of-range pass rates in per_criterion[{idx}]"
        if cand_r < base_r:
            return f"Regression detected in per_criterion[{idx}] ({cand_r} < {base_r}) contradicting {crit_st}"

    # Cross-check against bucket_summary.items when available
    if isinstance(bucket_items, list):
        bucket_crit_keys: set[tuple[str, str]] = set()
        for idx, it in enumerate(bucket_items):
            if not isinstance(it, dict):
                return f"Malformed bucket_summary.items[{idx}]"
            crit_flag = it.get("critical")
            if "critical" in it and not isinstance(crit_flag, bool):
                return f"Malformed non-boolean 'critical' flag in bucket_summary.items[{idx}]"
            if crit_flag is True:
                ev_id = it.get("eval_id")
                cid = it.get("criterion_id")
                if (
                    ev_id is None
                    or isinstance(ev_id, bool)
                    or not isinstance(cid, str)
                    or not cid.strip()
                ):
                    return f"Missing eval_id or criterion_id for critical item at bucket_summary.items[{idx}]"
                bucket_crit_keys.add((str(ev_id), cid.strip()))
                if it.get("bucket") in ("D", "INSUFFICIENT_DATA", "UNCLASSIFIED"):
                    return f"Critical item {ev_id}:{cid} has bucket={it.get('bucket')!r} contradicting {crit_st}"
                b_miss = _nonneg_int(it.get("missing_pairs"))
                b_base = _finite(it.get("baseline_rate"))
                b_cand = _finite(it.get("candidate_rate"))
                if b_miss != 0 or b_base is None or b_cand is None or b_cand < b_base:
                    return f"Critical item {ev_id}:{cid} in bucket_summary contradicts {crit_st}"
        if bucket_crit_keys != per_crit_keys:
            return (
                f"Critical criteria mismatch between critical_regression.per_criterion ({len(per_crit_keys)}) "
                f"and bucket_summary.items ({len(bucket_crit_keys)})"
            )
    return None


def evaluate_gates(
    review: dict | None,
    benchmark: dict | None,
    trigger_eval: dict | None,
    *,
    input_errors: dict[str, str] | None = None,
) -> dict:
    gates: dict[str, dict] = {}
    failed_gates: list[str] = []
    blocked_reasons: list[str] = []
    natural_trigger_exception: dict | None = None
    in_errs = input_errors or {}

    review_dict = _as_dict(review)
    bench_dict = _as_dict(benchmark)
    trigger_dict = _as_dict(trigger_eval)

    review_skill = (
        review_dict.get("skill_name")
        if review_dict and isinstance(review_dict.get("skill_name"), str)
        else None
    )
    bench_meta = _as_dict(bench_dict.get("metadata")) if bench_dict else None
    bench_skill = (
        bench_meta.get("skill_name")
        if bench_meta and isinstance(bench_meta.get("skill_name"), str)
        else None
    )
    skill_name = review_skill or bench_skill

    # Cross-artifact skill_name consistency check
    if review_skill and bench_skill and review_skill.strip() != bench_skill.strip():
        blocked_reasons.append(
            f"cross_artifact: review skill_name ({review_skill!r}) != benchmark skill_name ({bench_skill!r})"
        )

    # 1. Static Review Gate
    if review_dict is None:
        reason = (
            in_errs.get("review")
            or "Missing independent Review JSON (score_review.py output)"
        )
        gates["review"] = {"status": "BLOCKED", "reason": reason}
        blocked_reasons.append(f"review: {reason}")
    else:
        overall = _finite(review_dict.get("overall_score"))
        crit_errs = _nonneg_int(review_dict.get("critical_errors"))
        gate_pass_flag = review_dict.get("gate_pass")
        if overall is None or not (0.0 <= overall <= 100.0) or crit_errs is None:
            gates["review"] = {
                "status": "BLOCKED",
                "reason": "Malformed Review JSON (overall_score must be in [0, 100] and critical_errors must be a non-negative integer)",
            }
            blocked_reasons.append("review: malformed Review JSON")
        elif gate_pass_flag is False and crit_errs == 0 and overall >= REVIEW_THRESHOLD:
            gates["review"] = {
                "status": "BLOCKED",
                "overall_score": overall,
                "critical_errors": crit_errs,
                "reason": "Contradictory Review JSON: gate_pass=false despite overall_score >= threshold and 0 critical errors",
            }
            blocked_reasons.append("review: contradictory gate_pass flag")
        elif crit_errs > 0 or overall < REVIEW_THRESHOLD:
            reason = f"Review score {overall}/100 (threshold >= {REVIEW_THRESHOLD}) with {crit_errs} critical error(s)"
            gates["review"] = {
                "status": "FAIL",
                "overall_score": overall,
                "critical_errors": crit_errs,
                "reason": reason,
            }
            failed_gates.append("review")
        else:
            gates["review"] = {
                "status": "PASS",
                "overall_score": overall,
                "critical_errors": crit_errs,
            }

    # 2-7. Experiment A Benchmark Gates
    resource_overhead: dict[str, Any] = {
        "recorded": False,
        "missing_required_metrics": list(REQUIRED_RESOURCE_METRICS),
        "time_seconds_mean": None,
        "tool_calls_mean": None,
        "output_chars_mean": None,
        "tokens_mean": None,
        "tokens_unmeasured": True,
    }
    if bench_dict is None:
        reason = in_errs.get("benchmark") or "Missing Experiment A benchmark.json"
        for g in (
            "repeat_stability",
            "weighted_uplift",
            "core_acceptance",
            "critical_regression",
            "bucket_d",
            "resource_overhead",
        ):
            gates[g] = {"status": "BLOCKED", "reason": reason}
        blocked_reasons.append(f"experiment_a: {reason}")
    else:
        comp = _as_dict(bench_dict.get("comparison"))
        ev_sum = _as_dict(bench_dict.get("evidence_summary"))
        ca = _as_dict(bench_dict.get("criteria_analysis"))
        bs = _as_dict(bench_dict.get("bucket_summary"))
        run_sum = _as_dict(bench_dict.get("run_summary"))

        b_status = bench_dict.get("status")
        comp_status = comp.get("status") if comp else None
        notes = bench_dict.get("notes")
        ca_val_errs = ca.get("validation_errors") if ca else None
        dupes = comp.get("duplicate_run_keys") if comp else None

        # Role resolution & cross-section consistency
        comp_cand = (
            comp.get("candidate_config")
            if comp and isinstance(comp.get("candidate_config"), str)
            else None
        )
        comp_base = (
            comp.get("baseline_config")
            if comp and isinstance(comp.get("baseline_config"), str)
            else None
        )
        ca_cand = (
            ca.get("candidate_config")
            if ca and isinstance(ca.get("candidate_config"), str)
            else None
        )
        ca_base = (
            ca.get("baseline_config")
            if ca and isinstance(ca.get("baseline_config"), str)
            else None
        )
        role_res = _as_dict(comp.get("role_resolution")) if comp else None

        integrity_issues: list[str] = []
        if comp is None or ev_sum is None or ca is None or run_sum is None:
            integrity_issues.append(
                "Benchmark missing required top-level object(s): comparison, evidence_summary, criteria_analysis, or run_summary"
            )
        if isinstance(notes, list) and notes:
            integrity_issues.append(
                f"Benchmark has {len(notes)} unresolved validation note(s): {notes[0]}"
            )
        elif notes is not None and not isinstance(notes, list):
            integrity_issues.append(
                "Benchmark 'notes' field is malformed (expected list)"
            )
        if isinstance(ca_val_errs, list) and ca_val_errs:
            integrity_issues.append(
                f"criteria_analysis has {len(ca_val_errs)} validation error(s): {ca_val_errs[0]}"
            )
        if _has_nonempty_duplicates(dupes):
            integrity_issues.append(
                f"Duplicate run keys present in comparison: {dupes}"
            )
        if role_res is not None and role_res.get("status") != "RESOLVED":
            integrity_issues.append(
                f"Configuration roles unresolved (status={role_res.get('status')}): {role_res.get('reason')}"
            )
        if not comp_cand or not comp_base or comp_cand == comp_base:
            integrity_issues.append(
                "Candidate and baseline configurations are missing or identical in comparison"
            )
        elif (ca_cand and ca_cand != comp_cand) or (ca_base and ca_base != comp_base):
            integrity_issues.append(
                f"Contradictory config roles between comparison ({comp_cand}, {comp_base}) and criteria_analysis ({ca_cand}, {ca_base})"
            )

        cand_cfg = comp_cand or ca_cand
        base_cfg = comp_base or ca_base
        paired_runs = _nonneg_int(comp.get("paired_runs")) if comp else None

        if not integrity_issues and cand_cfg and base_cfg and paired_runs is not None:
            runs_err = _verify_runs_consistency(
                bench_dict, cand_cfg, base_cfg, paired_runs
            )
            if runs_err:
                integrity_issues.append(runs_err)

        # 2. Repeat stability & Benchmark integrity
        if integrity_issues:
            reason = "; ".join(integrity_issues)
            gates["repeat_stability"] = {
                "status": "BLOCKED",
                "paired_runs": paired_runs,
                "reason": reason,
            }
            blocked_reasons.append(f"repeat_stability: {reason}")
        elif b_status != "COMPARABLE" or comp_status != "COMPARABLE":
            reason = (
                comp.get("reason") if comp else None
            ) or f"Benchmark status={b_status}, comparison.status={comp_status}"
            gates["repeat_stability"] = {
                "status": "BLOCKED",
                "paired_runs": paired_runs,
                "reason": reason,
            }
            blocked_reasons.append(
                f"repeat_stability: benchmark INCONCLUSIVE ({reason})"
            )
        elif paired_runs is None or paired_runs < MIN_REPEATS:
            gates["repeat_stability"] = {
                "status": "BLOCKED",
                "paired_runs": paired_runs,
                "minimum_required": MIN_REPEATS,
                "reason": f"Only {paired_runs} paired run(s); release requires >= {MIN_REPEATS} independent repeats",
            }
            blocked_reasons.append(
                f"repeat_stability: {paired_runs} < {MIN_REPEATS} required repeats"
            )
        else:
            gates["repeat_stability"] = {
                "status": "PASS",
                "paired_runs": paired_runs,
                "minimum_required": MIN_REPEATS,
            }

        # 3-5. Structured criteria prerequisite for weighted uplift, core, critical
        ca_mode = ca.get("criteria_mode") if ca else None
        ev_mode = ev_sum.get("criteria_mode") if ev_sum else None
        if ca_mode and ev_mode and ca_mode != ev_mode:
            criteria_mode = "CONTRADICTORY"
        else:
            criteria_mode = ca_mode or ev_mode or "NONE"

        if criteria_mode != "STRUCTURED":
            reason = f"Criteria mode is '{criteria_mode}'; structured weighted/core/critical criteria are required for release gating"
            for g in ("weighted_uplift", "core_acceptance", "critical_regression"):
                gates[g] = {
                    "status": "BLOCKED",
                    "criteria_mode": criteria_mode,
                    "reason": reason,
                }
            blocked_reasons.append(f"criteria_contract: {reason}")
        else:
            # 3. Weighted Uplift (verified end-to-end against run-level weighted_score & coverage)
            ws = _as_dict(ca.get("weighted_score")) if ca else None
            w_delta = _finite(ws.get("paired_delta")) if ws else None
            cov_map = (
                _as_dict(ws.get("measurement_coverage_by_configuration"))
                if ws
                else None
            )
            cov_valid = False
            if (
                cov_map
                and cand_cfg
                and base_cfg
                and cand_cfg in cov_map
                and base_cfg in cov_map
            ):
                cov_vals = [_finite(v) for v in cov_map.values()]
                cov_valid = all(
                    v is not None and math.isclose(v, 1.0, rel_tol=0.0, abs_tol=1e-9)
                    for v in cov_vals
                )
            if ws is None or w_delta is None or not cov_valid:
                gates["weighted_uplift"] = {
                    "status": "BLOCKED",
                    "paired_delta": w_delta,
                    "coverage": cov_map,
                    "reason": "Weighted score delta missing or measurement coverage != 100% / malformed",
                }
                blocked_reasons.append(
                    "weighted_uplift: incomplete measurement coverage or missing delta"
                )
            else:
                ws_run_err = _verify_weighted_runs_consistency(
                    bench_dict, cand_cfg, base_cfg, paired_runs, ws, w_delta
                )
                if ws_run_err:
                    gates["weighted_uplift"] = {
                        "status": "BLOCKED",
                        "paired_delta": w_delta,
                        "coverage": cov_map,
                        "reason": ws_run_err,
                    }
                    blocked_reasons.append(f"weighted_uplift: {ws_run_err}")
                elif w_delta <= 0.0:
                    gates["weighted_uplift"] = {
                        "status": "FAIL",
                        "paired_delta": w_delta,
                        "coverage": cov_map,
                        "reason": f"Non-positive weighted empirical uplift ({w_delta:+.4f} <= 0)",
                    }
                    failed_gates.append("weighted_uplift")
                else:
                    gates["weighted_uplift"] = {
                        "status": "PASS",
                        "paired_delta": w_delta,
                        "coverage": cov_map,
                    }

            # 4. Core Acceptance (100% pass, verified for internal consistency)
            core = _as_dict(ca.get("core_acceptance")) if ca else None
            core_st = core.get("status") if core else None
            if core is None:
                gates["core_acceptance"] = {
                    "status": "BLOCKED",
                    "reason": "Missing core_acceptance object",
                }
                blocked_reasons.append("core_acceptance: missing core_acceptance")
            elif core_st == "PASS" and core.get("all_passed") is True:
                p_chk = _nonneg_int(core.get("passed_checks"))
                m_chk = _nonneg_int(core.get("measured_checks"))
                t_chk = _nonneg_int(core.get("total_checks"))
                f_list = core.get("failed_or_missing")
                consistent = (
                    t_chk is not None
                    and t_chk > 0
                    and p_chk == t_chk
                    and (m_chk is None or m_chk == t_chk)
                    and (
                        f_list is None
                        or (isinstance(f_list, list) and len(f_list) == 0)
                    )
                )
                if consistent:
                    gates["core_acceptance"] = {
                        "status": "PASS",
                        "passed_checks": p_chk,
                        "total_checks": t_chk,
                        "rate": core.get("rate"),
                    }
                else:
                    gates["core_acceptance"] = {
                        "status": "BLOCKED",
                        "passed_checks": p_chk,
                        "total_checks": t_chk,
                        "reason": "Contradictory core_acceptance: status=PASS does not match check counts or failed_or_missing",
                    }
                    blocked_reasons.append("core_acceptance: contradictory PASS counts")
            elif core_st == "FAIL":
                gates["core_acceptance"] = {
                    "status": "FAIL",
                    "passed_checks": core.get("passed_checks"),
                    "total_checks": core.get("total_checks"),
                    "rate": core.get("rate"),
                    "failed_or_missing": core.get("failed_or_missing", []),
                    "reason": "Core acceptance < 100%",
                }
                failed_gates.append("core_acceptance")
            else:
                gates["core_acceptance"] = {
                    "status": "BLOCKED",
                    "core_status": core_st,
                    "reason": f"Core acceptance cannot be certified (status={core_st})",
                }
                blocked_reasons.append(f"core_acceptance: status={core_st}")

            # 5. Critical Regression (0 allowed, verified for full internal & bucket_summary consistency)
            crit = _as_dict(ca.get("critical_regression")) if ca else None
            crit_st = crit.get("status") if crit else None
            if crit is None:
                gates["critical_regression"] = {
                    "status": "BLOCKED",
                    "reason": "Missing critical_regression object",
                }
                blocked_reasons.append(
                    "critical_regression: missing critical_regression"
                )
            elif crit_st in ("NO_REGRESSION", "NOT_APPLICABLE"):
                crit_err = _verify_critical_regression_consistency(
                    crit, bs.get("items") if bs else None
                )
                if crit_err:
                    gates["critical_regression"] = {
                        "status": "BLOCKED",
                        "critical_status": crit_st,
                        "reason": f"Contradictory or incomplete critical_regression: {crit_err}",
                    }
                    blocked_reasons.append(f"critical_regression: {crit_err}")
                else:
                    gates["critical_regression"] = {
                        "status": "PASS",
                        "critical_status": crit_st,
                        "critical_criteria_count": int(crit["critical_criteria_count"]),
                    }
            elif crit_st == "REGRESSION":
                gates["critical_regression"] = {
                    "status": "FAIL",
                    "regressed_criteria": crit.get("regressed_criteria", []),
                    "reason": f"Critical criteria regressed: {crit.get('regressed_criteria', [])}",
                }
                failed_gates.append("critical_regression")
            else:
                gates["critical_regression"] = {
                    "status": "BLOCKED",
                    "incomplete_criteria": crit.get("incomplete_criteria", []),
                    "reason": f"Critical regression check incomplete (status={crit_st})",
                }
                blocked_reasons.append(f"critical_regression: status={crit_st}")

        # 6. Bucket D check (STRICT FAIL-CLOSED: never default missing D to 0)
        b_counts = _as_dict(bs.get("counts")) if bs else None
        b_items = bs.get("items") if bs else None
        if bs is None or b_counts is None:
            gates["bucket_d"] = {
                "status": "BLOCKED",
                "bucket_d_count": None,
                "reason": "Missing or malformed bucket_summary / bucket_summary.counts; cannot certify 0 Bucket D regressions",
            }
            blocked_reasons.append("bucket_d: missing bucket_summary")
        elif "D" not in b_counts or _nonneg_int(b_counts.get("D")) is None:
            gates["bucket_d"] = {
                "status": "BLOCKED",
                "bucket_d_count": None,
                "reason": "Missing or invalid non-negative integer bucket_summary.counts.D",
            }
            blocked_reasons.append("bucket_d: missing or invalid counts.D")
        elif criteria_mode == "STRUCTURED" and (
            not isinstance(b_items, list) or len(b_items) == 0
        ):
            gates["bucket_d"] = {
                "status": "BLOCKED",
                "bucket_d_count": b_counts.get("D"),
                "reason": "bucket_summary.items is missing or empty under STRUCTURED criteria mode",
            }
            blocked_reasons.append("bucket_d: empty or missing bucket_summary.items")
        else:
            d_count = int(b_counts["D"])
            insuff_count = _nonneg_int(b_counts.get("INSUFFICIENT_DATA", 0))
            unclass_count = _nonneg_int(b_counts.get("UNCLASSIFIED", 0))
            item_d = None
            item_insuff = 0
            item_unclass = 0
            items_malformed = False
            if isinstance(b_items, list):
                item_d = 0
                for it in b_items:
                    if not isinstance(it, dict) or not isinstance(
                        it.get("bucket"), str
                    ):
                        items_malformed = True
                        break
                    bk = it["bucket"]
                    if bk == "D":
                        item_d += 1
                    elif bk == "INSUFFICIENT_DATA":
                        item_insuff += 1
                    elif bk == "UNCLASSIFIED":
                        item_unclass += 1

            if items_malformed or insuff_count is None or unclass_count is None:
                gates["bucket_d"] = {
                    "status": "BLOCKED",
                    "bucket_d_count": d_count,
                    "reason": "Malformed bucket_summary.items or bucket count fields",
                }
                blocked_reasons.append("bucket_d: malformed bucket_summary entries")
            elif item_d is not None and item_d != d_count:
                gates["bucket_d"] = {
                    "status": "BLOCKED",
                    "bucket_d_count": d_count,
                    "items_bucket_d_count": item_d,
                    "reason": f"Contradictory bucket_summary: counts.D={d_count} != actual D items ({item_d})",
                }
                blocked_reasons.append(
                    "bucket_d: counts.D contradicts bucket_summary.items"
                )
            elif d_count > 0:
                gates["bucket_d"] = {
                    "status": "FAIL",
                    "bucket_d_count": d_count,
                    "reason": f"{d_count} unresolved Bucket D regression(s)",
                }
                failed_gates.append("bucket_d")
            elif (
                insuff_count > 0
                or unclass_count > 0
                or item_insuff > 0
                or item_unclass > 0
            ):
                gates["bucket_d"] = {
                    "status": "BLOCKED",
                    "bucket_d_count": 0,
                    "insufficient_data_count": max(insuff_count, item_insuff),
                    "unclassified_count": max(unclass_count, item_unclass),
                    "reason": "Unclassified or insufficient-data criteria present in bucket_summary; cannot certify 0 regressions",
                }
                blocked_reasons.append(
                    "bucket_d: INSUFFICIENT_DATA or UNCLASSIFIED criteria present"
                )
            else:
                gates["bucket_d"] = {"status": "PASS", "bucket_d_count": 0}

        # 7. Resource Overhead Gate (time_seconds, tool_calls, output_chars required; tokens may be null/unmeasured)
        c_sum = _as_dict(run_sum.get(cand_cfg)) if (run_sum and cand_cfg) else None
        if c_sum is None:
            gates["resource_overhead"] = {
                "status": "BLOCKED",
                "recorded": False,
                "missing_required_metrics": list(REQUIRED_RESOURCE_METRICS),
                "reason": "Missing candidate run_summary for resource overhead assessment",
            }
            blocked_reasons.append("resource_overhead: missing candidate run_summary")
        else:
            missing_metrics: list[str] = []
            extracted_means: dict[str, float | None] = {}
            min_n = paired_runs if (paired_runs is not None and paired_runs > 0) else 1
            for m_key in REQUIRED_RESOURCE_METRICS:
                m_obj = _as_dict(c_sum.get(m_key))
                m_mean = _finite(m_obj.get("mean")) if m_obj else None
                m_n = _nonneg_int(m_obj.get("n")) if m_obj else None
                extracted_means[m_key] = m_mean
                if m_mean is None or m_mean < 0 or m_n is None or m_n < min_n:
                    missing_metrics.append(m_key)

            tok_obj = _as_dict(c_sum.get("tokens"))
            tok_mean = _finite(tok_obj.get("mean")) if tok_obj else None
            tok_n = _nonneg_int(tok_obj.get("n")) if tok_obj else 0
            tokens_unmeasured = (tok_mean is None) or (tok_n == 0)

            all_required_recorded = len(missing_metrics) == 0
            resource_overhead = {
                "recorded": all_required_recorded,
                "missing_required_metrics": missing_metrics,
                "time_seconds_mean": extracted_means["time_seconds"],
                "tool_calls_mean": extracted_means["tool_calls"],
                "output_chars_mean": extracted_means["output_chars"],
                "tokens_mean": tok_mean,
                "tokens_unmeasured": tokens_unmeasured,
            }
            if all_required_recorded:
                gates["resource_overhead"] = {
                    "status": "PASS",
                    "recorded": True,
                    "time_seconds_mean": extracted_means["time_seconds"],
                    "tool_calls_mean": extracted_means["tool_calls"],
                    "output_chars_mean": extracted_means["output_chars"],
                    "tokens_mean": tok_mean,
                    "tokens_unmeasured": tokens_unmeasured,
                }
            else:
                reason = f"Required resource overhead metric(s) unmeasured or incomplete: {missing_metrics}"
                gates["resource_overhead"] = {
                    "status": "BLOCKED",
                    "recorded": False,
                    "missing_required_metrics": missing_metrics,
                    "reason": reason,
                }
                blocked_reasons.append(f"resource_overhead: {reason}")

    # 8. Experiment B Natural Trigger Gate (with user-approved low-impact exception support)
    if trigger_dict is None:
        reason = (
            in_errs.get("trigger_eval")
            or "Missing Experiment B natural-trigger evaluation JSON"
        )
        gates["natural_trigger"] = {"status": "BLOCKED", "reason": reason}
        blocked_reasons.append(f"natural_trigger: {reason}")
    else:
        tp = _nonneg_int(trigger_dict.get("tp"))
        fn = _nonneg_int(trigger_dict.get("fn"))
        tn = _nonneg_int(trigger_dict.get("tn"))
        fp = _nonneg_int(trigger_dict.get("fp"))
        if (
            tp is None
            or fn is None
            or tn is None
            or fp is None
            or (tp + fn) == 0
            or (tn + fp) == 0
        ):
            gates["natural_trigger"] = {
                "status": "BLOCKED",
                "reason": "Invalid or zero-sample natural-trigger counts (require integer tp, fn, tn, fp with tp+fn>0 and tn+fp>0)",
            }
            blocked_reasons.append("natural_trigger: invalid or empty sample counts")
        else:
            raw_recall = tp / (tp + fn)
            raw_specificity = tn / (tn + fp)
            recall = round(raw_recall, 4)
            specificity = round(raw_specificity, 4)
            precision = round(tp / (tp + fp), 4) if (tp + fp) > 0 else None
            # Exact integer threshold comparison (>= 90%) to prevent rounding bypasses like 0.89999 -> 0.9000
            targets_met = (tp * 10 >= 9 * (tp + fn)) and (tn * 10 >= 9 * (tn + fp))
            if targets_met:
                gates["natural_trigger"] = {
                    "status": "PASS",
                    "recall": recall,
                    "specificity": specificity,
                    "precision": precision,
                    "sample_size": {"positive": tp + fn, "negative": tn + fp},
                }
            else:
                exc = _as_dict(trigger_dict.get("exception"))
                if exc is not None:
                    has_impact = isinstance(exc.get("impact_assessment"), str) and bool(
                        exc["impact_assessment"].strip()
                    )
                    approved = exc.get("user_approved") is True
                    # Fail-closed: MUST explicitly be boolean False to allow release exception
                    high_impact_explicitly_false = (
                        exc.get("high_impact_unresolved") is False
                    )
                    if approved and has_impact and high_impact_explicitly_false:
                        natural_trigger_exception = {
                            "approved": True,
                            "user_approved": True,
                            "impact_assessment": exc["impact_assessment"].strip(),
                            "targeted_fix_applied": exc.get("targeted_fix_applied")
                            is True,
                            "counts": {"tp": tp, "fn": fn, "tn": tn, "fp": fp},
                            "recall": recall,
                            "specificity": specificity,
                        }
                        gates["natural_trigger"] = {
                            "status": "PASS_WITH_APPROVED_EXCEPTION",
                            "recall": recall,
                            "specificity": specificity,
                            "precision": precision,
                            "sample_size": {"positive": tp + fn, "negative": tn + fp},
                            "exception": natural_trigger_exception,
                        }
                    else:
                        reason = (
                            "Unresolved or unconfirmed high-impact trigger failure cannot be released even with exception"
                            if not high_impact_explicitly_false
                            else "Natural-trigger target missed (< 90%) without valid user-approved exception and impact assessment"
                        )
                        gates["natural_trigger"] = {
                            "status": "FAIL",
                            "recall": recall,
                            "specificity": specificity,
                            "precision": precision,
                            "sample_size": {"positive": tp + fn, "negative": tn + fp},
                            "reason": reason,
                        }
                        failed_gates.append("natural_trigger")
                else:
                    gates["natural_trigger"] = {
                        "status": "FAIL",
                        "recall": recall,
                        "specificity": specificity,
                        "precision": precision,
                        "sample_size": {"positive": tp + fn, "negative": tn + fp},
                        "reason": f"Natural-trigger target missed (recall={recall}, specificity={specificity}, target >= {TRIGGER_TARGET}) without user-approved exception",
                    }
                    failed_gates.append("natural_trigger")

    # Overall status determination (never higher than weakest required gate)
    if failed_gates:
        status = "FAIL"
        can_persist = False
    elif blocked_reasons:
        status = "BLOCKED"
        can_persist = False
    else:
        status = "PASS"
        can_persist = True

    return {
        "policy_source": POLICY_SOURCE,
        "skill_name": skill_name,
        "status": status,
        "can_persist": can_persist,
        "gates": gates,
        "failed_gates": failed_gates,
        "blocked_reasons": blocked_reasons,
        "natural_trigger_exception": natural_trigger_exception,
        "resource_overhead": resource_overhead,
    }


def _configure_stdio() -> None:
    for stream in (sys.stdout, sys.stderr):
        reconfigure = getattr(stream, "reconfigure", None)
        if callable(reconfigure):
            reconfigure(encoding="utf-8", errors="replace")


def main() -> int:
    _configure_stdio()
    parser = argparse.ArgumentParser(
        description="Evaluate Release Quality Gates from Review, Benchmark, and Natural-Trigger JSON artifacts."
    )
    parser.add_argument(
        "--review", type=Path, default=None, help="Path to score_review.py JSON output"
    )
    parser.add_argument(
        "--benchmark",
        type=Path,
        default=None,
        help="Path to aggregate_benchmark.py benchmark.json",
    )
    parser.add_argument(
        "--trigger-eval",
        type=Path,
        default=None,
        help="Path to Experiment B natural-trigger JSON",
    )
    parser.add_argument(
        "--output",
        "-o",
        type=Path,
        default=None,
        help="Optional path to write gate report JSON",
    )
    args = parser.parse_args()

    review, r_err = _read_json(args.review)
    benchmark, b_err = _read_json(args.benchmark)
    trigger_eval, t_err = _read_json(args.trigger_eval)

    input_errors: dict[str, str] = {}
    for key, err in (("review", r_err), ("benchmark", b_err), ("trigger_eval", t_err)):
        if err:
            input_errors[key] = err
            print(f"Warning: {err}", file=sys.stderr)

    report = evaluate_gates(review, benchmark, trigger_eval, input_errors=input_errors)
    payload = json.dumps(report, indent=2, ensure_ascii=False) + "\n"
    if args.output:
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(payload, encoding="utf-8")
    print(payload, end="")

    if report["status"] == "PASS":
        return 0
    if report["status"] == "FAIL":
        return 2
    if report["status"] == "BLOCKED":
        return 3
    return 4


if __name__ == "__main__":
    raise SystemExit(main())
