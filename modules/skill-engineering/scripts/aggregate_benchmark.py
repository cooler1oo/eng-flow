#!/usr/bin/env python3
"""Aggregate Skill Benchmark runs across Grader and Blind Comparator evidence.

Design guarantees:
- Never invents missing telemetry or fake metadata placeholders (<model-name>, etc.).
- Never guesses Candidate / Baseline roles from alphabetical ordering or partial matches.
- Resolves roles strictly via: (1) explicit CLI args, (2) run_metadata.json, or
  (3) exact unambiguous standard pair (one candidate alias + one baseline alias).
- Re-verifies every pre-generated Canonical Record against raw comparison.json and
  blind_mapping.json SHA-256 digests and blind-integrity rules (zero blind trust).
- Separates Objective Grader evidence from Blind Comparator subjective evidence.
- Supports structured Criteria (id, weight > 0, core, critical) with legacy compatibility.
- Never coerces NOT_MEASURED into 0 or 1.
- Applies mutually exclusive, exhaustive 4-bucket classification (D > C > A > B).
"""

from __future__ import annotations

import argparse
import json
import math
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

# Allow importing sibling adapt_comparator.py regardless of CWD
_SCRIPT_DIR = Path(__file__).resolve().parent
if str(_SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(_SCRIPT_DIR))

from adapt_comparator import adapt_comparator_pair, verify_canonical_record  # noqa: E402

SCHEMA_VERSION = "2.1.0"
PLACEHOLDER_STRINGS = {
    "<model-name>",
    "<skill-name>",
    "<path/to/skill>",
    "TBD",
    "[TBD]",
}

CANDIDATE_ALIASES = frozenset({"with_skill", "new_skill", "candidate"})
BASELINE_ALIASES = frozenset({"without_skill", "old_skill", "baseline"})


def numeric(value: Any) -> float | None:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    f = float(value)
    return f if math.isfinite(f) else None


def clean_meta(value: Any) -> str | None:
    if not isinstance(value, str):
        return None
    s = value.strip()
    if not s or s in PLACEHOLDER_STRINGS:
        return None
    return s


def calculate_stats(values: list[float | None]) -> dict:
    observed = [v for v in values if v is not None]
    if not observed:
        return {"mean": None, "stddev": None, "min": None, "max": None, "n": 0}
    n = len(observed)
    mean = sum(observed) / n
    variance = sum((x - mean) ** 2 for x in observed) / (n - 1) if n > 1 else None
    return {
        "mean": round(mean, 4),
        "stddev": round(math.sqrt(variance), 4) if variance is not None else None,
        "min": round(min(observed), 4),
        "max": round(max(observed), 4),
        "n": n,
    }


def classify_bucket(
    baseline: float | None,
    with_skill: float | None,
    threshold: float = 0.80,
) -> str:
    """Mutually exclusive, exhaustive 4-bucket classifier on [0.0, 1.0].

    Priority order:
      1. Missing data -> INSUFFICIENT_DATA
      2. Invalid/out-of-range -> UNCLASSIFIED
      3. with_skill < baseline -> D (Regression)
      4. baseline >= threshold -> C (Redundant)
      5. with_skill >= threshold and with_skill > baseline -> A (Working well)
      6. Otherwise -> B (Skill gap)
    """
    if baseline is None or with_skill is None:
        return "INSUFFICIENT_DATA"
    b = numeric(baseline)
    w = numeric(with_skill)
    if b is None or w is None or not (0.0 <= b <= 1.0) or not (0.0 <= w <= 1.0):
        return "UNCLASSIFIED"
    if w < b:
        return "D"
    if b >= threshold:
        return "C"
    if w >= threshold and w > b:
        return "A"
    return "B"


def _read_json(path: Path) -> dict | None:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else None
    except (OSError, json.JSONDecodeError):
        return None


def validate_criteria_definitions(
    criteria_list: Any, context: str = ""
) -> tuple[dict[str, dict], list[str]]:
    """Validate structured criteria definitions. Returns (by_id, errors)."""
    errors: list[str] = []
    by_id: dict[str, dict] = {}
    if not isinstance(criteria_list, list) or not criteria_list:
        return {}, [f"{context}: criteria must be a non-empty list"]
    for idx, item in enumerate(criteria_list):
        prefix = f"{context}[{idx}]"
        if not isinstance(item, dict):
            errors.append(f"{prefix}: criterion must be an object")
            continue
        cid = item.get("id")
        if not isinstance(cid, str) or not cid.strip():
            errors.append(f"{prefix}: missing or invalid string 'id'")
            continue
        cid = cid.strip()
        if cid in by_id:
            errors.append(f"{prefix}: duplicate criterion id '{cid}'")
            continue
        desc = item.get("description")
        if not isinstance(desc, str) or not desc.strip():
            errors.append(f"{prefix} ({cid}): missing or empty 'description'")
        weight = numeric(item.get("weight"))
        if weight is None or weight <= 0.0:
            errors.append(
                f"{prefix} ({cid}): weight must be a finite number > 0 (got {item.get('weight')!r})"
            )
        core = item.get("core")
        if not isinstance(core, bool):
            errors.append(f"{prefix} ({cid}): 'core' must be a boolean")
        critical = item.get("critical")
        if not isinstance(critical, bool):
            errors.append(f"{prefix} ({cid}): 'critical' must be a boolean")
        if not errors or cid not in by_id:
            by_id[cid] = {
                "id": cid,
                "description": desc.strip() if isinstance(desc, str) else "",
                "weight": weight,
                "core": core,
                "critical": critical,
                "verification_method": item.get(
                    "verification_method", "objective_assertion"
                ),
            }
    return by_id, errors


def compute_run_weighted_score(
    criteria_defs: dict[str, dict],
    criterion_results: list[dict],
    context: str = "",
) -> dict:
    """Compute weighted score and coverage for a single run without coercing NOT_MEASURED."""
    errors: list[str] = []
    seen_ids: set[str] = set()
    by_id: dict[str, dict] = {}

    for idx, entry in enumerate(criterion_results):
        if not isinstance(entry, dict):
            errors.append(f"{context}: criterion_results[{idx}] must be an object")
            continue
        cid = entry.get("criterion_id")
        if not isinstance(cid, str) or not cid.strip():
            errors.append(f"{context}: criterion_results[{idx}] missing 'criterion_id'")
            continue
        cid = cid.strip()
        if cid in seen_ids:
            errors.append(
                f"{context}: duplicate criterion_id '{cid}' in criterion_results"
            )
            continue
        seen_ids.add(cid)
        status = entry.get("status")
        if status not in ("PASS", "FAIL", "NOT_MEASURED"):
            errors.append(f"{context}: invalid status {status!r} for '{cid}'")
            continue
        if cid not in criteria_defs:
            errors.append(
                f"{context}: unknown criterion_id '{cid}' not in eval criteria definitions"
            )
            continue
        by_id[cid] = {
            "criterion_id": cid,
            "status": status,
            "evidence": entry.get("evidence", ""),
            "reason": entry.get("reason", ""),
        }

    missing_ids = sorted(set(criteria_defs) - set(by_id))
    total_criteria = len(criteria_defs)
    measured = 0
    passed = 0
    failed = 0
    not_measured = 0
    total_weight = 0.0
    passed_weight = 0.0

    for cid, cdef in criteria_defs.items():
        w = cdef["weight"]
        if w is None or w <= 0:
            errors.append(f"{context}: invalid weight for criterion '{cid}'")
            continue
        total_weight += w
        res = by_id.get(cid)
        if res is None or res["status"] == "NOT_MEASURED":
            not_measured += 1
        elif res["status"] == "PASS":
            measured += 1
            passed += 1
            passed_weight += w
        elif res["status"] == "FAIL":
            measured += 1
            failed += 1

    coverage = round(measured / total_criteria, 4) if total_criteria > 0 else 0.0
    complete = (
        (not errors) and (not missing_ids) and (not_measured == 0) and total_weight > 0
    )
    weighted_score = round(passed_weight / total_weight, 6) if complete else None
    unweighted_pass_rate = (
        round(passed / total_criteria, 6) if complete and total_criteria > 0 else None
    )

    return {
        "weighted_score": weighted_score,
        "pass_rate": unweighted_pass_rate,
        "passed": passed if complete else None,
        "failed": failed if complete else None,
        "not_measured": not_measured,
        "total": total_criteria,
        "measured_criteria": measured,
        "measurement_coverage": coverage,
        "complete": complete,
        "missing_criterion_ids": missing_ids,
        "errors": errors,
        "results_by_id": by_id,
    }


