#!/usr/bin/env python3
"""Contract, schema, weighted-criteria, blind-comparator, and quality-gate tests
adapted for the Antigravity-native eng-flow monorepo.
"""

from __future__ import annotations

import json
import math
import subprocess
import sys
from pathlib import Path
from typing import Any

import jsonschema  # type: ignore[import-untyped]
import pytest
from referencing import Registry, Resource

REPO_ROOT = Path(__file__).resolve().parent.parent
SKILL_ENG_SCRIPTS = REPO_ROOT / "modules/skill-engineering/scripts"
SCHEMAS_DIR = REPO_ROOT / "contracts/schemas"

if str(SKILL_ENG_SCRIPTS) not in sys.path:
    sys.path.insert(0, str(SKILL_ENG_SCRIPTS))

from adapt_comparator import (  # noqa: E402
    adapt_comparator_pair,
)
from aggregate_benchmark import (  # noqa: E402
    classify_bucket,
    generate_benchmark,
)
from check_dependencies import (  # noqa: E402
    _load_installed_from_dir,
    check_dependencies,
)
from evaluate_quality_gates import (  # noqa: E402
    evaluate_gates,
)
from validate_skill import validate_skill_dir  # noqa: E402


def _build_schema_registry() -> Registry[Any]:
    reg: Registry[Any] = Registry()
    for sp in sorted(SCHEMAS_DIR.glob("*.schema.json")):
        obj = json.loads(sp.read_text(encoding="utf-8"))
        reg = reg.with_resource(sp.name, Resource.from_contents(obj))
    return reg


def _validate_against(schema_name: str, instance: dict[str, Any]) -> None:
    schema_obj = json.loads((SCHEMAS_DIR / schema_name).read_text(encoding="utf-8"))
    validator = jsonschema.Draft202012Validator(
        schema_obj, registry=_build_schema_registry()
    )
    validator.validate(instance)


def _write_json(path: Path, obj: Any) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        json.dumps(obj, indent=2, ensure_ascii=False) + "\n", encoding="utf-8"
    )
    return path


def _make_structured_evals() -> dict[str, Any]:
    return {
        "skill_name": "demo-skill",
        "evals": [
            {
                "id": 1,
                "prompt": "Generate verified report",
                "criteria": [
                    {
                        "id": "crit-a",
                        "description": "Core output valid",
                        "weight": 2.0,
                        "core": True,
                        "critical": True,
                    },
                    {
                        "id": "crit-b",
                        "description": "Optional note included",
                        "weight": 1.0,
                        "core": False,
                        "critical": False,
                    },
                ],
            }
        ],
    }


def _make_grading(crit_a: str, crit_b: str, duration: float = 10.0) -> dict[str, Any]:
    return {
        "criterion_results": [
            {
                "criterion_id": "crit-a",
                "status": crit_a,
                "evidence": f"Observed {crit_a}",
            },
            {
                "criterion_id": "crit-b",
                "status": crit_b,
                "evidence": f"Observed {crit_b}",
            },
        ],
        "execution_metrics": {
            "total_tool_calls": 4,
            "output_chars": 500,
            "errors_encountered": 0,
        },
        "timing": {"total_duration_seconds": duration},
    }


def _make_good_review() -> dict[str, Any]:
    return {
        "skill_name": "demo-skill",
        "overall_score": 91.5,
        "critical_errors": 0,
        "gate_pass": True,
    }


def _make_good_trigger() -> dict[str, Any]:
    return {"tp": 9, "fn": 1, "tn": 10, "fp": 0}


# =====================================================================
# 1. Four-Bucket Classification Tests
# =====================================================================


@pytest.mark.parametrize(
    "baseline,with_skill,expected",
    [
        (0.90, 0.70, "D"),
        (0.90, 0.95, "C"),
        (0.70, 0.95, "A"),
        (0.70, 0.70, "B"),
        (0.80, 0.80, "C"),
        (0.79, 0.80, "A"),
        (0.80, 0.79, "D"),
        (0.79, 0.79, "B"),
    ],
)
def test_four_bucket_required_boundaries(
    baseline: float, with_skill: float, expected: str
) -> None:
    assert classify_bucket(baseline, with_skill) == expected


