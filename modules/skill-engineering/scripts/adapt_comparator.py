#!/usr/bin/env python3
"""Unblind raw Comparator outputs into Canonical Evaluation Records.

Preserves strict blinding:
- Raw comparison.json must be produced without A/B-to-configuration mapping.
- Mapping lives in a separate orchestrator-only blind_mapping.json file.
- Raw comparison.json is never overwritten.
- Dynamically detects identity leakage for BOTH standard and custom configuration names
  across inputs, paths, logs, metadata, context, and reasoning.
- Binds every Canonical Evaluation Record to SHA-256 digests of comparison.json and
  blind_mapping.json so downstream aggregators can independently re-verify integrity
  rather than trusting a bare boolean flag.
- Rubric-only comparisons NEVER fabricate objective passed/failed/pass_rate.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import math
import re
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

ALWAYS_FORBIDDEN_TOKENS = (
    "with_skill",
    "without_skill",
    "new_skill",
    "old_skill",
    "blind_mapping",
    "blind_mappings",
)
ROLE_HINT_TOKENS = ("baseline", "candidate")
PROSE_ONLY_ROOT_KEYS = {"reasoning", "summary", "notes"}


def _finite_number(value: Any) -> float | None:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    f = float(value)
    return f if math.isfinite(f) else None


def _sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def _read_json(path: Path) -> tuple[dict | None, str | None]:
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return None, f"File not found: {path}"
    except (OSError, json.JSONDecodeError) as exc:
        return None, f"Invalid JSON in {path}: {exc}"
    if not isinstance(raw, dict):
        return None, f"JSON root must be an object in {path}"
    return raw, None


def _iter_string_fields(obj: Any, path: str = "") -> list[tuple[str, str]]:
    """Collect (field_path, text) pairs across all nested dicts/lists in comparison.json."""
    out: list[tuple[str, str]] = []
    if isinstance(obj, str):
        out.append((path, obj))
    elif isinstance(obj, dict):
        for k, v in obj.items():
            sub_path = f"{path}.{k}" if path else str(k)
            # Also inspect dict keys inside inputs/logs/metadata/context for leaked names
            if path and isinstance(k, str):
                root_key = path.split(".", 1)[0]
                if root_key not in (
                    "rubric",
                    "criterion_results",
                    "expectation_results",
                    "output_quality",
                ):
                    out.append((f"{sub_path}#key", k))
            out.extend(_iter_string_fields(v, sub_path))
    elif isinstance(obj, list):
        for idx, item in enumerate(obj):
            out.extend(_iter_string_fields(item, f"{path}[{idx}]"))
    return out


def _token_pattern(token: str) -> re.Pattern[str]:
    """Boundary-aware regex matching a configuration token in prose, paths, or JSON strings."""
    escaped = re.escape(token)
    return re.compile(rf"(?<![A-Za-z0-9]){escaped}(?![A-Za-z0-9])", re.IGNORECASE)


def _is_generic_english_role_word(token: str) -> bool:
    return token.strip().lower() in ROLE_HINT_TOKENS


def _prose_attribution_detected(text: str, token: str) -> bool:
    """Detect identity attribution of a generic word (e.g. 'baseline'/'candidate') in free-text reasoning."""
    esc = re.escape(token)
    patterns = [
        # Path segment: /baseline/ or \baseline\ or baseline/run-1
        re.compile(rf"[/\\]{esc}(?:[/\\]|$|\b)", re.IGNORECASE),
        # Parenthetical / bracketed / labeled identity: (baseline), [candidate], A: baseline, output A is baseline
        re.compile(rf"[\(\[\{{]\s*{esc}\s*[\)\]\}}]", re.IGNORECASE),
        re.compile(
            rf"\b(?:output|option|response|side|config(?:uration)?)\s+[AB]\s+(?:is|was|from|represents|=|:)\s+(?:the\s+)?{esc}\b",
            re.IGNORECASE,
        ),
        re.compile(
            rf"\b{esc}\s+(?:is|was|=|:)\s+(?:output|option|response|side)\s+[AB]\b",
            re.IGNORECASE,
        ),
    ]
    return any(p.search(text) for p in patterns)


def _check_blind_leak(
    comparison: dict,
    mapping: dict[str, str],
    blind_integrity: dict,
    mapping_path: Path | None = None,
) -> list[str]:
    errors: list[str] = []
    if blind_integrity.get("mapping_withheld_from_comparator") is not True:
        errors.append(
            "BLIND_INTEGRITY_VIOLATION: mapping_withheld_from_comparator is not true"
        )
    if blind_integrity.get("leaked_config_tokens_detected") is True:
        errors.append(
            "BLIND_INTEGRITY_VIOLATION: leaked_config_tokens_detected is true"
        )
    if "mapping" in comparison:
        errors.append(
            "BLIND_INTEGRITY_VIOLATION: raw comparison.json contains 'mapping' field (A/B identity leaked to comparator)"
        )
    if "blind_mapping" in comparison or "blind_mapping_file" in comparison:
        errors.append(
            "BLIND_INTEGRITY_VIOLATION: raw comparison.json references blind_mapping metadata"
        )

    # Build token sets:
    # 1. Exact configured names (standard OR custom, e.g. 'candidate-release-2026', 'baseline-stable', 'skill-v2')
    config_tokens = [
        cfg.strip() for cfg in mapping.values() if isinstance(cfg, str) and cfg.strip()
    ]
    mapping_basename = mapping_path.name if mapping_path is not None else ""

    fields = _iter_string_fields(comparison)
    seen_violations: set[tuple[str, str]] = set()

    def _add_violation(token: str, field_path: str, detail: str) -> None:
        key = (token.lower(), field_path)
        if key not in seen_violations:
            seen_violations.add(key)
            errors.append(detail)

    for field_path, text in fields:
        if not text:
            continue
        root_key = field_path.split(".", 1)[0].split("[", 1)[0]
        is_prose_field = root_key in PROSE_ONLY_ROOT_KEYS

        # 1. Check mapping filename leak
        if (
            mapping_basename
            and len(mapping_basename) >= 4
            and mapping_basename.lower() in text.lower()
        ):
            _add_violation(
                mapping_basename,
                field_path,
                f"BLIND_INTEGRITY_VIOLATION: comparator field '{field_path}' references mapping file '{mapping_basename}'",
            )

        # 2. Always-forbidden explicit skill/mapping identifiers in any field
        for forbidden in ALWAYS_FORBIDDEN_TOKENS:
            if _token_pattern(forbidden).search(text):
                _add_violation(
                    forbidden,
                    field_path,
                    f"BLIND_INTEGRITY_VIOLATION: comparator field '{field_path}' contains forbidden blind-leak token '{forbidden}'",
                )

        # 3. Real configuration names from mapping (both standard and custom)
        prose_matched_generic: list[str] = []
        for cfg in config_tokens:
            if len(cfg) < 2:
                continue
            pat = _token_pattern(cfg)
            if not pat.search(text):
                continue
            if is_prose_field and _is_generic_english_role_word(cfg):
                if _prose_attribution_detected(text, cfg):
                    _add_violation(
                        cfg,
                        field_path,
                        f"BLIND_INTEGRITY_VIOLATION: comparator prose field '{field_path}' attributes identity using config name '{cfg}'",
                    )
                else:
                    prose_matched_generic.append(cfg)
            else:
                _add_violation(
                    cfg,
                    field_path,
                    f"BLIND_INTEGRITY_VIOLATION: comparator field '{field_path}' leaks configuration identity '{cfg}'",
                )

        # If BOTH generic role names (e.g. 'candidate' AND 'baseline') appear in the same prose field, flag it
        if len(set(t.lower() for t in prose_matched_generic)) >= 2:
            _add_violation(
                ",".join(sorted(set(prose_matched_generic))),
                field_path,
                f"BLIND_INTEGRITY_VIOLATION: comparator field '{field_path}' mentions both mapped configuration names {sorted(set(prose_matched_generic))}",
            )

        # 4. In non-prose fields (inputs, paths, logs, metadata, context), also block generic role hints
        if not is_prose_field:
            for hint in ROLE_HINT_TOKENS:
                if _token_pattern(hint).search(text):
                    _add_violation(
                        hint,
                        field_path,
                        f"BLIND_INTEGRITY_VIOLATION: comparator non-prose field '{field_path}' contains role-identity token '{hint}'",
                    )

    return errors


def _extract_side_expectations(
    comparison: dict,
    label: str,
) -> tuple[list[dict] | None, list[dict] | None, dict | None]:
    """Return (criterion_results, expectation_details, summary_counts) or (None, None, None) if absent."""
    crit_block = comparison.get("criterion_results")
    if isinstance(crit_block, dict) and isinstance(crit_block.get(label), list):
        return crit_block[label], None, None

    exp_block = comparison.get("expectation_results")
    if not isinstance(exp_block, dict) or not isinstance(exp_block.get(label), dict):
        return None, None, None

    side = exp_block[label]
    details = side.get("details") if isinstance(side.get("details"), list) else []
    passed = _finite_number(side.get("passed"))
    total = _finite_number(side.get("total"))
    pass_rate = _finite_number(side.get("pass_rate"))
    summary = {
        "passed": int(passed)
        if passed is not None and passed.is_integer() and passed >= 0
        else None,
        "total": int(total)
        if total is not None and total.is_integer() and total > 0
        else None,
        "pass_rate": pass_rate
        if pass_rate is not None and 0.0 <= pass_rate <= 1.0
        else None,
    }
    return None, details, summary


def adapt_comparator_pair(
    comparison_path: Path,
    mapping_path: Path,
) -> tuple[dict | None, list[str]]:
    """Unblind a single comparison.json using blind_mapping.json into a Canonical Evaluation Record."""
    errors: list[str] = []
    mapping_doc, map_err = _read_json(mapping_path)
    if map_err or mapping_doc is None:
        return None, [f"MISSING_OR_INVALID_MAPPING: {map_err}"]

    comp_doc, comp_err = _read_json(comparison_path)
    if comp_err or comp_doc is None:
        return None, [f"MISSING_OR_INVALID_COMPARISON: {comp_err}"]

    comparison_sha256 = _sha256_file(comparison_path)
    mapping_sha256 = _sha256_file(mapping_path)

    # Optional orchestrator-recorded hash pin for comparison.json
    pinned_comp_sha = mapping_doc.get("comparison_sha256")
    if pinned_comp_sha is not None:
        if (
            not isinstance(pinned_comp_sha, str)
            or pinned_comp_sha.strip().lower() != comparison_sha256
        ):
            errors.append(
                f"BLIND_INTEGRITY_VIOLATION: comparison.json SHA-256 mismatch against blind_mapping.json "
                f"(expected {pinned_comp_sha!r}, actual {comparison_sha256!r})"
            )

    # Verify mapping_doc['comparator_file'] matches the actual comparison_path
    declared_comp = mapping_doc.get("comparator_file")
    if isinstance(declared_comp, str) and declared_comp.strip():
        dec_p = Path(declared_comp.strip())
        if dec_p.is_absolute():
            expected_paths = [dec_p.resolve()]
        else:
            expected_paths = [
                (mapping_path.parent / dec_p).resolve(),
                (mapping_path.parent.parent / dec_p).resolve(),
            ]
        actual_comp_resolved = comparison_path.resolve()
        if actual_comp_resolved not in expected_paths:
            errors.append(
                f"MAPPING_FILE_MISMATCH: blind_mapping.json declares comparator_file={declared_comp!r}, "
                f"which does not match actual comparison file '{comparison_path.name}'"
            )

    eval_id = mapping_doc.get("eval_id")
    run_number = mapping_doc.get("run_number")
    if (
        "eval_id" in comp_doc
        and comp_doc["eval_id"] is not None
        and str(comp_doc["eval_id"]) != str(eval_id)
    ):
        errors.append(
            f"MAPPING_FILE_MISMATCH: comparison.json eval_id ({comp_doc['eval_id']!r}) != blind_mapping.json eval_id ({eval_id!r})"
        )
    if (
        "run_number" in comp_doc
        and comp_doc["run_number"] is not None
        and comp_doc["run_number"] != run_number
    ):
        errors.append(
            f"MAPPING_FILE_MISMATCH: comparison.json run_number ({comp_doc['run_number']!r}) != blind_mapping.json run_number ({run_number!r})"
        )
    if isinstance(eval_id, bool) or not isinstance(eval_id, (str, int)):
        errors.append("Invalid or missing eval_id in blind_mapping.json")
    if (
        isinstance(run_number, bool)
        or not isinstance(run_number, int)
        or run_number < 1
    ):
        errors.append(
            "Invalid or missing positive integer run_number in blind_mapping.json"
        )

    mapping = mapping_doc.get("mapping")
    if (
        not isinstance(mapping, dict)
        or not isinstance(mapping.get("A"), str)
        or not isinstance(mapping.get("B"), str)
    ):
        errors.append("blind_mapping.json must contain mapping.A and mapping.B strings")
        return None, errors
    if set(mapping.keys()) != {"A", "B"}:
        errors.append(
            f"blind_mapping.json mapping must contain exact keys {{'A', 'B'}}, got {sorted(mapping.keys())}"
        )
    cfg_a, cfg_b = mapping["A"].strip(), mapping["B"].strip()
    if not cfg_a or not cfg_b or cfg_a == cfg_b:
        errors.append(
            "mapping.A and mapping.B must be distinct non-empty configuration names"
        )
    elif cfg_a.lower() == cfg_b.lower():
        errors.append(
            f"mapping.A ('{cfg_a}') and mapping.B ('{cfg_b}') differ only by case; ambiguous identity"
        )

    blind_integrity = mapping_doc.get("blind_integrity")
    if not isinstance(blind_integrity, dict):
        errors.append(
            "BLIND_INTEGRITY_VIOLATION: missing blind_integrity object in blind_mapping.json"
        )
    else:
        errors.extend(
            _check_blind_leak(
                comp_doc,
                {"A": cfg_a, "B": cfg_b},
                blind_integrity,
                mapping_path=mapping_path,
            )
        )

    winner = comp_doc.get("winner")
    if winner not in ("A", "B", "TIE"):
        errors.append(
            f"Invalid winner '{winner}' in {comparison_path}; expected 'A', 'B', or 'TIE'"
        )

    rubric = comp_doc.get("rubric")
    if (
        not isinstance(rubric, dict)
        or not isinstance(rubric.get("A"), dict)
        or not isinstance(rubric.get("B"), dict)
    ):
        errors.append(f"Missing rubric.A or rubric.B in {comparison_path}")
        return None, errors

    score_a = _finite_number(rubric["A"].get("overall_score"))
    score_b = _finite_number(rubric["B"].get("overall_score"))
    if score_a is None or not (0.0 <= score_a <= 10.0):
        errors.append(f"Invalid rubric.A.overall_score in {comparison_path}")
    if score_b is None or not (0.0 <= score_b <= 10.0):
        errors.append(f"Invalid rubric.B.overall_score in {comparison_path}")

    # Pair completeness for optional criterion_results / expectation_results
    if "criterion_results" in comp_doc and comp_doc["criterion_results"] is not None:
        cb = comp_doc["criterion_results"]
        if not (
            isinstance(cb, dict)
            and isinstance(cb.get("A"), list)
            and isinstance(cb.get("B"), list)
            and cb["A"]
            and cb["B"]
        ):
            errors.append(
                f"INCOMPLETE_PAIR: criterion_results in {comparison_path} must include non-empty lists for both 'A' and 'B'"
            )

    if (
        "expectation_results" in comp_doc
        and comp_doc["expectation_results"] is not None
    ):
        eb = comp_doc["expectation_results"]
        if not (
            isinstance(eb, dict)
            and isinstance(eb.get("A"), dict)
            and isinstance(eb.get("B"), dict)
        ):
            errors.append(
                f"INCOMPLETE_PAIR: expectation_results in {comparison_path} must include objects for both 'A' and 'B'"
            )

    if errors:
        return None, errors

    crit_a, exp_a, sum_a = _extract_side_expectations(comp_doc, "A")
    crit_b, exp_b, sum_b = _extract_side_expectations(comp_doc, "B")
    has_expectations = any(x is not None for x in (crit_a, crit_b, exp_a, exp_b))

    evidence_source = (
        "blind_comparator_with_expectations"
        if has_expectations
        else "blind_comparator_subjective_only"
    )

    winner_config = None if winner == "TIE" else mapping[winner]
    meta = (
        mapping_doc.get("metadata")
        if isinstance(mapping_doc.get("metadata"), dict)
        else {}
    )
    metrics_by_cfg = (
        mapping_doc.get("metrics")
        if isinstance(mapping_doc.get("metrics"), dict)
        else {}
    )

    configurations: dict[str, dict] = {}
    for label, cfg_name, side_crit, side_exp, side_sum in (
        ("A", cfg_a, crit_a, exp_a, sum_a),
        ("B", cfg_b, crit_b, exp_b, sum_b),
    ):
        side_rubric = rubric[label]
        raw_side_metrics = (
            metrics_by_cfg.get(cfg_name) if isinstance(metrics_by_cfg, dict) else None
        )
        side_metrics: dict[str, Any] = (
            raw_side_metrics if isinstance(raw_side_metrics, dict) else {}
        )
        entry: dict[str, Any] = {
            "blind_label": label,
            "rubric": {
                "content_score": _finite_number(side_rubric.get("content_score")),
                "structure_score": _finite_number(side_rubric.get("structure_score")),
                "overall_score": _finite_number(side_rubric.get("overall_score")),
            },
            "metrics": {
                "time_seconds": _finite_number(side_metrics.get("time_seconds")),
                "tokens": _finite_number(side_metrics.get("tokens")),
                "output_chars": _finite_number(side_metrics.get("output_chars")),
                "tool_calls": _finite_number(side_metrics.get("tool_calls")),
                "errors": _finite_number(side_metrics.get("errors")),
            },
            # Never fabricate pass_rate for rubric-only comparisons
            "pass_rate": None,
            "passed": None,
            "failed": None,
            "total": None,
            "criterion_results": side_crit,
            "expectations": side_exp,
        }
        if has_expectations and side_sum is not None:
            passed_n = side_sum["passed"]
            total_n = side_sum["total"]
            if passed_n is not None and total_n is not None and passed_n <= total_n:
                entry["passed"] = passed_n
                entry["failed"] = total_n - passed_n
                entry["total"] = total_n
                entry["pass_rate"] = round(passed_n / total_n, 4)
        configurations[cfg_name] = entry

    now_utc = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    meta_dict: dict[str, Any] = meta if isinstance(meta, dict) else {}
    record = {
        "record_type": "comparator_pair",
        "evidence_source": evidence_source,
        "eval_id": eval_id,
        "run_number": run_number,
        "source_file": str(comparison_path),
        "mapping_file": str(mapping_path),
        "blind_integrity_valid": True,
        "integrity_proof": {
            "algorithm": "sha256",
            "comparison_sha256": comparison_sha256,
            "mapping_sha256": mapping_sha256,
            "verified_at": now_utc,
            "verifier": "adapt_comparator.py",
        },
        "mapping": {"A": cfg_a, "B": cfg_b},
        "winner_label": winner,
        "winner_configuration": winner_config,
        "reasoning": comp_doc.get("reasoning", ""),
        "rubric_scores": {
            cfg_a: configurations[cfg_a]["rubric"]["overall_score"],
            cfg_b: configurations[cfg_b]["rubric"]["overall_score"],
        },
        "configurations": configurations,
        "evaluator_metadata": {
            "comparator_model": meta_dict.get("comparator_model"),
            "executor_model": meta_dict.get("executor_model"),
            "blinded_at": meta_dict.get("blinded_at"),
            "unblinded_at": meta_dict.get("unblinded_at") or now_utc,
        },
    }
    return record, []


def _resolve_linked_path(
    raw_path: Any, record_path: Path | None, base_dir: Path | None
) -> Path | None:
    if not isinstance(raw_path, str) or not raw_path.strip():
        return None
    p = Path(raw_path.strip())
    if p.is_absolute():
        return p
    candidates: list[Path] = []
    if record_path is not None:
        candidates.extend([record_path.parent / p, record_path.parent.parent / p])
    if base_dir is not None:
        candidates.append(base_dir / p)
    candidates.append(p)
    for c in candidates:
        if c.exists():
            return c
    return candidates[0]


def verify_canonical_record(
    record: dict,
    record_path: Path | None = None,
    base_dir: Path | None = None,
) -> tuple[dict | None, list[str]]:
    """Independently re-verify a pre-generated comparator_pair Canonical Record against its raw sources.

    Never trusts `blind_integrity_valid: true` alone. Requires:
    - Existing source_file (comparison.json) and mapping_file (blind_mapping.json)
    - Matching SHA-256 digests in integrity_proof
    - Full re-execution of adapt_comparator_pair() matching all semantic fields
    """
    label = str(record_path) if record_path else "<canonical_record>"
    if record.get("blind_integrity_valid") is not True:
        return None, [
            f"BLIND_INTEGRITY_VIOLATION in canonical record {label}: blind_integrity_valid is not true"
        ]

    source_path = _resolve_linked_path(record.get("source_file"), record_path, base_dir)
    mapping_path = _resolve_linked_path(
        record.get("mapping_file"), record_path, base_dir
    )
    if source_path is None or not source_path.is_file():
        return None, [
            f"UNVERIFIABLE_CANONICAL_RECORD ({label}): source_file missing or not found ({record.get('source_file')!r})"
        ]
    if mapping_path is None or not mapping_path.is_file():
        return None, [
            f"UNVERIFIABLE_CANONICAL_RECORD ({label}): mapping_file missing or not found ({record.get('mapping_file')!r})"
        ]

    proof = record.get("integrity_proof")
    if not isinstance(proof, dict):
        return None, [
            f"UNVERIFIABLE_CANONICAL_RECORD ({label}): missing integrity_proof (SHA-256 source/mapping digests required)"
        ]

    actual_comp_sha = _sha256_file(source_path)
    actual_map_sha = _sha256_file(mapping_path)
    if proof.get("comparison_sha256") != actual_comp_sha:
        return None, [
            f"CANONICAL_RECORD_TAMPERED ({label}): source comparison.json SHA-256 does not match integrity_proof"
        ]
    if proof.get("mapping_sha256") != actual_map_sha:
        return None, [
            f"CANONICAL_RECORD_TAMPERED ({label}): blind_mapping.json SHA-256 does not match integrity_proof"
        ]

    fresh, errs = adapt_comparator_pair(source_path, mapping_path)
    if errs or fresh is None:
        return None, [
            f"CANONICAL_RECORD_REVERIFICATION_FAILED ({label}): {e}" for e in errs
        ]

    # Compare every semantic field between stored canonical record and freshly unblinded record
    semantic_keys = (
        "record_type",
        "evidence_source",
        "eval_id",
        "run_number",
        "mapping",
        "winner_label",
        "winner_configuration",
        "rubric_scores",
    )
    mismatches: list[str] = []
    for k in semantic_keys:
        if record.get(k) != fresh.get(k):
            mismatches.append(
                f"field '{k}' mismatch (record={record.get(k)!r} vs fresh={fresh.get(k)!r})"
            )

    rec_cfgs = record.get("configurations")
    fresh_cfgs = fresh.get("configurations")
    if (
        not isinstance(rec_cfgs, dict)
        or not isinstance(fresh_cfgs, dict)
        or set(rec_cfgs.keys()) != set(fresh_cfgs.keys())
    ):
        mismatches.append(
            "configurations keys mismatch between canonical record and raw sources"
        )
    else:
        for cfg_name, f_entry in fresh_cfgs.items():
            r_entry = rec_cfgs.get(cfg_name)
            if not isinstance(r_entry, dict):
                mismatches.append(f"configuration '{cfg_name}' is not an object")
                continue
            for sub_k in (
                "blind_label",
                "rubric",
                "pass_rate",
                "passed",
                "failed",
                "total",
                "criterion_results",
            ):
                if r_entry.get(sub_k) != f_entry.get(sub_k):
                    mismatches.append(f"configurations.{cfg_name}.{sub_k} mismatch")

    if mismatches:
        return None, [f"CANONICAL_RECORD_TAMPERED ({label}): " + "; ".join(mismatches)]

    return fresh, []


def _configure_stdio() -> None:
    for stream in (sys.stdout, sys.stderr):
        reconfigure = getattr(stream, "reconfigure", None)
        if callable(reconfigure):
            reconfigure(encoding="utf-8", errors="replace")


def main() -> int:
    _configure_stdio()
    parser = argparse.ArgumentParser(
        description="Unblind a raw Blind Comparator comparison.json using an external blind_mapping.json into a Canonical Evaluation Record."
    )
    parser.add_argument(
        "comparison_json",
        type=Path,
        help="Path to raw blind comparison.json (never modified)",
    )
    parser.add_argument(
        "blind_mapping_json",
        type=Path,
        help="Path to orchestrator-only blind_mapping.json",
    )
    parser.add_argument(
        "--output",
        "-o",
        type=Path,
        help="Output path for canonical record JSON (prints to stdout if omitted)",
    )
    args = parser.parse_args()

    record, errors = adapt_comparator_pair(
        args.comparison_json, args.blind_mapping_json
    )
    if errors or record is None:
        for err in errors:
            print(f"ERROR: {err}", file=sys.stderr)
        return 2

    payload = json.dumps(record, indent=2, ensure_ascii=False) + "\n"
    if args.output:
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(payload, encoding="utf-8")
        print(f"Generated canonical record: {args.output}")
    else:
        print(payload, end="")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