def _load_evals_criteria(
    benchmark_dir: Path, evals_file: Path | None
) -> tuple[dict[str, dict[str, dict]], list[str]]:
    """Load structured criteria keyed by str(eval_id) from evals.json and eval_metadata.json."""
    criteria_by_eval: dict[str, dict[str, dict]] = {}
    errors: list[str] = []

    candidates = []
    if evals_file:
        candidates.append(evals_file)
    elif (benchmark_dir / "evals.json").is_file():
        candidates.append(benchmark_dir / "evals.json")

    for path in candidates:
        doc = _read_json(path)
        if doc is None:
            errors.append(f"Invalid or unreadable evals file: {path}")
            continue
        evals = doc.get("evals")
        if isinstance(evals, list):
            for ev in evals:
                if isinstance(ev, dict) and "id" in ev and "criteria" in ev:
                    cdefs, cerrs = validate_criteria_definitions(
                        ev["criteria"], f"{path.name}:eval-{ev['id']}"
                    )
                    errors.extend(cerrs)
                    if cdefs:
                        criteria_by_eval[str(ev["id"])] = cdefs

    search_dir = (
        benchmark_dir / "runs" if (benchmark_dir / "runs").is_dir() else benchmark_dir
    )
    for eval_dir in sorted(p for p in search_dir.glob("eval-*") if p.is_dir()):
        meta = _read_json(eval_dir / "eval_metadata.json")
        if not meta or "criteria" not in meta:
            continue
        ev_id = meta.get("eval_id")
        if ev_id is None:
            try:
                ev_id = int(eval_dir.name.split("-", 1)[1])
            except (IndexError, ValueError):
                ev_id = eval_dir.name
        cdefs, cerrs = validate_criteria_definitions(
            meta["criteria"], f"{eval_dir.name}/eval_metadata.json"
        )
        errors.extend(cerrs)
        if cdefs:
            criteria_by_eval[str(ev_id)] = cdefs

    return criteria_by_eval, errors


def _extract_grader_run(
    eval_id: Any,
    run_number: int,
    run_dir: Path,
    config_name: str,
    criteria_defs: dict[str, dict] | None,
) -> tuple[dict | None, list[str]]:
    grading_file = run_dir / "grading.json"
    if not grading_file.exists():
        return None, []
    grading = _read_json(grading_file)
    if grading is None:
        return None, [f"Invalid JSON in grading file: {grading_file}"]

    errors: list[str] = []

    # Verify internal configuration identity if declared inside grading.json
    declared_cfg = grading.get("configuration")
    if declared_cfg is not None:
        if not isinstance(declared_cfg, str) or declared_cfg.strip() != config_name:
            errors.append(
                f"CONFIG_IDENTITY_MISMATCH: {grading_file} declares configuration={declared_cfg!r} "
                f"but directory is '{config_name}'"
            )

    summary = grading.get("summary") if isinstance(grading.get("summary"), dict) else {}
    timing = grading.get("timing") if isinstance(grading.get("timing"), dict) else {}
    metrics = (
        grading.get("execution_metrics")
        if isinstance(grading.get("execution_metrics"), dict)
        else {}
    )
    timing_data = _read_json(run_dir / "timing.json") or {}

    criterion_results = grading.get("criterion_results")
    weighted_info: dict | None = None
    criteria_mode = "LEGACY_UNWEIGHTED"

    # Support inline criterion definitions if eval-level definitions were not supplied
    effective_defs = criteria_defs
    if isinstance(criterion_results, list) and criterion_results:
        if effective_defs is None:
            inline_defs = []
            for item in criterion_results:
                if isinstance(item, dict) and all(
                    k in item for k in ("criterion_id", "weight", "core", "critical")
                ):
                    inline_defs.append(
                        {
                            "id": item["criterion_id"],
                            "description": item.get(
                                "description", item["criterion_id"]
                            ),
                            "weight": item["weight"],
                            "core": item["core"],
                            "critical": item["critical"],
                        }
                    )
            if len(inline_defs) == len(criterion_results):
                effective_defs, inline_errs = validate_criteria_definitions(
                    inline_defs, str(grading_file)
                )
                errors.extend(inline_errs)

        if effective_defs:
            criteria_mode = "STRUCTURED"
            weighted_info = compute_run_weighted_score(
                effective_defs, criterion_results, str(grading_file)
            )
            errors.extend(weighted_info["errors"])
        else:
            errors.append(
                f"{grading_file}: criterion_results present but structured criteria definitions are missing"
            )
            criteria_mode = "INVALID"

    summary_dict: dict[str, Any] = summary if isinstance(summary, dict) else {}
    timing_dict: dict[str, Any] = timing if isinstance(timing, dict) else {}
    metrics_dict: dict[str, Any] = metrics if isinstance(metrics, dict) else {}

    if weighted_info is not None:
        passed = weighted_info["passed"]
        failed = weighted_info["failed"]
        total = weighted_info["total"]
        pass_rate = weighted_info["pass_rate"]
        weighted_score = weighted_info["weighted_score"]
        measurement_coverage = weighted_info["measurement_coverage"]
        not_measured = weighted_info["not_measured"]
    else:
        passed = numeric(summary_dict.get("passed"))
        failed = numeric(summary_dict.get("failed"))
        total = numeric(summary_dict.get("total"))
        pass_rate = numeric(summary_dict.get("pass_rate"))
        weighted_score = None
        measurement_coverage = None
        not_measured = 0

        counts_present = passed is not None or failed is not None or total is not None
        counts_valid = (
            passed is not None
            and failed is not None
            and total is not None
            and passed >= 0
            and failed >= 0
            and total > 0
            and passed + failed == total
        )
        if counts_present and not counts_valid:
            errors.append(
                f"Inconsistent grading counts in {grading_file}; pass_rate omitted"
            )
            pass_rate = None
        elif counts_valid and passed is not None and total is not None:
            pass_rate = passed / total
        elif pass_rate is not None and not 0 <= pass_rate <= 1:
            errors.append(f"pass_rate outside [0, 1] in {grading_file}; omitted")
            pass_rate = None

    duration = numeric(timing_dict.get("total_duration_seconds"))
    if duration is None:
        duration = numeric(timing_data.get("total_duration_seconds"))
    tokens = numeric(timing_data.get("total_tokens"))
    if tokens is None:
        tokens = numeric(metrics_dict.get("total_tokens"))
    output_chars = numeric(metrics_dict.get("output_chars"))
    tool_calls = numeric(metrics_dict.get("total_tool_calls"))
    err_count = numeric(metrics_dict.get("errors_encountered"))
    duration, tokens, output_chars, tool_calls, err_count = (
        v if v is None or v >= 0 else None
        for v in (duration, tokens, output_chars, tool_calls, err_count)
    )

    expectations = grading.get("expectations", [])
    if not isinstance(expectations, list):
        expectations = []
    notes_summary = grading.get("user_notes_summary", {})
    if not isinstance(notes_summary, dict):
        notes_summary = {}
    notes = []
    for key in ("uncertainties", "needs_review", "workarounds"):
        val = notes_summary.get(key, [])
        if isinstance(val, list):
            notes.extend(val)

    return {
        "eval_id": eval_id,
        "run_number": run_number,
        "evidence_source": "objective_grader",
        "source_file": str(grading_file),
        "criteria_mode": criteria_mode,
        "pass_rate": pass_rate,
        "weighted_score": weighted_score,
        "measurement_coverage": measurement_coverage,
        "passed": passed,
        "failed": failed,
        "not_measured": not_measured,
        "total": total,
        "time_seconds": duration,
        "tokens": tokens,
        "output_chars": output_chars,
        "tool_calls": tool_calls,
        "errors": err_count,
        "expectations": expectations,
        "criterion_results": weighted_info["results_by_id"] if weighted_info else {},
        "notes": notes,
    }, errors