def test_four_bucket_exhaustive_exclusivity_and_invalid_inputs() -> None:
    valid_buckets = {"A", "B", "C", "D"}
    for b_int in range(0, 101):
        for w_int in range(0, 101):
            b, w = b_int / 100.0, w_int / 100.0
            res = classify_bucket(b, w)
            assert res in valid_buckets
            if w < b:
                assert res == "D"
            elif b >= 0.80:
                assert res == "C"
            elif w >= 0.80 and w > b:
                assert res == "A"
            else:
                assert res == "B"

    assert classify_bucket(None, 0.8) == "INSUFFICIENT_DATA"
    assert classify_bucket(0.8, None) == "INSUFFICIENT_DATA"
    assert classify_bucket(-0.1, 0.5) == "UNCLASSIFIED"
    assert classify_bucket(0.5, 1.2) == "UNCLASSIFIED"
    assert classify_bucket(float("nan"), 0.5) == "UNCLASSIFIED"
    assert classify_bucket(True, 0.5) == "UNCLASSIFIED"


# =====================================================================
# 2. Weighted Criteria & Hand-Computable Math Tests
# =====================================================================


def test_weighted_score_hand_computable_exact(tmp_path: Path) -> None:
    evals_path = _write_json(tmp_path / "evals.json", _make_structured_evals())
    for r in (1, 2, 3):
        _write_json(
            tmp_path / f"eval-1/with_skill/run-{r}/grading.json",
            _make_grading("PASS", "FAIL"),
        )
        _write_json(
            tmp_path / f"eval-1/without_skill/run-{r}/grading.json",
            _make_grading("FAIL", "PASS"),
        )

    bench = generate_benchmark(
        tmp_path,
        skill_name="demo-skill",
        executor_model="test-exec-v1",
        analyzer_model="test-judge-v1",
        evals_file=evals_path,
    )
    _validate_against("benchmark.schema.json", bench)
    assert bench["status"] == "COMPARABLE"
    assert bench["evidence_summary"]["criteria_mode"] == "STRUCTURED"
    ws = bench["criteria_analysis"]["weighted_score"]
    assert math.isclose(
        ws["by_configuration"]["with_skill"]["mean"], 2 / 3, rel_tol=1e-4
    )
    assert math.isclose(
        ws["by_configuration"]["without_skill"]["mean"], 1 / 3, rel_tol=1e-4
    )
    assert math.isclose(ws["paired_delta"], 1 / 3, rel_tol=1e-4)
    assert bench["criteria_analysis"]["core_acceptance"]["status"] == "PASS"
    assert (
        bench["criteria_analysis"]["critical_regression"]["status"] == "NO_REGRESSION"
    )


@pytest.mark.parametrize("bad_weight", [0, -1.5, "heavy", None, True])
def test_invalid_weights_rejected(tmp_path: Path, bad_weight: Any) -> None:
    evals = _make_structured_evals()
    evals["evals"][0]["criteria"][0]["weight"] = bad_weight
    evals_path = _write_json(tmp_path / "evals.json", evals)
    _write_json(
        tmp_path / "eval-1/with_skill/run-1/grading.json",
        _make_grading("PASS", "PASS"),
    )
    _write_json(
        tmp_path / "eval-1/without_skill/run-1/grading.json",
        _make_grading("FAIL", "FAIL"),
    )

    bench = generate_benchmark(tmp_path, evals_file=evals_path)
    assert bench["status"] == "INCONCLUSIVE"
    assert bench["criteria_analysis"]["criteria_mode"] == "INVALID"
    assert any("weight" in e for e in bench["notes"])


def test_duplicate_or_renamed_criterion_id_rejected(tmp_path: Path) -> None:
    evals = _make_structured_evals()
    evals["evals"][0]["criteria"].append(
        {
            "id": "crit-a",
            "description": "Duplicate ID",
            "weight": 1.0,
            "core": False,
            "critical": False,
        }
    )
    evals_path = _write_json(tmp_path / "evals.json", evals)
    _write_json(
        tmp_path / "eval-1/with_skill/run-1/grading.json",
        _make_grading("PASS", "PASS"),
    )
    bench = generate_benchmark(tmp_path, evals_file=evals_path)
    assert bench["status"] == "INCONCLUSIVE"
    assert any("duplicate criterion id" in e for e in bench["notes"])

    tmp2 = tmp_path / "renamed"
    evals2 = _write_json(tmp2 / "evals.json", _make_structured_evals())
    _write_json(
        tmp2 / "eval-1/with_skill/run-1/grading.json", _make_grading("PASS", "PASS")
    )
    bad_base = {
        "criterion_results": [
            {
                "criterion_id": "crit-a-RENAMED",
                "status": "FAIL",
                "evidence": "renamed",
            },
            {"criterion_id": "crit-b", "status": "FAIL", "evidence": "ok"},
        ]
    }
    _write_json(tmp2 / "eval-1/without_skill/run-1/grading.json", bad_base)
    bench2 = generate_benchmark(tmp2, evals_file=evals2)
    assert bench2["status"] == "INCONCLUSIVE"
    assert any("unknown criterion_id" in e for e in bench2["notes"])


def test_legacy_unweighted_data_not_fabricated(tmp_path: Path) -> None:
    legacy = {
        "expectations": [
            {"text": "Includes summary", "passed": True, "evidence": "ok"}
        ],
        "summary": {"passed": 1, "failed": 0, "total": 1, "pass_rate": 1.0},
    }
    for r in (1, 2, 3):
        _write_json(tmp_path / f"eval-1/with_skill/run-{r}/grading.json", legacy)
        _write_json(tmp_path / f"eval-1/without_skill/run-{r}/grading.json", legacy)
    bench = generate_benchmark(tmp_path)
    assert bench["evidence_summary"]["criteria_mode"] == "LEGACY_UNWEIGHTED"
    assert bench["criteria_analysis"]["weighted_score"]["paired_delta"] is None
    assert (
        bench["criteria_analysis"]["core_acceptance"]["status"] == "LEGACY_UNWEIGHTED"
    )
    gate = evaluate_gates(_make_good_review(), bench, _make_good_trigger())
    assert gate["status"] == "BLOCKED"
    assert gate["can_persist"] is False


# =====================================================================
# 3. Blind Comparator Adversarial Tests (all 10 scenarios)
# =====================================================================


def _write_comparator_pair(
    base_dir: Path,
    eval_id: int,
    run_num: int,
    winner: str,
    score_a: float,
    score_b: float,
    map_a: str = "with_skill",
    map_b: str = "without_skill",
    expectation_results: dict[str, Any] | None = None,
    criterion_results: dict[str, Any] | None = None,
    withheld: bool = True,
    leak_mapping_into_comp: bool = False,
) -> tuple[Path, Path]:
    comp: dict[str, Any] = {
        "winner": winner,
        "reasoning": f"Winner {winner}",
        "rubric": {
            "A": {
                "content_score": score_a / 2,
                "structure_score": score_a / 2,
                "overall_score": score_a,
            },
            "B": {
                "content_score": score_b / 2,
                "structure_score": score_b / 2,
                "overall_score": score_b,
            },
        },
    }
    if expectation_results is not None:
        comp["expectation_results"] = expectation_results
    if criterion_results is not None:
        comp["criterion_results"] = criterion_results
    if leak_mapping_into_comp:
        comp["mapping"] = {"A": map_a, "B": map_b}

    comp_path = _write_json(
        base_dir / f"eval-{eval_id}/comparisons/comparison-run-{run_num}.json", comp
    )
    mp_doc = {
        "eval_id": eval_id,
        "run_number": run_num,
        "mapping": {"A": map_a, "B": map_b},
        "comparator_file": f"comparisons/comparison-run-{run_num}.json",
        "blind_integrity": {
            "mapping_withheld_from_comparator": withheld,
            "leaked_config_tokens_detected": False,
        },
        "metadata": {"comparator_model": "judge-v1"},
    }
    mp_path = _write_json(
        base_dir / f"eval-{eval_id}/blind_mappings/run-{run_num}.json", mp_doc
    )
    return comp_path, mp_path