def _discover_comparator_records(benchmark_dir: Path) -> tuple[list[dict], list[str]]:
    """Load and independently re-verify pre-adapted canonical records and raw comparison + blind_mapping pairs."""
    records: list[dict] = []
    errors: list[str] = []
    seen_sources: set[Path] = set()

    # 1. Pre-adapted canonical records: NEVER trust blind_integrity_valid: true alone
    for rec_path in sorted(benchmark_dir.rglob("canonical_records/*.json")):
        doc = _read_json(rec_path)
        if doc is None:
            errors.append(f"Invalid canonical record JSON: {rec_path}")
            continue
        if doc.get("record_type") == "comparator_pair":
            verified_rec, ver_errs = verify_canonical_record(
                doc, record_path=rec_path, base_dir=benchmark_dir
            )
            if ver_errs or verified_rec is None:
                errors.extend(ver_errs)
                continue
            records.append(verified_rec)
            seen_sources.add(Path(verified_rec["source_file"]).resolve())

    # 2. Raw blind_mapping*.json files
    mapped_comparisons: set[Path] = set(seen_sources)
    mapping_files = sorted(
        set(benchmark_dir.rglob("blind_mapping*.json"))
        | set(benchmark_dir.rglob("blind_mappings/*.json"))
    )
    for mp in mapping_files:
        mp_doc = _read_json(mp)
        if mp_doc is None:
            errors.append(f"MISSING_OR_INVALID_MAPPING: invalid JSON in {mp}")
            continue
        comp_rel = mp_doc.get("comparator_file")
        if not isinstance(comp_rel, str) or not comp_rel.strip():
            errors.append(
                f"MISSING_OR_INVALID_MAPPING: missing comparator_file in {mp}"
            )
            continue
        comp_path = Path(comp_rel)
        if not comp_path.is_absolute():
            candidates = [
                mp.parent / comp_rel,
                mp.parent.parent / comp_rel,
                benchmark_dir / comp_rel,
            ]
            comp_path = next((c for c in candidates if c.exists()), candidates[0])
        mapped_comparisons.add(comp_path.resolve())
        if comp_path.resolve() in seen_sources:
            continue
        rec, errs = adapt_comparator_pair(comp_path, mp)
        if errs:
            errors.extend(errs)
        elif rec is not None:
            records.append(rec)
            seen_sources.add(comp_path.resolve())

    # 3. Detect orphan comparison*.json files without any blind_mapping
    for comp_path in sorted(benchmark_dir.rglob("comparison*.json")):
        if comp_path.resolve() not in mapped_comparisons:
            errors.append(
                f"MISSING_BLIND_MAPPING: found raw comparator file without blind_mapping.json: {comp_path}"
            )

    return records, errors


def _extract_metadata_roles(
    run_meta: dict,
) -> tuple[str | None, str | None, str | None]:
    """Extract candidate/baseline roles from run_metadata.json and validate internal consistency."""
    meta_cand = clean_meta(run_meta.get("candidate_config"))
    meta_base = clean_meta(run_meta.get("baseline_config"))
    has_direct = ("candidate_config" in run_meta) or ("baseline_config" in run_meta)
    if has_direct and not (meta_cand and meta_base):
        return (
            None,
            None,
            "ROLE_CONFLICT: run_metadata.json must specify both non-empty candidate_config and baseline_config.",
        )
    if meta_cand and meta_base and meta_cand == meta_base:
        return (
            None,
            None,
            "ROLE_CONFLICT: run_metadata.json candidate_config and baseline_config must be distinct.",
        )

    roles_map = run_meta.get("configuration_roles")
    map_cand: str | None = None
    map_base: str | None = None
    if roles_map is not None:
        if not isinstance(roles_map, dict) or not roles_map:
            return (
                None,
                None,
                "ROLE_CONFLICT: run_metadata.json configuration_roles must be a non-empty object.",
            )
        cands: list[str] = []
        bases: list[str] = []
        for cfg_name, role in roles_map.items():
            if not isinstance(cfg_name, str) or not cfg_name.strip():
                return (
                    None,
                    None,
                    "ROLE_CONFLICT: empty configuration name in configuration_roles.",
                )
            if not isinstance(role, str) or role.strip().lower() not in (
                "candidate",
                "baseline",
            ):
                return (
                    None,
                    None,
                    f"ROLE_CONFLICT: invalid role {role!r} for '{cfg_name}' in configuration_roles (expected 'candidate' or 'baseline').",
                )
            norm_role = role.strip().lower()
            if norm_role == "candidate":
                cands.append(cfg_name.strip())
            else:
                bases.append(cfg_name.strip())
        if len(cands) != 1 or len(bases) != 1:
            return (
                None,
                None,
                (
                    f"ROLE_CONFLICT: configuration_roles must assign exactly 1 candidate and 1 baseline "
                    f"(found candidates={cands}, baselines={bases})."
                ),
            )
        map_cand, map_base = cands[0], bases[0]

    if meta_cand and map_cand:
        if meta_cand != map_cand or meta_base != map_base:
            return (
                None,
                None,
                (
                    f"ROLE_CONFLICT: run_metadata.json candidate_config/baseline_config ({meta_cand}, {meta_base}) "
                    f"conflicts with configuration_roles ({map_cand}, {map_base})."
                ),
            )
        return meta_cand, meta_base, None
    if meta_cand:
        return meta_cand, meta_base, None
    if map_cand:
        return map_cand, map_base, None
    return None, None, None


def _resolve_config_roles(
    configs: list[str],
    candidate_config: str | None,
    baseline_config: str | None,
    run_meta: dict | None = None,
) -> tuple[str | None, str | None, dict[str, Any], str | None]:
    """Resolve Candidate and Baseline configurations strictly without alphabetical guessing.

    Precedence:
      1. Explicit CLI arguments (--candidate-config & --baseline-config)
      2. run_metadata.json (candidate_config/baseline_config or configuration_roles)
      3. Strict standard pair auto-detection: ONLY when len(configs) == 2 AND exactly
         one config matches CANDIDATE_ALIASES and the other matches BASELINE_ALIASES
         (case-insensitive).

    Returns (candidate, baseline, role_resolution_dict, error_message).
    """
    detected = sorted(configs)
    base_res: dict[str, Any] = {
        "status": "MISSING",
        "source": "unresolved",
        "candidate_config": None,
        "baseline_config": None,
        "detected_configurations": detected,
        "reason": None,
    }

    # Parse metadata roles first to detect conflicts even when CLI args are also supplied
    meta_cand, meta_base, meta_err = _extract_metadata_roles(run_meta or {})
    if meta_err:
        base_res.update({"status": "CONFLICT", "reason": meta_err})
        return None, None, base_res, meta_err

    # Check for case-colliding directory/config names (e.g. 'With_Skill' and 'with_skill')
    lower_seen: dict[str, str] = {}
    for c in detected:
        lc = c.lower()
        if lc in lower_seen:
            err = f"ROLE_CONFLICT: case-colliding configuration names detected ('{lower_seen[lc]}' vs '{c}')."
            base_res.update({"status": "CONFLICT", "reason": err})
            return None, None, base_res, err
        lower_seen[lc] = c

    # 1. Explicit CLI arguments
    if candidate_config is not None or baseline_config is not None:
        cand = candidate_config.strip() if isinstance(candidate_config, str) else ""
        base = baseline_config.strip() if isinstance(baseline_config, str) else ""
        if not (cand and base):
            err = "ROLE_CONFLICT: Specify both --candidate-config and --baseline-config together."
            base_res.update({"status": "CONFLICT", "reason": err})
            return None, None, base_res, err
        if cand == base:
            err = (
                "ROLE_CONFLICT: Candidate and baseline configurations must be distinct."
            )
            base_res.update({"status": "CONFLICT", "reason": err})
            return None, None, base_res, err
        if meta_cand and (cand != meta_cand or base != meta_base):
            err = (
                f"ROLE_CONFLICT: CLI roles ({cand}, {base}) conflict with "
                f"run_metadata.json roles ({meta_cand}, {meta_base})."
            )
            base_res.update({"status": "CONFLICT", "reason": err})
            return None, None, base_res, err
        if cand not in configs or base not in configs:
            err = f"CONFIG_IDENTITY_MISMATCH: Requested configurations ({cand}, {base}) not found in detected {detected}."
            base_res.update({"status": "CONFLICT", "reason": err})
            return None, None, base_res, err
        base_res.update(
            {
                "status": "RESOLVED",
                "source": "cli_explicit",
                "candidate_config": cand,
                "baseline_config": base,
                "reason": None,
            }
        )
        return cand, base, base_res, None

    # 2. run_metadata.json roles
    if meta_cand and meta_base:
        if meta_cand not in configs or meta_base not in configs:
            err = (
                f"CONFIG_IDENTITY_MISMATCH: run_metadata.json configurations ({meta_cand}, {meta_base}) "
                f"not found in detected {detected}."
            )
            base_res.update({"status": "CONFLICT", "reason": err})
            return None, None, base_res, err
        base_res.update(
            {
                "status": "RESOLVED",
                "source": "run_metadata",
                "candidate_config": meta_cand,
                "baseline_config": meta_base,
                "reason": None,
            }
        )
        return meta_cand, meta_base, base_res, None

    # 3. No explicit specification: check detected configuration count
    if len(configs) < 2:
        err = f"Need 2 configurations to compare; detected {len(configs)} ({detected})."
        base_res.update({"status": "MISSING", "reason": err})
        return (
            None,
            None,
            base_res,
            None,
        )  # handled as standard insufficient-configs state

    if len(configs) > 2:
        err = (
            f"AMBIGUOUS_CONFIG_ROLES: More than 2 configurations detected ({detected}); "
            f"specify --candidate-config and --baseline-config (or run_metadata.json) explicitly."
        )
        base_res.update({"status": "AMBIGUOUS", "reason": err})
        return None, None, base_res, err

    # Exactly 2 configs: allow auto-detection ONLY for unambiguous standard pairs
    cand_matches = [c for c in detected if c.lower() in CANDIDATE_ALIASES]
    base_matches = [c for c in detected if c.lower() in BASELINE_ALIASES]
    if len(cand_matches) == 1 and len(base_matches) == 1:
        cand, base = cand_matches[0], base_matches[0]
        base_res.update(
            {
                "status": "RESOLVED",
                "source": "standard_pair_auto",
                "candidate_config": cand,
                "baseline_config": base,
                "reason": None,
            }
        )
        return cand, base, base_res, None

    err = (
        f"AMBIGUOUS_CONFIG_ROLES: Cannot reliably identify Candidate vs Baseline for configurations {detected}. "
        f"Auto-detection requires an unambiguous standard pair (one of {sorted(CANDIDATE_ALIASES)} and one of {sorted(BASELINE_ALIASES)}). "
        f"Provide --candidate-config and --baseline-config or declare roles in run_metadata.json."
    )
    base_res.update({"status": "AMBIGUOUS", "reason": err})
    return None, None, base_res, err


def _display_config_order(
    configs: list[str], left: str | None = None, right: str | None = None
) -> list[str]:
    ordered: list[str] = []
    if left and left in configs:
        ordered.append(left)
    if right and right in configs and right not in ordered:
        ordered.append(right)
    ordered.extend(sorted(c for c in configs if c not in ordered))
    return ordered


def _aggregate_blind_comparator(
    records: list[dict],
    candidate_config: str | None,
    baseline_config: str | None,
    run_meta: dict | None = None,
) -> tuple[dict | None, list[str]]:
    if not records:
        return None, []

    errors: list[str] = []
    all_configs: set[str] = set()
    key_counts: dict[tuple[Any, int], int] = {}
    for rec in records:
        key = (rec["eval_id"], rec["run_number"])
        key_counts[key] = key_counts.get(key, 0) + 1
        all_configs.update(rec.get("configurations", {}).keys())

    duplicate_keys = sorted([k for k, c in key_counts.items() if c > 1], key=str)
    if duplicate_keys:
        errors.append(
            f"Duplicate comparator (eval_id, run_number) keys: {duplicate_keys}"
        )

    left, right, role_res, sel_err = _resolve_config_roles(
        sorted(all_configs), candidate_config, baseline_config, run_meta=run_meta
    )
    if sel_err:
        errors.append(sel_err)

    scores_by_cfg: dict[str, list[float | None]] = {c: [] for c in sorted(all_configs)}
    paired_deltas: list[float] = []
    wins: dict[str, int] = {c: 0 for c in sorted(all_configs)}
    ties = 0
    valid_pairs = 0

    for rec in records:
        cfgs = rec.get("configurations", {})
        for c in all_configs:
            if c in cfgs:
                scores_by_cfg[c].append(
                    numeric(cfgs[c].get("rubric", {}).get("overall_score"))
                )
        if left and right and left in cfgs and right in cfgs:
            sl = numeric(cfgs[left].get("rubric", {}).get("overall_score"))
            sr = numeric(cfgs[right].get("rubric", {}).get("overall_score"))
            if sl is not None and sr is not None:
                paired_deltas.append(sl - sr)
                valid_pairs += 1
        wcfg = rec.get("winner_configuration")
        if rec.get("winner_label") == "TIE":
            ties += 1
        elif isinstance(wcfg, str) and wcfg in wins:
            wins[wcfg] += 1

    total_judged = sum(wins.values()) + ties
    win_rates = {
        c: round(wins[c] / total_judged, 4) if total_judged > 0 else None
        for c in sorted(all_configs)
    }
    tie_rate = round(ties / total_judged, 4) if total_judged > 0 else None

    has_exp = any(
        r.get("evidence_source") == "blind_comparator_with_expectations"
        for r in records
    )
    evidence_type = (
        "BLIND_COMPARATOR_WITH_EXPECTATIONS"
        if has_exp
        else "SUBJECTIVE_BLIND_COMPARATOR"
    )

    summary = {
        "evidence_type": evidence_type,
        "status": "COMPARABLE"
        if (not errors and valid_pairs > 0 and left and right)
        else "INCONCLUSIVE",
        "candidate_config": left,
        "baseline_config": right,
        "role_resolution": role_res,
        "paired_comparisons": valid_pairs,
        "duplicate_run_keys": duplicate_keys,
        "overall_score_by_configuration": {
            c: calculate_stats(vals) for c, vals in scores_by_cfg.items()
        },
        "paired_overall_score_delta": round(sum(paired_deltas) / len(paired_deltas), 4)
        if paired_deltas
        else None,
        "wins_by_configuration": wins,
        "win_rates_by_configuration": win_rates,
        "ties": ties,
        "tie_rate": tie_rate,
        "total_judged": total_judged,
        "records": [
            {
                "eval_id": r["eval_id"],
                "run_number": r["run_number"],
                "evidence_source": r["evidence_source"],
                "source_file": r["source_file"],
                "mapping_file": r.get("mapping_file"),
                "integrity_proof": r.get("integrity_proof"),
                "mapping": r["mapping"],
                "winner_label": r["winner_label"],
                "winner_configuration": r["winner_configuration"],
                "rubric_scores": r["rubric_scores"],
            }
            for r in records
        ],
        "disclosure": (
            "Subjective blind rubric comparison does not replace objective criterion pass-rate verification."
            if not has_exp
            else "Blind comparator included expectation checks; raw comparison files preserved unmodified."
        ),
    }
    return summary, errors