def test_comparator_all_10_adversarial_scenarios(tmp_path: Path) -> None:
    d1 = tmp_path / "rubric_only"
    cp1, _ = _write_comparator_pair(
        d1, 1, 1, "A", 9.0, 5.0, "with_skill", "without_skill"
    )
    orig_bytes = cp1.read_bytes()
    _write_comparator_pair(d1, 1, 2, "B", 4.0, 8.0, "without_skill", "with_skill")
    _write_comparator_pair(d1, 1, 3, "TIE", 6.0, 6.0, "with_skill", "without_skill")
    _write_comparator_pair(d1, 2, 1, "A", 2.0, 1.0, "with_skill", "without_skill")

    bench = generate_benchmark(d1, skill_name="comp-skill")
    _validate_against("benchmark.schema.json", bench)
    assert cp1.read_bytes() == orig_bytes, "Raw comparison.json must never be modified"
    assert bench["status"] == "COMPARABLE"
    assert bench["runs"] == [], (
        "Rubric-only comparator must NOT fabricate pass_rate runs"
    )
    bc = bench["blind_comparator"]
    assert bc["evidence_type"] == "SUBJECTIVE_BLIND_COMPARATOR"
    assert bc["wins_by_configuration"]["with_skill"] == 3
    assert bc["wins_by_configuration"]["without_skill"] == 0
    assert bc["ties"] == 1
    assert bc["paired_comparisons"] == 4
    gate = evaluate_gates(_make_good_review(), bench, _make_good_trigger())
    assert gate["status"] == "BLOCKED"
    assert gate["can_persist"] is False

    # (6) Comparator WITH structured criteria, one item NOT_MEASURED
    d6 = tmp_path / "comp_partial_criteria"
    evals_p = _write_json(d6 / "evals.json", _make_structured_evals())
    _write_comparator_pair(
        d6,
        1,
        1,
        "A",
        8.5,
        4.5,
        "with_skill",
        "without_skill",
        criterion_results={
            "A": [
                {"criterion_id": "crit-a", "status": "PASS", "evidence": "ok"},
                {"criterion_id": "crit-b", "status": "NOT_MEASURED", "evidence": ""},
            ],
            "B": [
                {"criterion_id": "crit-a", "status": "FAIL", "evidence": "no"},
                {"criterion_id": "crit-b", "status": "PASS", "evidence": "ok"},
            ],
        },
    )
    b6 = generate_benchmark(d6, evals_file=evals_p)
    assert (
        b6["criteria_analysis"]["weighted_score"]["by_configuration"]["with_skill"][
            "mean"
        ]
        is None
    )
    assert (
        b6["criteria_analysis"]["weighted_score"][
            "measurement_coverage_by_configuration"
        ]["with_skill"]
        == 0.5
    )

    # (7) Corrupted Comparator JSON
    d7 = tmp_path / "corrupt"
    cp7, mp7 = _write_comparator_pair(d7, 1, 1, "A", 8.0, 4.0)
    cp7.write_text("{corrupt json", encoding="utf-8")
    rec7, errs7 = adapt_comparator_pair(cp7, mp7)
    assert rec7 is None and any("Invalid JSON" in e for e in errs7)
    assert generate_benchmark(d7)["status"] == "INCONCLUSIVE"

    # (8) Missing blind_mapping.json
    d8 = tmp_path / "missing_map"
    _write_json(
        d8 / "eval-1/comparisons/comparison-run-1.json",
        {
            "winner": "A",
            "reasoning": "x",
            "rubric": {"A": {"overall_score": 8}, "B": {"overall_score": 4}},
        },
    )
    b8 = generate_benchmark(d8)
    assert b8["status"] == "INCONCLUSIVE"
    assert any("MISSING_BLIND_MAPPING" in n for n in b8["notes"])

    # (9) A/B mapping leaked into comparison.json
    d9 = tmp_path / "leak"
    cp9, mp9 = _write_comparator_pair(
        d9, 1, 1, "A", 8.0, 4.0, leak_mapping_into_comp=True
    )
    rec9, errs9 = adapt_comparator_pair(cp9, mp9)
    assert rec9 is None and any("BLIND_INTEGRITY_VIOLATION" in e for e in errs9)
    assert generate_benchmark(d9)["status"] == "INCONCLUSIVE"

    # (10) Duplicate keys
    d10 = tmp_path / "dupes_and_3cfg"
    _write_comparator_pair(d10, 1, 1, "A", 8.0, 4.0, "with_skill", "without_skill")
    _write_json(
        d10 / "eval-1/blind_mappings/run-1-dup.json",
        {
            "eval_id": 1,
            "run_number": 1,
            "mapping": {"A": "with_skill", "B": "without_skill"},
            "comparator_file": "comparisons/comparison-run-1-dup.json",
            "blind_integrity": {"mapping_withheld_from_comparator": True},
        },
    )
    _write_json(
        d10 / "eval-1/comparisons/comparison-run-1-dup.json",
        {
            "winner": "A",
            "reasoning": "dup",
            "rubric": {"A": {"overall_score": 8.0}, "B": {"overall_score": 4.0}},
        },
    )
    b10 = generate_benchmark(d10)
    assert b10["status"] == "INCONCLUSIVE"
    assert any("Duplicate comparator" in n for n in b10["notes"])

    # No double-counting when both Grader and Comparator exist
    d_both = tmp_path / "both_channels"
    ev_both = _write_json(d_both / "evals.json", _make_structured_evals())
    for r in (1, 2, 3):
        _write_json(
            d_both / f"eval-1/with_skill/run-{r}/grading.json",
            _make_grading("PASS", "PASS"),
        )
        _write_json(
            d_both / f"eval-1/without_skill/run-{r}/grading.json",
            _make_grading("FAIL", "FAIL"),
        )
        _write_comparator_pair(
            d_both,
            1,
            r,
            "A",
            9.0,
            4.0,
            "with_skill",
            "without_skill",
            criterion_results={
                "A": [
                    {"criterion_id": "crit-a", "status": "PASS", "evidence": "ok"},
                    {"criterion_id": "crit-b", "status": "PASS", "evidence": "ok"},
                ],
                "B": [
                    {"criterion_id": "crit-a", "status": "FAIL", "evidence": "no"},
                    {"criterion_id": "crit-b", "status": "FAIL", "evidence": "no"},
                ],
            },
        )
    b_both = generate_benchmark(d_both, evals_file=ev_both)
    assert b_both["metadata"]["run_counts_by_configuration"] == {
        "with_skill": 3,
        "without_skill": 3,
    }
    assert b_both["blind_comparator"]["paired_comparisons"] == 3


# =====================================================================
# 4. Quality Gates Adversarial Tests & Mock Persistence Guard
# =====================================================================


def _make_passing_benchmark(
    tmp_path: Path,
    repeats: int = 3,
    cand_a: str = "PASS",
    cand_b: str = "PASS",
    base_a: str = "FAIL",
    base_b: str = "FAIL",
) -> dict[str, Any]:
    evals_p = _write_json(tmp_path / "evals.json", _make_structured_evals())
    for r in range(1, repeats + 1):
        _write_json(
            tmp_path / f"eval-1/with_skill/run-{r}/grading.json",
            _make_grading(cand_a, cand_b),
        )
        _write_json(
            tmp_path / f"eval-1/without_skill/run-{r}/grading.json",
            _make_grading(base_a, base_b),
        )
    return generate_benchmark(tmp_path, skill_name="demo-skill", evals_file=evals_p)


def test_quality_gates_happy_path_and_all_9_adversarial_cases(tmp_path: Path) -> None:
    persisted_calls: list[str] = []

    def mock_persist(gate_report: dict[str, Any]) -> bool:
        if gate_report["can_persist"]:
            persisted_calls.append("persist_skill")
            return True
        return False

    good_bench = _make_passing_benchmark(tmp_path / "good")
    rep = evaluate_gates(_make_good_review(), good_bench, _make_good_trigger())
    _validate_against("quality-gates.schema.json", rep)
    assert rep["status"] == "PASS" and rep["can_persist"] is True
    assert mock_persist(rep) is True and len(persisted_calls) == 1

    # 1. Review < 85 -> FAIL
    r_low = evaluate_gates(
        {"skill_name": "demo-skill", "overall_score": 84.9, "critical_errors": 0},
        good_bench,
        _make_good_trigger(),
    )
    assert r_low["status"] == "FAIL" and r_low["can_persist"] is False
    assert mock_persist(r_low) is False

    # 2. Validator critical error > 0 -> FAIL
    r_err = evaluate_gates(
        {"skill_name": "demo-skill", "overall_score": 95.0, "critical_errors": 1},
        good_bench,
        _make_good_trigger(),
    )
    assert r_err["status"] == "FAIL" and r_err["can_persist"] is False

    # 3. Core acceptance < 100% -> FAIL
    b_core_fail = _make_passing_benchmark(
        tmp_path / "core_fail",
        cand_a="FAIL",
        cand_b="PASS",
        base_a="FAIL",
        base_b="FAIL",
    )
    r_core = evaluate_gates(_make_good_review(), b_core_fail, _make_good_trigger())
    assert (
        r_core["status"] == "FAIL"
        and "core_acceptance" in r_core["failed_gates"]
        and r_core["can_persist"] is False
    )

    # 4. Critical regression -> FAIL
    b_reg = _make_passing_benchmark(
        tmp_path / "crit_reg",
        cand_a="FAIL",
        cand_b="PASS",
        base_a="PASS",
        base_b="FAIL",
    )
    r_reg = evaluate_gates(_make_good_review(), b_reg, _make_good_trigger())
    assert (
        r_reg["status"] == "FAIL"
        and "critical_regression" in r_reg["failed_gates"]
        and r_reg["can_persist"] is False
    )

    # 5. Weighted score no uplift (delta == 0) -> FAIL
    b_flat = _make_passing_benchmark(
        tmp_path / "flat", cand_a="PASS", cand_b="PASS", base_a="PASS", base_b="PASS"
    )
    r_flat = evaluate_gates(_make_good_review(), b_flat, _make_good_trigger())
    assert (
        r_flat["status"] == "FAIL"
        and "weighted_uplift" in r_flat["failed_gates"]
        and r_flat["can_persist"] is False
    )

    # 6. Key data NOT_MEASURED -> BLOCKED
    b_unm = _make_passing_benchmark(
        tmp_path / "unmeasured",
        cand_a="PASS",
        cand_b="NOT_MEASURED",
        base_a="FAIL",
        base_b="FAIL",
    )
    r_unm = evaluate_gates(_make_good_review(), b_unm, _make_good_trigger())
    assert r_unm["status"] == "BLOCKED" and r_unm["can_persist"] is False

    # 7. Repeats < 3 -> BLOCKED
    b_rep2 = _make_passing_benchmark(tmp_path / "rep2", repeats=2)
    r_rep2 = evaluate_gates(_make_good_review(), b_rep2, _make_good_trigger())
    assert r_rep2["status"] == "BLOCKED" and r_rep2["can_persist"] is False

    # 8. Natural trigger < 90% without approved exception -> FAIL
    r_trig_fail = evaluate_gates(
        _make_good_review(), good_bench, {"tp": 8, "fn": 2, "tn": 10, "fp": 0}
    )
    assert (
        r_trig_fail["status"] == "FAIL"
        and "natural_trigger" in r_trig_fail["failed_gates"]
        and r_trig_fail["can_persist"] is False
    )

    # 9a. Natural trigger < 90% with valid user-approved low-impact exception -> PASS
    trig_exc = {
        "tp": 8,
        "fn": 2,
        "tn": 10,
        "fp": 0,
        "exception": {
            "user_approved": True,
            "high_impact_unresolved": False,
            "impact_assessment": "2 edge-case phrasings missed; low impact; user explicitly approved.",
            "targeted_fix_applied": True,
        },
    }
    r_trig_exc = evaluate_gates(_make_good_review(), good_bench, trig_exc)
    assert r_trig_exc["status"] == "PASS" and r_trig_exc["can_persist"] is True
    assert r_trig_exc["natural_trigger_exception"]["approved"] is True

    # 9b. Unresolved high-impact trigger failure STILL FAILS even if user_approved=True
    trig_high = {
        "tp": 5,
        "fn": 5,
        "tn": 10,
        "fp": 0,
        "exception": {
            "user_approved": True,
            "high_impact_unresolved": True,
            "impact_assessment": "Core prompts fail to trigger",
        },
    }
    r_trig_high = evaluate_gates(_make_good_review(), good_bench, trig_high)
    assert r_trig_high["status"] == "FAIL" and r_trig_high["can_persist"] is False

    assert len(persisted_calls) == 1