def _analyze_criteria_and_buckets(
    results: dict[str, list[dict]],
    criteria_by_eval: dict[str, dict[str, dict]],
    left: str | None,
    right: str | None,
    role_resolution: dict[str, Any],
    validation_errors: list[str],
) -> tuple[dict, dict]:
    """Compute weighted scores, Core 100%, Critical zero-regression, and 4-bucket classification."""
    all_runs = [r for rs in results.values() for r in rs]
    modes = {r.get("criteria_mode") for r in all_runs}

    if validation_errors:
        criteria_mode = "INVALID"
    elif not all_runs:
        criteria_mode = "NONE"
    elif modes == {"STRUCTURED"}:
        criteria_mode = "STRUCTURED"
    elif "STRUCTURED" in modes and len(modes) > 1:
        criteria_mode = "INVALID"
        validation_errors.append(
            f"Mixed criteria modes across runs: {sorted(str(m) for m in modes)}"
        )
    elif "INVALID" in modes:
        criteria_mode = "INVALID"
    else:
        criteria_mode = "LEGACY_UNWEIGHTED"

    weighted_by_cfg: dict[str, dict] = {}
    coverage_by_cfg: dict[str, float | None] = {}
    for cfg, runs in results.items():
        weighted_by_cfg[cfg] = calculate_stats([r.get("weighted_score") for r in runs])
        covs = [
            r["measurement_coverage"]
            for r in runs
            if r.get("measurement_coverage") is not None
        ]
        coverage_by_cfg[cfg] = (
            round(sum(covs) / len(covs), 4)
            if (runs and len(covs) == len(runs))
            else None
        )

    weighted_delta: float | None = None
    paired_weighted_count = 0
    core_acceptance: dict[str, Any] = {
        "status": "LEGACY_UNWEIGHTED"
        if criteria_mode == "LEGACY_UNWEIGHTED"
        else "INCOMPLETE",
        "core_criteria_count": 0,
        "total_checks": 0,
        "measured_checks": 0,
        "passed_checks": 0,
        "rate": None,
        "all_passed": False,
        "failed_or_missing": [],
    }
    critical_regression: dict[str, Any] = {
        "status": "LEGACY_UNWEIGHTED"
        if criteria_mode == "LEGACY_UNWEIGHTED"
        else "UNKNOWN_INCOMPLETE",
        "critical_criteria_count": 0,
        "regressed_criteria": [],
        "incomplete_criteria": [],
        "per_criterion": [],
    }
    bucket_items: list[dict] = []

    if criteria_mode == "STRUCTURED" and left and right:
        left_by_key = {
            (r["eval_id"], r["run_number"]): r for r in results.get(left, [])
        }
        right_by_key = {
            (r["eval_id"], r["run_number"]): r for r in results.get(right, [])
        }
        paired_keys = sorted(
            set(left_by_key) & set(right_by_key), key=lambda x: (str(x[0]), x[1])
        )

        # Weighted delta over complete paired runs
        w_diffs = []
        for k in paired_keys:
            lw = left_by_key[k].get("weighted_score")
            rw = right_by_key[k].get("weighted_score")
            if lw is not None and rw is not None:
                w_diffs.append(lw - rw)
        paired_weighted_count = len(w_diffs)
        if (
            paired_keys
            and len(w_diffs) == len(paired_keys)
            and set(left_by_key) == set(right_by_key)
        ):
            weighted_delta = round(sum(w_diffs) / len(w_diffs), 6)

        # Core Acceptance on candidate (left) runs
        core_total = 0
        core_measured = 0
        core_passed = 0
        core_issues: list[dict] = []
        core_ids_seen: set[tuple[str, str]] = set()
        for r in results.get(left, []):
            ev_key = str(r["eval_id"])
            cdefs = criteria_by_eval.get(ev_key, {})
            for cid, cdef in cdefs.items():
                if not cdef.get("core"):
                    continue
                core_ids_seen.add((ev_key, cid))
                core_total += 1
                res = r.get("criterion_results", {}).get(cid)
                st = res.get("status") if isinstance(res, dict) else "MISSING"
                if st == "PASS":
                    core_measured += 1
                    core_passed += 1
                elif st == "FAIL":
                    core_measured += 1
                    core_issues.append(
                        {
                            "eval_id": r["eval_id"],
                            "run_number": r["run_number"],
                            "criterion_id": cid,
                            "status": "FAIL",
                        }
                    )
                else:
                    core_issues.append(
                        {
                            "eval_id": r["eval_id"],
                            "run_number": r["run_number"],
                            "criterion_id": cid,
                            "status": st,
                        }
                    )

        core_acceptance["core_criteria_count"] = len(core_ids_seen)
        core_acceptance["total_checks"] = core_total
        core_acceptance["measured_checks"] = core_measured
        core_acceptance["passed_checks"] = core_passed
        core_acceptance["failed_or_missing"] = core_issues
        if core_total == 0:
            core_acceptance["status"] = "NOT_APPLICABLE"
            core_acceptance["all_passed"] = False
        elif core_measured < core_total:
            core_acceptance["status"] = "INCOMPLETE"
            core_acceptance["rate"] = None
            core_acceptance["all_passed"] = False
        else:
            core_acceptance["rate"] = round(core_passed / core_total, 6)
            core_acceptance["all_passed"] = core_passed == core_total
            core_acceptance["status"] = "PASS" if core_passed == core_total else "FAIL"

        # Per-criterion paired stats -> Critical Regression + 4-Bucket Classification
        crit_entries: list[dict] = []
        regressed: list[str] = []
        incomplete_crit: list[str] = []
        all_eval_ids = sorted({str(r["eval_id"]) for r in all_runs})
        all_keys_union = sorted(
            set(left_by_key) | set(right_by_key), key=lambda x: (str(x[0]), x[1])
        )

        for ev_key in all_eval_ids:
            cdefs = criteria_by_eval.get(ev_key, {})
            ev_keys = [k for k in all_keys_union if str(k[0]) == ev_key]
            for cid, cdef in cdefs.items():
                l_vals: list[int] = []
                r_vals: list[int] = []
                missing_pairs = 0
                paired_transitions_regressed = 0
                for k in ev_keys:
                    lr = left_by_key.get(k)
                    rr = right_by_key.get(k)
                    if lr is None or rr is None:
                        missing_pairs += 1
                        continue
                    ls = lr.get("criterion_results", {}).get(cid, {}).get("status")
                    rs = rr.get("criterion_results", {}).get(cid, {}).get("status")
                    if ls not in ("PASS", "FAIL") or rs not in ("PASS", "FAIL"):
                        missing_pairs += 1
                        continue
                    lv = 1 if ls == "PASS" else 0
                    rv = 1 if rs == "PASS" else 0
                    l_vals.append(lv)
                    r_vals.append(rv)
                    if lv < rv:
                        paired_transitions_regressed += 1

                if missing_pairs == 0 and l_vals:
                    cand_rate = round(sum(l_vals) / len(l_vals), 6)
                    base_rate = round(sum(r_vals) / len(r_vals), 6)
                    c_delta = round(cand_rate - base_rate, 6)
                    bucket = classify_bucket(base_rate, cand_rate)
                else:
                    cand_rate = None
                    base_rate = None
                    c_delta = None
                    bucket = "INSUFFICIENT_DATA"

                bucket_items.append(
                    {
                        "eval_id": ev_key,
                        "criterion_id": cid,
                        "weight": cdef["weight"],
                        "core": cdef["core"],
                        "critical": cdef["critical"],
                        "baseline_rate": base_rate,
                        "candidate_rate": cand_rate,
                        "delta": c_delta,
                        "bucket": bucket,
                        "paired_count": len(l_vals),
                        "missing_pairs": missing_pairs,
                    }
                )

                if cdef.get("critical"):
                    if missing_pairs > 0 or not l_vals:
                        c_status = "UNKNOWN_INCOMPLETE"
                        incomplete_crit.append(f"{ev_key}:{cid}")
                    elif (
                        base_rate is not None
                        and cand_rate is not None
                        and cand_rate < base_rate
                    ):
                        c_status = "REGRESSION"
                        regressed.append(f"{ev_key}:{cid}")
                    else:
                        c_status = "NO_REGRESSION"
                    crit_entries.append(
                        {
                            "eval_id": ev_key,
                            "criterion_id": cid,
                            "baseline_pass_rate": base_rate,
                            "candidate_pass_rate": cand_rate,
                            "delta": c_delta,
                            "paired_count": len(l_vals),
                            "missing_pairs": missing_pairs,
                            "paired_regressions": paired_transitions_regressed,
                            "status": c_status,
                        }
                    )

        critical_regression["critical_criteria_count"] = len(crit_entries)
        critical_regression["per_criterion"] = crit_entries
        critical_regression["regressed_criteria"] = regressed
        critical_regression["incomplete_criteria"] = incomplete_crit
        if not crit_entries:
            critical_regression["status"] = "NOT_APPLICABLE"
        elif regressed:
            critical_regression["status"] = "REGRESSION"
        elif incomplete_crit:
            critical_regression["status"] = "UNKNOWN_INCOMPLETE"
        else:
            critical_regression["status"] = "NO_REGRESSION"

    bucket_counts = {
        b: 0 for b in ("A", "B", "C", "D", "INSUFFICIENT_DATA", "UNCLASSIFIED")
    }
    for item in bucket_items:
        bucket_counts[item["bucket"]] = bucket_counts.get(item["bucket"], 0) + 1

    criteria_analysis = {
        "criteria_mode": criteria_mode,
        "candidate_config": left,
        "baseline_config": right,
        "role_resolution": role_resolution,
        "weighted_score": {
            "by_configuration": weighted_by_cfg,
            "measurement_coverage_by_configuration": coverage_by_cfg,
            "paired_delta": weighted_delta,
            "paired_runs": paired_weighted_count,
        },
        "core_acceptance": core_acceptance,
        "critical_regression": critical_regression,
        "validation_errors": validation_errors,
    }
    bucket_summary = {
        "threshold": 0.80,
        "priority_order": ["D", "C", "A", "B"],
        "counts": bucket_counts,
        "items": bucket_items,
    }
    return criteria_analysis, bucket_summary