# =====================================================================
# 5. Metadata Placeholders
# =====================================================================


def test_no_fake_metadata_placeholders(tmp_path: Path) -> None:
    _make_passing_benchmark(tmp_path)
    bench_no_meta = generate_benchmark(tmp_path, evals_file=tmp_path / "evals.json")
    _validate_against("benchmark.schema.json", bench_no_meta)
    for k in ("skill_name", "skill_path", "executor_model", "analyzer_model"):
        assert bench_no_meta["metadata"][k] is None
    serialized = json.dumps(bench_no_meta)
    for bad in ("<model-name>", "<skill-name>", "<path/to/skill>"):
        assert bad not in serialized


# =====================================================================
# 6. JSON Schema Validation & $schema Resolution
# =====================================================================


def test_all_schemas_valid_and_dollar_schema_paths_resolve() -> None:
    schema_files = sorted(SCHEMAS_DIR.glob("*.schema.json"))
    # 10 skill-engineering schemas + 2 native workflow orchestrator schemas
    assert len(schema_files) == 12
    registry = _build_schema_registry()
    for sp in schema_files:
        schema_obj = json.loads(sp.read_text(encoding="utf-8"))
        jsonschema.Draft202012Validator.check_schema(schema_obj)

    json_files = [
        REPO_ROOT
        / "modules/skill-engineering/skills/skill-optimizer/references/config.json",
        REPO_ROOT
        / "modules/skill-engineering/skills/skill-optimizer/references/rubrics/description.json",
        REPO_ROOT
        / "modules/skill-engineering/skills/skill-optimizer/references/rubrics/content.json",
    ]
    for jf in json_files:
        doc = json.loads(jf.read_text(encoding="utf-8"))
        ref = doc["$schema"]
        resolved = (jf.parent / ref).resolve()
        assert resolved.is_file(), f"Broken $schema path in {jf}: {ref}"
        schema_obj = json.loads(resolved.read_text(encoding="utf-8"))
        jsonschema.Draft202012Validator(schema_obj, registry=registry).validate(doc)

    with pytest.raises(jsonschema.ValidationError):
        _validate_against(
            "criterion.schema.json",
            {
                "id": "c1",
                "description": "x",
                "weight": 0,
                "core": True,
                "critical": False,
            },
        )
    with pytest.raises(jsonschema.ValidationError):
        _validate_against(
            "comparison.schema.json",
            {
                "winner": "A",
                "reasoning": "x",
                "rubric": {"A": {"overall_score": 8}, "B": {"overall_score": 4}},
                "mapping": {"A": "with_skill", "B": "without_skill"},
            },
        )