def load_run_results(
    benchmark_dir: Path,
    criteria_by_eval: dict[str, dict[str, dict]],
) -> tuple[dict[str, list[dict]], list[str]]:
    search_dir = (
        benchmark_dir / "runs" if (benchmark_dir / "runs").is_dir() else benchmark_dir
    )
    eval_dirs = sorted(p for p in search_dir.glob("eval-*") if p.is_dir())
    results: dict[str, list[dict]] = {}
    errors: list[str] = []

    for eval_index, eval_dir in enumerate(eval_dirs):
        metadata = _read_json(eval_dir / "eval_metadata.json") or {}
        eval_id = metadata.get("eval_id")
        if isinstance(eval_id, bool) or not isinstance(eval_id, (str, int, float)):
            eval_id = None
        if eval_id is None:
            try:
                eval_id = int(eval_dir.name.split("-", 1)[1])
            except (IndexError, ValueError):
                eval_id = eval_index

        cdefs = criteria_by_eval.get(str(eval_id))
        for config_dir in sorted(p for p in eval_dir.iterdir() if p.is_dir()):
            if config_dir.name in (
                "blind_mappings",
                "comparisons",
                "canonical_records",
            ):
                continue
            run_dirs = sorted(p for p in config_dir.glob("run-*") if p.is_dir())
            if not run_dirs:
                continue
            config = config_dir.name
            results.setdefault(config, [])
            for run_dir in run_dirs:
                try:
                    run_number = int(run_dir.name.split("-", 1)[1])
                    if run_number <= 0:
                        raise ValueError("run number must be positive")
                except (IndexError, ValueError):
                    errors.append(f"Invalid run directory name: {run_dir}")
                    continue
                res, run_errs = _extract_grader_run(
                    eval_id, run_number, run_dir, config, cdefs
                )
                errors.extend(run_errs)
                if res is not None:
                    results[config].append(res)

    return results, errors


def _inject_comparator_expectation_runs(
    grader_results: dict[str, list[dict]],
    comparator_records: list[dict],
    criteria_by_eval: dict[str, dict[str, dict]],
) -> tuple[dict[str, list[dict]], list[str]]:
    """If a comparator pair has verifiable expectations and no Grader run exists for that key, add it cleanly without double-counting."""
    errors: list[str] = []
    merged: dict[str, list[dict]] = {k: list(v) for k, v in grader_results.items()}
    existing_keys: set[tuple[str, Any, int]] = {
        (cfg, r["eval_id"], r["run_number"])
        for cfg, runs in grader_results.items()
        for r in runs
    }

    for rec in comparator_records:
        if rec.get("evidence_source") != "blind_comparator_with_expectations":
            continue
        ev_id = rec["eval_id"]
        run_num = rec["run_number"]
        cdefs = criteria_by_eval.get(str(ev_id))
        for cfg, side in rec.get("configurations", {}).items():
            if (cfg, ev_id, run_num) in existing_keys:
                continue
            side_crits = side.get("criterion_results")
            weighted_info = None
            c_mode = "LEGACY_UNWEIGHTED"
            if isinstance(side_crits, list) and side_crits:
                if cdefs:
                    c_mode = "STRUCTURED"
                    weighted_info = compute_run_weighted_score(
                        cdefs, side_crits, f"comparator:{rec['source_file']}:{cfg}"
                    )
                    errors.extend(weighted_info["errors"])
                else:
                    c_mode = "INVALID"
                    errors.append(
                        f"Comparator {rec['source_file']} has criterion_results without criteria definitions"
                    )

            m = side.get("metrics", {})
            merged.setdefault(cfg, []).append(
                {
                    "eval_id": ev_id,
                    "run_number": run_num,
                    "evidence_source": "blind_comparator_with_expectations",
                    "source_file": rec["source_file"],
                    "criteria_mode": c_mode,
                    "pass_rate": weighted_info["pass_rate"]
                    if weighted_info
                    else side.get("pass_rate"),
                    "weighted_score": weighted_info["weighted_score"]
                    if weighted_info
                    else None,
                    "measurement_coverage": weighted_info["measurement_coverage"]
                    if weighted_info
                    else None,
                    "passed": weighted_info["passed"]
                    if weighted_info
                    else side.get("passed"),
                    "failed": weighted_info["failed"]
                    if weighted_info
                    else side.get("failed"),
                    "not_measured": weighted_info["not_measured"]
                    if weighted_info
                    else 0,
                    "total": weighted_info["total"]
                    if weighted_info
                    else side.get("total"),
                    "time_seconds": m.get("time_seconds"),
                    "tokens": m.get("tokens"),
                    "output_chars": m.get("output_chars"),
                    "tool_calls": m.get("tool_calls"),
                    "errors": m.get("errors"),
                    "expectations": side.get("expectations") or [],
                    "criterion_results": weighted_info["results_by_id"]
                    if weighted_info
                    else {},
                    "notes": [],
                }
            )
            existing_keys.add((cfg, ev_id, run_num))

    return merged, errors


def aggregate_results(
    results: dict[str, list[dict]],
    candidate_config: str | None = None,
    baseline_config: str | None = None,
    run_meta: dict | None = None,
) -> tuple[dict, dict, str | None, str | None, dict[str, Any], str | None]:
    raw_configs = sorted(results.keys())
    left, right, role_res, sel_err = _resolve_config_roles(
        raw_configs, candidate_config, baseline_config, run_meta=run_meta
    )
    configs = _display_config_order(raw_configs, left, right)

    summary: dict[str, dict] = {}
    metrics_list = (
        "pass_rate",
        "weighted_score",
        "time_seconds",
        "tokens",
        "output_chars",
        "tool_calls",
        "errors",
    )
    for config in configs:
        runs = results[config]
        summary[config] = {
            metric: calculate_stats([r.get(metric) for r in runs])
            for metric in metrics_list
        }

    comparison: dict[str, Any] = {
        "status": "INCONCLUSIVE",
        "candidate_config": left,
        "baseline_config": right,
        "role_resolution": role_res,
        "paired_runs": 0,
        "reason": "Need two configurations with matching, unique eval/run pairs and complete pass-rate measurements.",
        "paired_metric_counts": {},
        "duplicate_run_keys": {},
        "minimum_repeats_for_release": 3,
        "evidence_level": "INSUFFICIENT",
    }
    delta = {m: None for m in metrics_list}
    counts = {c: len(results[c]) for c in configs}

    if sel_err:
        comparison["reason"] = sel_err
    elif left and right:
        left_runs, right_runs = results[left], results[right]
        left_keys_list = [(r["eval_id"], r["run_number"]) for r in left_runs]
        right_keys_list = [(r["eval_id"], r["run_number"]) for r in right_runs]
        left_keys, right_keys = set(left_keys_list), set(right_keys_list)
        left_dupes = sorted(
            {k for k in left_keys if left_keys_list.count(k) > 1}, key=str
        )
        right_dupes = sorted(
            {k for k in right_keys if right_keys_list.count(k) > 1}, key=str
        )
        if left_dupes or right_dupes:
            comparison["duplicate_run_keys"] = {left: left_dupes, right: right_dupes}
            comparison["reason"] = (
                "Duplicate (eval_id, run_number) keys detected; comparison is unsafe."
            )
        elif left_keys == right_keys and left_keys:
            paired_keys = sorted(left_keys, key=lambda x: (str(x[0]), x[1]))
            left_by_key = {(r["eval_id"], r["run_number"]): r for r in left_runs}
            right_by_key = {(r["eval_id"], r["run_number"]): r for r in right_runs}
            paired_metric_counts = {}
            complete_primary = True
            for metric in delta:
                diffs = []
                for key in paired_keys:
                    a, b = left_by_key[key].get(metric), right_by_key[key].get(metric)
                    if a is not None and b is not None:
                        diffs.append(a - b)
                paired_metric_counts[metric] = len(diffs)
                if metric == "pass_rate" and len(diffs) != len(paired_keys):
                    complete_primary = False
                if len(diffs) == len(paired_keys):
                    delta[metric] = round(sum(diffs) / len(diffs), 4)
            comparison["paired_runs"] = len(paired_keys)
            comparison["paired_metric_counts"] = paired_metric_counts
            if complete_primary:
                comparison.update(
                    {
                        "status": "COMPARABLE",
                        "reason": None,
                        "evidence_level": "REPEATED"
                        if len(paired_keys) >= 3
                        else "PRELIMINARY",
                    }
                )
            else:
                comparison["reason"] = (
                    "Run pairs match, but one or more primary pass-rate measurements are missing."
                )
        elif left_keys & right_keys:
            comparison["paired_runs"] = len(left_keys & right_keys)
            comparison["reason"] = (
                "Configuration run sets differ; deltas suppressed to avoid an unbalanced comparison."
            )
        else:
            comparison["reason"] = (
                "No matching (eval_id, run_number) pairs across selected configurations."
            )

    summary["delta"] = delta
    return (
        summary,
        {"comparison": comparison, "run_counts_by_configuration": counts},
        left,
        right,
        role_res,
        sel_err,
    )