# =====================================================================
# 7. Tracker Routing Consistency
# =====================================================================


def test_tracker_routing_consistency_across_four_skills() -> None:
    policy = (
        REPO_ROOT
        / "modules/workflow-core/skills/eng-flow/references/TRACKER-ROUTING.md"
    ).read_text(encoding="utf-8")
    assert "local-markdown" in policy
    assert "MCP availability is NOT configuration" in policy
    assert "No silent failover" in policy

    for rel in (
        "modules/workflow-core/skills/wayfinder/SKILL.md",
        "modules/workflow-core/skills/to-spec/SKILL.md",
        "modules/workflow-core/skills/to-tickets/SKILL.md",
        "modules/build-and-verify/skills/implement-spec/SKILL.md",
    ):
        text = (REPO_ROOT / rel).read_text(encoding="utf-8")
        assert "TRACKER-ROUTING.md" in text, f"{rel} missing TRACKER-ROUTING.md"
        assert "local-markdown" in text, f"{rel} missing local-markdown default"
        assert "fall back automatically to GitHub MCP" not in text
        assert "silently switching" in text, f"{rel} missing no-silent-failover rule"

    def resolve_tracker(
        repo_cfg: str | None,
        user_spec: str | None,
        existing_proj: str | None,
        github_mcp_avail: bool,
        tracker_down: bool,
    ) -> str:
        _ = github_mcp_avail
        chosen = repo_cfg or existing_proj or user_spec or "local-markdown"
        if tracker_down and chosen != "local-markdown":
            return f"BLOCKED:{chosen}"
        return chosen

    assert resolve_tracker("github", None, None, True, False) == "github"
    assert resolve_tracker("linear", None, None, True, False) == "linear"
    assert resolve_tracker(None, None, None, False, False) == "local-markdown"
    assert resolve_tracker(None, None, None, True, False) == "local-markdown"
    assert resolve_tracker(None, "github", None, True, False) == "github"
    assert resolve_tracker("github", None, "github", True, True) == "BLOCKED:github"


# =====================================================================
# 8. External Dependencies & Bundle Hygiene
# =====================================================================


def test_external_dependencies_checker() -> None:
    manifest = REPO_ROOT / "contracts/external-dependencies.json"
    r_none = check_dependencies(manifest, installed_skills=set())
    assert r_none["overall_status"] == "BLOCKED_FEATURES_PRESENT"
    statuses = {d["name"]: d["status"] for d in r_none["dependencies"]}
    assert statuses["research"] == "MISSING_REQUIRED"
    assert statuses["setup-matt-pocock-skills"] == "MISSING_OPTIONAL"
    assert statuses["grill-me"] == "MISSING_OPTIONAL"

    r_ok = check_dependencies(manifest, installed_skills={"research"})
    assert r_ok["overall_status"] == "READY"
    assert {d["name"]: d["status"] for d in r_ok["dependencies"]}[
        "research"
    ] == "AVAILABLE"

    r_nc = check_dependencies(manifest, installed_skills=None)
    assert r_nc["overall_status"] == "NOT_CHECKED"

    # Scanning this repo's modules/ directory satisfies all declared dependencies -> READY
    installed_in_repo = _load_installed_from_dir(REPO_ROOT / "modules")
    r_repo = check_dependencies(manifest, installed_skills=installed_in_repo)
    assert r_repo["overall_status"] == "READY"


def test_bundle_invariants_46_skills_valid_and_no_web_legacy_tokens() -> None:
    skill_mds = sorted((REPO_ROOT / "modules").glob("**/SKILL.md"))
    assert len(skill_mds) == 46

    plugin_manifest = json.loads(
        (REPO_ROOT / "plugin.json").read_text(encoding="utf-8")
    )
    registered_skill_mds: set[Path] = set()
    for rel_dir in plugin_manifest["skills"]:
        skills_dir = (REPO_ROOT / rel_dir).resolve()
        assert skills_dir.is_dir(), f"Missing skill directory in plugin.json: {rel_dir}"
        registered_skill_mds.update(skills_dir.glob("**/SKILL.md"))
    assert len(registered_skill_mds) == 46

    forbidden_web_tokens = (
        "lookup_skills",
        "skills:save_skill",
        "skills:update_skill",
        "conversations:read",
        "get_skill_resources",
    )
    val_script = SKILL_ENG_SCRIPTS / "validate_skill.py"
    for sf in skill_mds:
        text = sf.read_text(encoding="utf-8")
        for token in forbidden_web_tokens:
            assert token not in text, f"Legacy web token '{token}' found in {sf}"

        res = validate_skill_dir(sf.parent)
        assert res["errors"] == [], f"{sf} errors: {res['errors']}"
        assert res["warnings"] == [], f"{sf} warnings: {res['warnings']}"

    # Keep 1 real CLI subprocess smoke check so the CLI JSON interface stays verified.
    smoke_proc = subprocess.run(
        [sys.executable, str(val_script), str(skill_mds[0].parent), "--json"],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        check=False,
    )
    assert smoke_proc.returncode == 0, smoke_proc.stderr
    smoke_res = json.loads(smoke_proc.stdout)
    assert smoke_res["errors"] == [], smoke_res["errors"]
    assert smoke_res["warnings"] == [], smoke_res["warnings"]