def generate_benchmark(
    benchmark_dir: Path,
    skill_name: str | None = None,
    skill_path: str | None = None,
    executor_model: str | None = None,
    analyzer_model: str | None = None,
    run_metadata_path: Path | None = None,
    evals_file: Path | None = None,
    candidate_config: str | None = None,
    baseline_config: str | None = None,
) -> dict:
    # Load optional run metadata (never fabricate defaults)
    meta_file = run_metadata_path or (benchmark_dir / "run_metadata.json")
    meta_load_errors: list[str] = []
    if run_metadata_path is not None and not run_metadata_path.is_file():
        meta_load_errors.append(
            f"Specified run_metadata file not found: {run_metadata_path}"
        )
        run_meta: dict = {}
    elif meta_file.is_file():
        loaded_meta = _read_json(meta_file)
        if loaded_meta is None:
            meta_load_errors.append(f"Invalid JSON in run_metadata file: {meta_file}")
            run_meta = {}
        else:
            run_meta = loaded_meta
    else:
        run_meta = {}

    resolved_skill_name = clean_meta(skill_name) or clean_meta(
        run_meta.get("skill_name")
    )
    resolved_skill_path = clean_meta(skill_path) or clean_meta(
        run_meta.get("skill_path")
    )
    resolved_executor = clean_meta(executor_model) or clean_meta(
        run_meta.get("executor_model")
    )
    resolved_analyzer = clean_meta(analyzer_model) or clean_meta(
        run_meta.get("analyzer_model")
    )

    criteria_by_eval, crit_errors = _load_evals_criteria(benchmark_dir, evals_file)
    grader_results, grader_errors = load_run_results(benchmark_dir, criteria_by_eval)
    comparator_records, comp_load_errors = _discover_comparator_records(benchmark_dir)
    merged_results, merge_errors = _inject_comparator_expectation_runs(
        grader_results, comparator_records, criteria_by_eval
    )

    all_errors = (
        meta_load_errors + crit_errors + grader_errors + comp_load_errors + merge_errors
    )

    run_summary, audit, left, right, role_res, role_err = aggregate_results(
        merged_results,
        candidate_config=candidate_config,
        baseline_config=baseline_config,
        run_meta=run_meta,
    )
    if role_err:
        all_errors.append(role_err)

    comp_summary, comp_agg_errors = _aggregate_blind_comparator(
        comparator_records,
        candidate_config=candidate_config,
        baseline_config=baseline_config,
        run_meta=run_meta,
    )
    all_errors.extend(comp_agg_errors)

    # Cross-channel role consistency check when both Grader and Comparator are present
    if merged_results and comp_summary:
        c_left = comp_summary.get("candidate_config")
        c_right = comp_summary.get("baseline_config")
        if (
            left
            and right
            and c_left
            and c_right
            and (left != c_left or right != c_right)
        ):
            all_errors.append(
                f"CONFIG_IDENTITY_MISMATCH: Grader roles ({left}, {right}) differ from "
                f"Comparator roles ({c_left}, {c_right})."
            )

    criteria_analysis, bucket_summary = _analyze_criteria_and_buckets(
        merged_results, criteria_by_eval, left, right, role_res, list(all_errors)
    )

    runs = []
    for config in _display_config_order(list(merged_results), left, right):
        for result in merged_results[config]:
            runs.append(
                {
                    "eval_id": result["eval_id"],
                    "configuration": config,
                    "run_number": result["run_number"],
                    "evidence_source": result["evidence_source"],
                    "criteria_mode": result["criteria_mode"],
                    "result": {
                        k: result.get(k)
                        for k in (
                            "pass_rate",
                            "weighted_score",
                            "measurement_coverage",
                            "passed",
                            "failed",
                            "not_measured",
                            "total",
                            "time_seconds",
                            "tokens",
                            "output_chars",
                            "tool_calls",
                            "errors",
                        )
                    },
                    "expectations": result["expectations"],
                    "criterion_results": list(
                        result.get("criterion_results", {}).values()
                    ),
                    "notes": result["notes"],
                }
            )

    eval_ids_set = {r["eval_id"] for rs in merged_results.values() for r in rs}
    for rec in comparator_records:
        eval_ids_set.add(rec["eval_id"])
    eval_ids = sorted(eval_ids_set, key=str)

    counts = audit["run_counts_by_configuration"]
    all_equal = len(set(counts.values())) <= 1

    has_objective_grader = any(
        r.get("evidence_source") == "objective_grader"
        for rs in grader_results.values()
        for r in rs
    )
    has_blind_comparator = len(comparator_records) > 0
    has_comp_exp = any(
        r.get("evidence_source") == "blind_comparator_with_expectations"
        for r in comparator_records
    )

    evidence_types: list[str] = []
    if has_objective_grader:
        evidence_types.append("OBJECTIVE_GRADER")
    if has_comp_exp:
        evidence_types.append("BLIND_COMPARATOR_WITH_EXPECTATIONS")
    if has_blind_comparator and not has_comp_exp:
        evidence_types.append("SUBJECTIVE_BLIND_COMPARATOR")

    effective_criteria_mode = criteria_analysis["criteria_mode"]
    if effective_criteria_mode == "NONE" and has_blind_comparator and not has_comp_exp:
        effective_criteria_mode = "SUBJECTIVE_ONLY"
        criteria_analysis["criteria_mode"] = "SUBJECTIVE_ONLY"

    objective_comparable = audit["comparison"]["status"] == "COMPARABLE"
    subjective_comparable = bool(
        comp_summary and comp_summary.get("status") == "COMPARABLE"
    )
    overall_comparable = (
        objective_comparable or subjective_comparable
    ) and not all_errors
    if all_errors:
        audit["comparison"]["status"] = "INCONCLUSIVE"
        audit["comparison"]["reason"] = f"Validation errors detected: {all_errors[0]}"

    benchmark = {
        "schema_version": SCHEMA_VERSION,
        "metadata": {
            "skill_name": resolved_skill_name,
            "skill_path": resolved_skill_path,
            "executor_model": resolved_executor,
            "analyzer_model": resolved_analyzer,
            "timestamp": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
            "evals_run": eval_ids,
            "runs_per_configuration": next(iter(counts.values()))
            if all_equal and counts
            else None,
            "run_counts_by_configuration": counts,
        },
        "status": "COMPARABLE" if overall_comparable else "INCONCLUSIVE",
        "evidence_summary": {
            "has_objective_grader": has_objective_grader,
            "has_blind_comparator": has_blind_comparator,
            "has_comparator_expectations": has_comp_exp,
            "evidence_types": evidence_types,
            "criteria_mode": effective_criteria_mode,
        },
        "comparison": audit["comparison"],
        "runs": runs,
        "run_summary": run_summary,
        "blind_comparator": comp_summary,
        "criteria_analysis": criteria_analysis,
        "bucket_summary": bucket_summary,
        "notes": all_errors,
    }
    return benchmark


def _fmt(value: Any, digits: int = 1, suffix: str = "") -> str:
    return "n/a" if value is None else f"{value:.{digits}f}{suffix}"


def generate_markdown(benchmark: dict) -> str:
    metadata, summary = benchmark["metadata"], benchmark["run_summary"]
    comp = benchmark.get("comparison", {})
    configs = [k for k in summary if k != "delta"]
    a = comp.get("candidate_config") or (
        configs[0] if len(configs) >= 1 else "candidate"
    )
    b = comp.get("baseline_config") or (configs[1] if len(configs) >= 2 else "baseline")
    delta = summary.get("delta", {})
    ev_sum = benchmark.get("evidence_summary", {})
    rr = comp.get("role_resolution", {})
    lines = [
        f"# Skill Benchmark: {metadata['skill_name'] or 'unmeasured'}",
        "",
        f"**Date:** {metadata['timestamp']}",
        f"**Executor Model:** {metadata['executor_model'] or 'unmeasured'}",
        f"**Analyzer Model:** {metadata['analyzer_model'] or 'unmeasured'}",
        f"**Status:** {benchmark.get('status', 'INCONCLUSIVE')}",
        f"**Role Resolution:** {rr.get('status', 'UNKNOWN')} ({rr.get('source', 'unresolved')}: candidate={a}, baseline={b})",
        f"**Evidence Types:** {', '.join(ev_sum.get('evidence_types') or ['NONE'])}",
        f"**Criteria Mode:** {ev_sum.get('criteria_mode', 'NONE')}",
        f"**Runs:** {json.dumps(metadata.get('run_counts_by_configuration', {}), sort_keys=True)}",
        f"**Evidence level:** {comp.get('evidence_level', 'INSUFFICIENT')} "
        f"(at least {comp.get('minimum_repeats_for_release', 3)} paired runs recommended for release evidence)",
        "",
        "## Objective Summary",
        "",
        f"| Metric | {a} | {b} | Delta ({a} - {b}) |",
        "|---|---:|---:|---:|",
    ]
    for metric, label, digits in (
        ("weighted_score", "Weighted score", 4),
        ("pass_rate", "Pass rate", 3),
        ("time_seconds", "Time (s)", 2),
        ("tokens", "Tokens", 1),
        ("output_chars", "Output chars", 1),
        ("tool_calls", "Tool calls", 1),
        ("errors", "Errors", 1),
    ):
        av = summary.get(a, {}).get(metric, {}).get("mean")
        bv = summary.get(b, {}).get(metric, {}).get("mean")
        dv = delta.get(metric)
        lines.append(
            f"| {label} | {_fmt(av, digits)} | {_fmt(bv, digits)} | {_fmt(dv, digits, '+' if dv is not None and dv >= 0 else '')} |"
        )

    bc = benchmark.get("blind_comparator")
    if bc:
        lines.extend(
            [
                "",
                "## Blind Comparator Summary",
                "",
                f"- **Evidence Type:** {bc['evidence_type']}",
                f"- **Paired Comparisons:** {bc['paired_comparisons']}",
                f"- **Paired Overall Score Delta:** {_fmt(bc.get('paired_overall_score_delta'), 3)}",
                f"- **Wins:** {json.dumps(bc.get('wins_by_configuration', {}), sort_keys=True)} | **Ties:** {bc.get('ties', 0)}",
                f"- **Disclosure:** {bc.get('disclosure', '')}",
            ]
        )

    ca = benchmark.get("criteria_analysis", {})
    lines.extend(
        [
            "",
            "## Criteria & Gate Readiness",
            "",
            f"- **Core Acceptance:** {ca.get('core_acceptance', {}).get('status')} "
            f"({ca.get('core_acceptance', {}).get('passed_checks', 0)}/{ca.get('core_acceptance', {}).get('total_checks', 0)})",
            f"- **Critical Regression:** {ca.get('critical_regression', {}).get('status')}",
            f"- **Bucket Counts:** {json.dumps(benchmark.get('bucket_summary', {}).get('counts', {}), sort_keys=True)}",
        ]
    )

    lines.extend(
        [
            "",
            "## Interpretation",
            "",
            comp.get("reason")
            or f"Compared {comp.get('paired_runs', 0)} paired run(s).",
        ]
    )
    if benchmark.get("notes"):
        lines.extend(
            ["", "## Notes / Validation Issues", ""]
            + [f"- {note}" for note in benchmark["notes"]]
        )
    return "\n".join(lines) + "\n"


def _configure_stdio() -> None:
    for stream in (sys.stdout, sys.stderr):
        reconfigure = getattr(stream, "reconfigure", None)
        if callable(reconfigure):
            reconfigure(encoding="utf-8", errors="replace")


def main() -> int:
    _configure_stdio()
    parser = argparse.ArgumentParser(
        description="Aggregate benchmark results across Objective Grader and Blind Comparator without fabricating missing telemetry or guessing config roles."
    )
    parser.add_argument(
        "benchmark_dir",
        type=Path,
        help="Benchmark iteration directory containing eval-* folders",
    )
    parser.add_argument(
        "--skill-name",
        default=None,
        help="Real skill name (omit or leave null if unknown)",
    )
    parser.add_argument(
        "--skill-path",
        default=None,
        help="Real skill path (omit or leave null if unknown)",
    )
    parser.add_argument(
        "--executor-model",
        default=None,
        help="Actual executor model identifier (null if unknown)",
    )
    parser.add_argument(
        "--analyzer-model",
        default=None,
        help="Actual analyzer/grader model identifier (null if unknown)",
    )
    parser.add_argument(
        "--run-metadata",
        type=Path,
        default=None,
        help="Optional JSON file with run metadata and/or candidate/baseline roles",
    )
    parser.add_argument(
        "--evals-file",
        type=Path,
        default=None,
        help="Optional evals.json defining structured criteria",
    )
    parser.add_argument(
        "--candidate-config",
        default=None,
        help="Explicit candidate configuration name (required for custom names or >2 configs)",
    )
    parser.add_argument(
        "--baseline-config",
        default=None,
        help="Explicit baseline configuration name (required for custom names or >2 configs)",
    )
    parser.add_argument(
        "--output", "-o", type=Path, help="Output path for benchmark.json"
    )
    args = parser.parse_args()

    if not args.benchmark_dir.is_dir():
        print(f"Directory not found: {args.benchmark_dir}", file=sys.stderr)
        return 1

    benchmark = generate_benchmark(
        args.benchmark_dir,
        skill_name=args.skill_name,
        skill_path=args.skill_path,
        executor_model=args.executor_model,
        analyzer_model=args.analyzer_model,
        run_metadata_path=args.run_metadata,
        evals_file=args.evals_file,
        candidate_config=args.candidate_config,
        baseline_config=args.baseline_config,
    )
    output_json = args.output or (args.benchmark_dir / "benchmark.json")
    output_json.parent.mkdir(parents=True, exist_ok=True)
    output_json.write_text(
        json.dumps(benchmark, indent=2, ensure_ascii=False) + "\n", encoding="utf-8"
    )
    output_json.with_suffix(".md").write_text(
        generate_markdown(benchmark), encoding="utf-8"
    )
    print(f"Generated: {output_json}")
    print(f"Status: {benchmark['status']}")
    for config, count in benchmark["metadata"]["run_counts_by_configuration"].items():
        rate = benchmark["run_summary"][config]["pass_rate"]["mean"]
        wscore = benchmark["run_summary"][config]["weighted_score"]["mean"]
        print(
            f"  {config}: runs={count}, pass_rate={_fmt(rate, 3)}, weighted_score={_fmt(wscore, 4)}"
        )
    has_evidence = bool(benchmark["runs"]) or bool(benchmark.get("blind_comparator"))
    return 0 if (has_evidence and benchmark["status"] == "COMPARABLE") else 2


if __name__ == "__main__":
    raise SystemExit(main())
