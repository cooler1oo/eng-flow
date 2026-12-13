#!/usr/bin/env python3
"""Independent Adversarial Acceptance Tests adapted for eng-flow monorepo.

Covers:
  A. Candidate / Baseline role resolution (including Windows NTFS case-insensitivity safe ROLE_CONFLICT contract)
  B. Blind Comparator integrity (custom token leaks, all-field scanning, SHA-256 verification, anti-forgery)
  C. Quality Gates fail-closed behavior (missing/corrupt/contradictory evidence, Bucket D, resource overhead)
  D. Manifest & reproducible test dependency consistency
  E. Red-team self-review regressions
  F. Critical regression & weighted uplift consistency regressions
"""

from __future__ import annotations

import copy
import hashlib
import json
import subprocess
import sys
from pathlib import Path
from typing import Any

import pytest

REPO_ROOT = Path(__file__).resolve().parent.parent
SKILL_ENG_SCRIPTS = REPO_ROOT / "modules/skill-engineering/scripts"

if str(SKILL_ENG_SCRIPTS) not in sys.path:
    sys.path.insert(0, str(SKILL_ENG_SCRIPTS))

from adapt_comparator import (  # noqa: E402
    adapt_comparator_pair,
    verify_canonical_record,
)
from aggregate_benchmark import (  # noqa: E402
    _resolve_config_roles,
    generate_benchmark,
    generate_markdown,
)
from evaluate_quality_gates import (  # noqa: E402
    evaluate_gates,
)


def _write_json(path: Path, obj: Any) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        json.dumps(obj, indent=2, ensure_ascii=False) + "\n", encoding="utf-8"
    )
    return path


def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _evals_fixture(skill_name: str = "demo-skill") -> dict[str, Any]:
    return {
        "skill_name": skill_name,
        "evals": [
            {
                "id": 1,
                "prompt": "Solve task with verifiable output",
                "criteria": [
                    {
                        "id": "crit-core",
                        "description": "Core check",
                        "weight": 2.0,
                        "core": True,
                        "critical": True,
                    },
                    {
                        "id": "crit-extra",
                        "description": "Extra check",
                        "weight": 1.0,
                        "core": False,
                        "critical": False,
                    },
                ],
            }
        ],
    }


def _grading_fixture(
    core_status: str,
    extra_status: str,
    *,
    duration: float | None = 12.0,
    tool_calls: int | None = 3,
    output_chars: int | None = 420,
    tokens: int | None = None,
    configuration: str | None = None,
) -> dict[str, Any]:
    metrics: dict[str, Any] = {"errors_encountered": 0}
    if tool_calls is not None:
        metrics["total_tool_calls"] = tool_calls
    if output_chars is not None:
        metrics["output_chars"] = output_chars
    if tokens is not None:
        metrics["total_tokens"] = tokens
    doc: dict[str, Any] = {
        "criterion_results": [
            {
                "criterion_id": "crit-core",
                "status": core_status,
                "evidence": f"core={core_status}",
            },
            {
                "criterion_id": "crit-extra",
                "status": extra_status,
                "evidence": f"extra={extra_status}",
            },
        ],
        "execution_metrics": metrics,
        "timing": {"total_duration_seconds": duration} if duration is not None else {},
    }
    if configuration is not None:
        doc["configuration"] = configuration
    return doc


def _good_review(skill_name: str = "demo-skill") -> dict[str, Any]:
    return {
        "skill_name": skill_name,
        "overall_score": 92.0,
        "critical_errors": 0,
        "gate_pass": True,
    }


def _good_trigger() -> dict[str, Any]:
    return {"tp": 10, "fn": 0, "tn": 10, "fp": 0}


def _build_pair_workspace(
    root: Path,
    cfg_a: str,
    cfg_b: str,
    a_statuses: tuple[str, str],
    b_statuses: tuple[str, str],
    *,
    repeats: int = 3,
    skill_name: str = "demo-skill",
    run_meta: dict[str, Any] | None = None,
) -> tuple[Path, Path]:
    evals_p = _write_json(root / "evals.json", _evals_fixture(skill_name))
    for r in range(1, repeats + 1):
        _write_json(
            root / f"eval-1/{cfg_a}/run-{r}/grading.json",
            _grading_fixture(*a_statuses),
        )
        _write_json(
            root / f"eval-1/{cfg_b}/run-{r}/grading.json",
            _grading_fixture(*b_statuses),
        )
    if run_meta is not None:
        _write_json(root / "run_metadata.json", run_meta)
    return root, evals_p


# =====================================================================
# A. Candidate / Baseline Role Identification Adversarial Suite
# =====================================================================


def test_role_repro_failing_custom_candidate_vs_passing_baseline_never_passes(
    tmp_path: Path,
) -> None:
    ws, ep = _build_pair_workspace(
        tmp_path / "r2_repro",
        "skill-v2",
        "baseline",
        ("FAIL", "FAIL"),
        ("PASS", "PASS"),
        skill_name="failing-skill",
    )

    bench_auto = generate_benchmark(ws, skill_name="failing-skill", evals_file=ep)
    assert bench_auto["status"] == "INCONCLUSIVE"
    assert bench_auto["comparison"]["role_resolution"]["status"] == "AMBIGUOUS"
    assert bench_auto["comparison"]["candidate_config"] is None
    assert bench_auto["criteria_analysis"]["weighted_score"]["paired_delta"] is None
    gate_auto = evaluate_gates(
        _good_review("failing-skill"), bench_auto, _good_trigger()
    )
    assert gate_auto["status"] == "BLOCKED"
    assert gate_auto["can_persist"] is False

    bench_exp = generate_benchmark(
        ws,
        skill_name="failing-skill",
        evals_file=ep,
        candidate_config="skill-v2",
        baseline_config="baseline",
    )
    assert bench_exp["status"] == "COMPARABLE"
    assert bench_exp["comparison"]["candidate_config"] == "skill-v2"
    assert bench_exp["comparison"]["baseline_config"] == "baseline"
    assert bench_exp["comparison"]["role_resolution"]["source"] == "cli_explicit"
    assert bench_exp["criteria_analysis"]["weighted_score"]["paired_delta"] == -1.0
    gate_exp = evaluate_gates(_good_review("failing-skill"), bench_exp, _good_trigger())
    assert gate_exp["status"] == "FAIL"
    assert gate_exp["can_persist"] is False
    assert "weighted_uplift" in gate_exp["failed_gates"]
    assert "core_acceptance" in gate_exp["failed_gates"]
    assert "critical_regression" in gate_exp["failed_gates"]
    assert "bucket_d" in gate_exp["failed_gates"]


@pytest.mark.parametrize(
    "cand,base",
    [
        ("with_skill", "without_skill"),
        ("candidate", "baseline"),
        ("new_skill", "old_skill"),
        ("With_Skill", "WITHOUT_SKILL"),
        ("Candidate", "Baseline"),
    ],
)
def test_role_standard_pairs_and_case_variants_auto_resolve(
    tmp_path: Path, cand: str, base: str
) -> None:
    ws, ep = _build_pair_workspace(
        tmp_path / f"{cand}_{base}",
        cand,
        base,
        ("PASS", "PASS"),
        ("FAIL", "FAIL"),
    )
    bench = generate_benchmark(ws, skill_name="demo-skill", evals_file=ep)
    assert bench["status"] == "COMPARABLE"
    assert bench["comparison"]["candidate_config"] == cand
    assert bench["comparison"]["baseline_config"] == base
    assert bench["comparison"]["role_resolution"]["status"] == "RESOLVED"
    assert bench["comparison"]["role_resolution"]["source"] == "standard_pair_auto"
    assert bench["criteria_analysis"]["weighted_score"]["paired_delta"] == 1.0
    md = generate_markdown(bench)
    assert f"| Metric | {cand} | {base} | Delta ({cand} - {base}) |" in md


@pytest.mark.parametrize(
    "cfg_a,cfg_b",
    [
        ("alpha-base", "zeta-cand"),
        ("z-cand", "a-base"),
        ("with_skill", "custom-base"),
        ("custom-cand", "without_skill"),
        ("with_skill", "candidate"),
        ("baseline", "without_skill"),
    ],
)
def test_role_ambiguous_or_duplicate_aliases_refuse_auto_guess(
    tmp_path: Path, cfg_a: str, cfg_b: str
) -> None:
    ws, ep = _build_pair_workspace(
        tmp_path / f"ambig_{cfg_a}_{cfg_b}",
        cfg_a,
        cfg_b,
        ("PASS", "PASS"),
        ("FAIL", "FAIL"),
    )
    bench = generate_benchmark(ws, skill_name="demo-skill", evals_file=ep)
    assert bench["status"] == "INCONCLUSIVE"
    assert bench["comparison"]["role_resolution"]["status"] == "AMBIGUOUS"
    assert any("AMBIGUOUS_CONFIG_ROLES" in n for n in bench["notes"])
    gate = evaluate_gates(_good_review(), bench, _good_trigger())
    assert gate["status"] == "BLOCKED" and gate["can_persist"] is False


def test_role_metadata_resolution_conflicts_and_three_configs(tmp_path: Path) -> None:
    # 1. run_metadata.json resolves custom names cleanly
    ws1, ep1 = _build_pair_workspace(
        tmp_path / "meta_ok",
        "z-candidate-v2",
        "a-baseline-v1",
        ("PASS", "PASS"),
        ("FAIL", "FAIL"),
        run_meta={
            "candidate_config": "z-candidate-v2",
            "baseline_config": "a-baseline-v1",
        },
    )
    b1 = generate_benchmark(ws1, skill_name="demo-skill", evals_file=ep1)
    assert b1["status"] == "COMPARABLE"
    assert b1["comparison"]["role_resolution"]["source"] == "run_metadata"
    assert b1["comparison"]["candidate_config"] == "z-candidate-v2"
    assert b1["criteria_analysis"]["weighted_score"]["paired_delta"] == 1.0
    assert evaluate_gates(_good_review(), b1, _good_trigger())["status"] == "PASS"

    # 2. configuration_roles with duplicate candidate role -> ROLE_CONFLICT
    ws2, ep2 = _build_pair_workspace(
        tmp_path / "meta_dup_role",
        "c1",
        "c2",
        ("PASS", "PASS"),
        ("FAIL", "FAIL"),
        run_meta={"configuration_roles": {"c1": "candidate", "c2": "candidate"}},
    )
    b2 = generate_benchmark(ws2, skill_name="demo-skill", evals_file=ep2)
    assert b2["status"] == "INCONCLUSIVE"
    assert b2["comparison"]["role_resolution"]["status"] == "CONFLICT"

    # 3. CLI conflicts with run_metadata.json -> ROLE_CONFLICT
    b3 = generate_benchmark(
        ws1,
        skill_name="demo-skill",
        evals_file=ep1,
        candidate_config="a-baseline-v1",
        baseline_config="z-candidate-v2",
    )
    assert b3["status"] == "INCONCLUSIVE"
    assert b3["comparison"]["role_resolution"]["status"] == "CONFLICT"

    # 4. Metadata references nonexistent directory -> CONFIG_IDENTITY_MISMATCH
    ws4, ep4 = _build_pair_workspace(
        tmp_path / "meta_mismatch",
        "real-cand",
        "real-base",
        ("PASS", "PASS"),
        ("FAIL", "FAIL"),
        run_meta={"candidate_config": "ghost-cand", "baseline_config": "real-base"},
    )
    b4 = generate_benchmark(ws4, skill_name="demo-skill", evals_file=ep4)
    assert b4["status"] == "INCONCLUSIVE"
    assert any("CONFIG_IDENTITY_MISMATCH" in n for n in b4["notes"])

    # 5. grading.json internal 'configuration' disagrees with directory name
    ws5, ep5 = _build_pair_workspace(
        tmp_path / "dir_mismatch",
        "with_skill",
        "without_skill",
        ("PASS", "PASS"),
        ("FAIL", "FAIL"),
    )
    _write_json(
        ws5 / "eval-1/with_skill/run-1/grading.json",
        _grading_fixture("PASS", "PASS", configuration="without_skill"),
    )
    b5 = generate_benchmark(ws5, skill_name="demo-skill", evals_file=ep5)
    assert b5["status"] == "INCONCLUSIVE"
    assert any("CONFIG_IDENTITY_MISMATCH" in n for n in b5["notes"])

    # 6. >2 configurations without explicit selection -> AMBIGUOUS; with explicit -> COMPARABLE
    ws6, ep6 = _build_pair_workspace(
        tmp_path / "three_cfg",
        "with_skill",
        "without_skill",
        ("PASS", "PASS"),
        ("FAIL", "FAIL"),
    )
    for r in (1, 2, 3):
        _write_json(
            ws6 / f"eval-1/ablation-v3/run-{r}/grading.json",
            _grading_fixture("PASS", "FAIL"),
        )
    b6_auto = generate_benchmark(ws6, skill_name="demo-skill", evals_file=ep6)
    assert b6_auto["status"] == "INCONCLUSIVE"
    b6_exp = generate_benchmark(
        ws6,
        skill_name="demo-skill",
        evals_file=ep6,
        candidate_config="with_skill",
        baseline_config="without_skill",
    )
    assert b6_exp["status"] == "COMPARABLE"

    # 7. Case-colliding configuration names ('With_Skill' vs 'with_skill') -> ROLE_CONFLICT
    # Probe filesystem case sensitivity so Windows NTFS verifies the exact ROLE_CONFLICT
    # contract via the role resolver & metadata fixtures rather than colliding directories.
    probe = tmp_path / "case_probe"
    (probe / "With_Skill").mkdir(parents=True)
    fs_case_sensitive = not (probe / "with_skill").exists()

    if fs_case_sensitive:
        ws7, ep7 = _build_pair_workspace(
            tmp_path / "case_collide",
            "With_Skill",
            "with_skill",
            ("PASS", "PASS"),
            ("FAIL", "FAIL"),
        )
        b7 = generate_benchmark(ws7, skill_name="demo-skill", evals_file=ep7)
        assert b7["status"] == "INCONCLUSIVE"
        assert b7["comparison"]["role_resolution"]["status"] == "CONFLICT"
        assert any("ROLE_CONFLICT" in n for n in b7["notes"])
    else:
        cand, base, role_res, err = _resolve_config_roles(
            ["With_Skill", "with_skill"], None, None
        )
        assert cand is None and base is None
        assert role_res["status"] == "CONFLICT"
        assert err is not None and "ROLE_CONFLICT" in err
        assert "case-colliding" in err

        # Also verify metadata fixture with colliding/conflicting roles produces INCONCLUSIVE/CONFLICT
        ws7_ntfs, ep7_ntfs = _build_pair_workspace(
            tmp_path / "case_collide_ntfs",
            "With_Skill",
            "without_skill",
            ("PASS", "PASS"),
            ("FAIL", "FAIL"),
            run_meta={
                "candidate_config": "With_Skill",
                "baseline_config": "without_skill",
                "configuration_roles": {
                    "with_skill": "candidate",
                    "without_skill": "baseline",
                },
            },
        )
        b7_ntfs = generate_benchmark(
            ws7_ntfs, skill_name="demo-skill", evals_file=ep7_ntfs
        )
        assert b7_ntfs["status"] == "INCONCLUSIVE"
        assert b7_ntfs["comparison"]["role_resolution"]["status"] == "CONFLICT"
        assert any("ROLE_CONFLICT" in n for n in b7_ntfs["notes"])


# =====================================================================
# B. Blind Comparator Integrity Adversarial Suite
# =====================================================================


def _make_clean_comp_pair(
    base_dir: Path,
    eval_id: int = 1,
    run_num: int = 1,
    map_a: str = "candidate-release-2026",
    map_b: str = "baseline-stable",
    *,
    comp_overrides: dict[str, Any] | None = None,
    map_overrides: dict[str, Any] | None = None,
    pin_sha: bool = False,
) -> tuple[Path, Path]:
    comp: dict[str, Any] = {
        "winner": "A",
        "reasoning": "Output A is more accurate and complete than Output B.",
        "rubric": {
            "A": {"content_score": 4.5, "structure_score": 4.5, "overall_score": 9.0},
            "B": {"content_score": 2.5, "structure_score": 2.5, "overall_score": 5.0},
        },
    }
    if comp_overrides:
        comp.update(comp_overrides)
    cp = _write_json(
        base_dir / f"eval-{eval_id}/comparisons/comparison-run-{run_num}.json", comp
    )
    mp_doc: dict[str, Any] = {
        "eval_id": eval_id,
        "run_number": run_num,
        "mapping": {"A": map_a, "B": map_b},
        "comparator_file": f"comparisons/comparison-run-{run_num}.json",
        "blind_integrity": {
            "mapping_withheld_from_comparator": True,
            "leaked_config_tokens_detected": False,
        },
        "metadata": {"comparator_model": "judge-v1"},
    }
    if pin_sha:
        mp_doc["comparison_sha256"] = _sha256(cp)
    if map_overrides:
        mp_doc.update(map_overrides)
    mp = _write_json(
        base_dir / f"eval-{eval_id}/blind_mappings/run-{run_num}.json", mp_doc
    )
    return cp, mp


def test_comparator_custom_config_leaks_detected_across_all_surfaces(
    tmp_path: Path,
) -> None:
    cp_ok, mp_ok = _make_clean_comp_pair(tmp_path / "clean")
    rec_ok, errs_ok = adapt_comparator_pair(cp_ok, mp_ok)
    assert errs_ok == [] and rec_ok is not None
    assert rec_ok["integrity_proof"]["comparison_sha256"] == _sha256(cp_ok)
    assert rec_ok["integrity_proof"]["mapping_sha256"] == _sha256(mp_ok)

    # 1. Leak custom config names in inputs/paths
    cp1, mp1 = _make_clean_comp_pair(
        tmp_path / "leak_inputs",
        comp_overrides={
            "inputs": {
                "A_file": "/eval-1/candidate-release-2026/run-1/out.md",
                "B_file": "/eval-1/baseline-stable/run-1/out.md",
            }
        },
    )
    rec1, errs1 = adapt_comparator_pair(cp1, mp1)
    assert rec1 is None and any(
        "BLIND_INTEGRITY_VIOLATION" in e and "candidate-release-2026" in e
        for e in errs1
    )

    # 2. Leak custom config name in reasoning prose
    cp2, mp2 = _make_clean_comp_pair(
        tmp_path / "leak_reasoning",
        comp_overrides={
            "reasoning": "Clearly candidate-release-2026 outperformed the other response."
        },
    )
    rec2, errs2 = adapt_comparator_pair(cp2, mp2)
    assert rec2 is None and any("BLIND_INTEGRITY_VIOLATION" in e for e in errs2)

    # 3. Leak custom config name in logs / context
    cp3, mp3 = _make_clean_comp_pair(
        tmp_path / "leak_logs",
        comp_overrides={
            "logs": ["Loaded artifact from baseline-stable"],
            "context": {"env": "prod"},
        },
    )
    rec3, errs3 = adapt_comparator_pair(cp3, mp3)
    assert rec3 is None and any("BLIND_INTEGRITY_VIOLATION" in e for e in errs3)

    # 4. Leak standard config token ('with_skill')
    cp4, mp4 = _make_clean_comp_pair(
        tmp_path / "leak_std",
        comp_overrides={"reasoning": "Output A appears to be the with_skill version."},
    )
    rec4, errs4 = adapt_comparator_pair(cp4, mp4)
    assert rec4 is None and any("with_skill" in e for e in errs4)

    # 5. Comparator accessed blind_mapping file
    cp5, mp5 = _make_clean_comp_pair(
        tmp_path / "leak_mapping_ref",
        comp_overrides={"logs": ["Read blind_mappings/run-1.json before judging"]},
    )
    rec5, errs5 = adapt_comparator_pair(cp5, mp5)
    assert rec5 is None and any("BLIND_INTEGRITY_VIOLATION" in e for e in errs5)

    # 6. Incomplete pair: criterion_results has only A, missing B
    cp6, mp6 = _make_clean_comp_pair(
        tmp_path / "incomplete_pair",
        comp_overrides={
            "criterion_results": {
                "A": [{"criterion_id": "crit-core", "status": "PASS", "evidence": "ok"}]
            }
        },
    )
    rec6, errs6 = adapt_comparator_pair(cp6, mp6)
    assert rec6 is None and any("INCOMPLETE_PAIR" in e for e in errs6)


def test_comparator_tampering_forgery_and_mapping_swap_rejected(
    tmp_path: Path,
) -> None:
    # 1. Raw comparison modified after blind_mapping pinned comparison_sha256
    d1 = tmp_path / "raw_tamper"
    cp1, mp1 = _make_clean_comp_pair(
        d1, map_a="with_skill", map_b="without_skill", pin_sha=True
    )
    raw = json.loads(cp1.read_text(encoding="utf-8"))
    raw["winner"] = "B"
    cp1.write_text(json.dumps(raw, indent=2), encoding="utf-8")
    rec1, errs1 = adapt_comparator_pair(cp1, mp1)
    assert rec1 is None and any("SHA-256 mismatch" in e for e in errs1)

    # 2. Forged canonical record with no real sources -> REJECTED
    d2 = tmp_path / "forged_no_src"
    _write_json(
        d2 / "canonical_records/fake.json",
        {
            "record_type": "comparator_pair",
            "evidence_source": "blind_comparator_subjective_only",
            "eval_id": 1,
            "run_number": 1,
            "source_file": "/nonexistent/comparison.json",
            "blind_integrity_valid": True,
            "mapping": {"A": "with_skill", "B": "without_skill"},
            "winner_label": "A",
            "winner_configuration": "with_skill",
            "rubric_scores": {"with_skill": 9.5, "without_skill": 2.0},
            "configurations": {
                "with_skill": {"rubric": {"overall_score": 9.5}},
                "without_skill": {"rubric": {"overall_score": 2.0}},
            },
        },
    )
    b2 = generate_benchmark(d2, skill_name="forged")
    assert b2["status"] == "INCONCLUSIVE"
    assert b2["blind_comparator"] is None
    assert any("UNVERIFIABLE_CANONICAL_RECORD" in n for n in b2["notes"])

    # 3. Real canonical record tampered -> REJECTED
    d3 = tmp_path / "tampered_canonical"
    cp3, mp3 = _make_clean_comp_pair(d3, map_a="with_skill", map_b="without_skill")
    rec3, errs3 = adapt_comparator_pair(cp3, mp3)
    assert errs3 == [] and rec3 is not None
    rec3["winner_configuration"] = "without_skill"
    _write_json(d3 / "canonical_records/eval-1-run-1.json", rec3)
    b3 = generate_benchmark(d3, skill_name="tampered")
    assert b3["status"] == "INCONCLUSIVE"
    assert any("CANONICAL_RECORD_TAMPERED" in n for n in b3["notes"])

    # 4. Real canonical record generated, then blind_mapping.json swapped -> REJECTED
    d4 = tmp_path / "swapped_mapping"
    cp4, mp4 = _make_clean_comp_pair(d4, map_a="with_skill", map_b="without_skill")
    rec4, errs4 = adapt_comparator_pair(cp4, mp4)
    assert errs4 == [] and rec4 is not None
    _write_json(d4 / "canonical_records/eval-1-run-1.json", rec4)
    swapped = json.loads(mp4.read_text(encoding="utf-8"))
    swapped["mapping"] = {"A": "without_skill", "B": "with_skill"}
    mp4.write_text(json.dumps(swapped, indent=2), encoding="utf-8")
    ver4, verrs4 = verify_canonical_record(
        rec4, record_path=d4 / "canonical_records/eval-1-run-1.json", base_dir=d4
    )
    assert ver4 is None and any("SHA-256" in e for e in verrs4)
    b4 = generate_benchmark(d4, skill_name="swapped")
    assert b4["status"] == "INCONCLUSIVE"


# =====================================================================
# C. Quality Gates Fail-Closed Adversarial Suite
# =====================================================================


def _make_valid_benchmark(
    tmp_path: Path, skill_name: str = "demo-skill", **grading_kwargs: Any
) -> dict[str, Any]:
    evals_p = _write_json(tmp_path / "evals.json", _evals_fixture(skill_name))
    for r in (1, 2, 3):
        _write_json(
            tmp_path / f"eval-1/with_skill/run-{r}/grading.json",
            _grading_fixture("PASS", "PASS", **grading_kwargs),
        )
        _write_json(
            tmp_path / f"eval-1/without_skill/run-{r}/grading.json",
            _grading_fixture("FAIL", "FAIL", **grading_kwargs),
        )
    return generate_benchmark(tmp_path, skill_name=skill_name, evals_file=evals_p)


def test_quality_gates_fail_closed_bucket_d_and_resource_overhead(
    tmp_path: Path,
) -> None:
    good_bench = _make_valid_benchmark(tmp_path / "good")
    ok = evaluate_gates(_good_review(), good_bench, _good_trigger())
    assert ok["status"] == "PASS" and ok["can_persist"] is True
    assert ok["resource_overhead"]["recorded"] is True
    assert ok["resource_overhead"]["tokens_unmeasured"] is True
    assert ok["gates"]["resource_overhead"]["status"] == "PASS"

    # 1. Missing bucket_summary -> BLOCKED
    b_no_bs = copy.deepcopy(good_bench)
    del b_no_bs["bucket_summary"]
    g1 = evaluate_gates(_good_review(), b_no_bs, _good_trigger())
    assert g1["status"] == "BLOCKED" and g1["can_persist"] is False
    assert g1["gates"]["bucket_d"]["status"] == "BLOCKED"

    # 2. Missing counts.D key -> BLOCKED
    b_no_d = copy.deepcopy(good_bench)
    del b_no_d["bucket_summary"]["counts"]["D"]
    g2 = evaluate_gates(_good_review(), b_no_d, _good_trigger())
    assert g2["status"] == "BLOCKED" and g2["can_persist"] is False
    assert g2["gates"]["bucket_d"]["status"] == "BLOCKED"

    # 3. Contradictory bucket_summary -> BLOCKED
    b_contra_d = copy.deepcopy(good_bench)
    b_contra_d["bucket_summary"]["items"][0]["bucket"] = "D"
    g3 = evaluate_gates(_good_review(), b_contra_d, _good_trigger())
    assert g3["status"] == "BLOCKED" and g3["can_persist"] is False
    assert g3["gates"]["bucket_d"]["status"] == "BLOCKED"

    # 4. All-null resource overhead metrics -> BLOCKED
    b_null_res = _make_valid_benchmark(
        tmp_path / "null_res", duration=None, tool_calls=None, output_chars=None
    )
    g4 = evaluate_gates(_good_review(), b_null_res, _good_trigger())
    assert g4["status"] == "BLOCKED" and g4["can_persist"] is False
    assert g4["resource_overhead"]["recorded"] is False
    assert g4["gates"]["resource_overhead"]["status"] == "BLOCKED"
    assert set(g4["resource_overhead"]["missing_required_metrics"]) == {
        "time_seconds",
        "tool_calls",
        "output_chars",
    }

    # 5. Missing just one required resource metric -> BLOCKED
    b_part_res = _make_valid_benchmark(tmp_path / "part_res", output_chars=None)
    g5 = evaluate_gates(_good_review(), b_part_res, _good_trigger())
    assert g5["status"] == "BLOCKED" and g5["can_persist"] is False
    assert g5["resource_overhead"]["missing_required_metrics"] == ["output_chars"]


def test_quality_gates_fail_closed_contradictions_types_and_cli(
    tmp_path: Path,
) -> None:
    good_bench = _make_valid_benchmark(tmp_path / "base")

    # 1. Cross-artifact skill_name mismatch -> BLOCKED
    g_name = evaluate_gates(_good_review("skill-alpha"), good_bench, _good_trigger())
    assert g_name["status"] == "BLOCKED" and g_name["can_persist"] is False

    # 2. Out-of-range Review score or negative critical_errors -> BLOCKED
    assert (
        evaluate_gates(
            {"skill_name": "demo-skill", "overall_score": 150, "critical_errors": 0},
            good_bench,
            _good_trigger(),
        )["status"]
        == "BLOCKED"
    )
    assert (
        evaluate_gates(
            {"skill_name": "demo-skill", "overall_score": 90, "critical_errors": -1},
            good_bench,
            _good_trigger(),
        )["status"]
        == "BLOCKED"
    )

    # 3. Benchmark status=COMPARABLE but notes non-empty -> BLOCKED
    b_notes = copy.deepcopy(good_bench)
    b_notes["notes"] = ["Upstream warning: corrupted file"]
    assert (
        evaluate_gates(_good_review(), b_notes, _good_trigger())["status"] == "BLOCKED"
    )

    # 4. Benchmark paired_runs tampered -> BLOCKED
    b_fake_runs = copy.deepcopy(good_bench)
    b_fake_runs["comparison"]["paired_runs"] = 5
    assert (
        evaluate_gates(_good_review(), b_fake_runs, _good_trigger())["status"]
        == "BLOCKED"
    )

    # 5. Core acceptance claims PASS but passed_checks < total_checks -> BLOCKED
    b_fake_core = copy.deepcopy(good_bench)
    b_fake_core["criteria_analysis"]["core_acceptance"]["passed_checks"] = 2
    assert (
        evaluate_gates(_good_review(), b_fake_core, _good_trigger())["status"]
        == "BLOCKED"
    )

    # 6. Critical regression claims NO_REGRESSION but regressed_criteria non-empty -> BLOCKED
    b_fake_crit = copy.deepcopy(good_bench)
    b_fake_crit["criteria_analysis"]["critical_regression"]["regressed_criteria"] = [
        "1:crit-core"
    ]
    assert (
        evaluate_gates(_good_review(), b_fake_crit, _good_trigger())["status"]
        == "BLOCKED"
    )

    # 7. Malformed nested types -> BLOCKED without crashing
    b_bad_types: dict[str, Any] = {
        "status": "COMPARABLE",
        "comparison": [],
        "criteria_analysis": "bad",
        "bucket_summary": 123,
        "run_summary": None,
    }
    g_types = evaluate_gates(_good_review(), b_bad_types, _good_trigger())
    assert g_types["status"] == "BLOCKED" and g_types["can_persist"] is False

    # 8. String "false" for high_impact_unresolved -> FAIL (fail-closed)
    g_str_exc = evaluate_gates(
        _good_review(),
        good_bench,
        {
            "tp": 8,
            "fn": 2,
            "tn": 10,
            "fp": 0,
            "exception": {
                "user_approved": True,
                "high_impact_unresolved": "false",
                "impact_assessment": "trying bypass",
            },
        },
    )
    assert g_str_exc["status"] == "FAIL" and g_str_exc["can_persist"] is False

    # 9. CLI invocation with corrupt file exits 3 (BLOCKED) and sets can_persist=false
    bad_json = tmp_path / "corrupt.json"
    bad_json.write_text("{not valid json", encoding="utf-8")
    proc = subprocess.run(
        [
            sys.executable,
            str(SKILL_ENG_SCRIPTS / "evaluate_quality_gates.py"),
            "--review",
            str(bad_json),
        ],
        capture_output=True,
        text=True,
        check=False,
    )
    assert proc.returncode == 3
    report = json.loads(proc.stdout)
    assert report["status"] == "BLOCKED" and report["can_persist"] is False


# =====================================================================
# D. Manifest & Reproducible Test Dependency Consistency
# =====================================================================


def test_plugin_manifest_hooks_and_pyproject_consistency() -> None:
    pyproject = (REPO_ROOT / "pyproject.toml").read_text(encoding="utf-8")
    for dep in ("pytest", "jsonschema", "referencing"):
        assert dep in pyproject

    plugin_raw = (REPO_ROOT / "plugin.json").read_text(encoding="utf-8")
    hooks_raw = (REPO_ROOT / "hooks.json").read_text(encoding="utf-8")
    plugin = json.loads(plugin_raw)
    hooks = json.loads(hooks_raw)

    assert plugin["name"] == "eng-flow"
    assert plugin["hooks"] == "./hooks.json"
    assert "execution-gate" in hooks and "ponytail-mode" in hooks
    for text in (plugin_raw, hooks_raw):
        assert "C:\\Users\\" not in text and "/Users/" not in text


# =====================================================================
# E. Red-Team Self-Review Regression Tests
# =====================================================================


def test_redteam_summary_vs_runs_weighted_delta_contradiction_blocked(
    tmp_path: Path,
) -> None:
    bench = _make_valid_benchmark(tmp_path / "rt_delta")
    tampered = copy.deepcopy(bench)
    for r in tampered["runs"]:
        r["result"]["weighted_score"] = (
            0.0 if r["configuration"] == "with_skill" else 1.0
        )
    gate = evaluate_gates(_good_review(), tampered, _good_trigger())
    assert gate["status"] == "BLOCKED" and gate["can_persist"] is False
    assert any("paired_delta" in r for r in gate["blocked_reasons"])


def test_redteam_trigger_rounding_bypass_rejected(tmp_path: Path) -> None:
    bench = _make_valid_benchmark(tmp_path / "rt_round")
    gate = evaluate_gates(
        _good_review(), bench, {"tp": 89999, "fn": 10001, "tn": 10, "fp": 0}
    )
    assert gate["status"] == "FAIL" and gate["can_persist"] is False
    assert "natural_trigger" in gate["failed_gates"]


def test_redteam_cross_mismatched_comparison_file_rejected(tmp_path: Path) -> None:
    d = tmp_path / "rt_mismatch"
    cp1, mp1 = _make_clean_comp_pair(
        d, eval_id=1, run_num=1, map_a="with_skill", map_b="without_skill"
    )
    cp2 = _write_json(
        d / "eval-1/comparisons/comparison-run-2.json",
        {
            "winner": "B",
            "reasoning": "Output B is stronger.",
            "rubric": {"A": {"overall_score": 3.0}, "B": {"overall_score": 9.0}},
        },
    )
    assert cp1.exists() and cp2.exists()
    rec, errs = adapt_comparator_pair(cp2, mp1)
    assert rec is None and any("MAPPING_FILE_MISMATCH" in e for e in errs)


# =====================================================================
# F. Critical Regression & Weighted Uplift Consistency Tests
# =====================================================================


def test_followup_critical_regression_consistency_and_legitimate_not_applicable(
    tmp_path: Path,
) -> None:
    good = _make_valid_benchmark(tmp_path / "crit_base")

    # 1. per_criterion has REGRESSION while top-level claims NO_REGRESSION -> BLOCKED
    b1 = copy.deepcopy(good)
    b1["criteria_analysis"]["critical_regression"]["per_criterion"][0]["status"] = (
        "REGRESSION"
    )
    b1["criteria_analysis"]["critical_regression"]["per_criterion"][0][
        "candidate_pass_rate"
    ] = 0.0
    b1["criteria_analysis"]["critical_regression"]["per_criterion"][0][
        "baseline_pass_rate"
    ] = 1.0
    g1 = evaluate_gates(_good_review(), b1, _good_trigger())
    assert g1["status"] == "BLOCKED" and g1["can_persist"] is False
    assert g1["gates"]["critical_regression"]["status"] == "BLOCKED"

    # 2. NO_REGRESSION with critical_criteria_count == 0 -> BLOCKED
    b2 = copy.deepcopy(good)
    b2["criteria_analysis"]["critical_regression"]["critical_criteria_count"] = 0
    b2["criteria_analysis"]["critical_regression"]["per_criterion"] = []
    g2 = evaluate_gates(_good_review(), b2, _good_trigger())
    assert g2["status"] == "BLOCKED" and g2["can_persist"] is False
    assert g2["gates"]["critical_regression"]["status"] == "BLOCKED"

    # 3. Malformed non-list regressed_criteria -> BLOCKED
    b3 = copy.deepcopy(good)
    b3["criteria_analysis"]["critical_regression"]["regressed_criteria"] = "1:crit-core"
    g3 = evaluate_gates(_good_review(), b3, _good_trigger())
    assert g3["status"] == "BLOCKED" and g3["can_persist"] is False
    assert g3["gates"]["critical_regression"]["status"] == "BLOCKED"

    # 4. NOT_APPLICABLE contradicting bucket_summary.items -> BLOCKED
    b4 = copy.deepcopy(good)
    b4["criteria_analysis"]["critical_regression"] = {
        "status": "NOT_APPLICABLE",
        "critical_criteria_count": 0,
        "regressed_criteria": [],
        "incomplete_criteria": [],
        "per_criterion": [],
    }
    g4 = evaluate_gates(_good_review(), b4, _good_trigger())
    assert g4["status"] == "BLOCKED" and g4["can_persist"] is False
    assert g4["gates"]["critical_regression"]["status"] == "BLOCKED"

    # 5. NO_REGRESSION with empty per_criterion despite count=1 -> BLOCKED
    b5 = copy.deepcopy(good)
    b5["criteria_analysis"]["critical_regression"]["per_criterion"] = []
    g5 = evaluate_gates(_good_review(), b5, _good_trigger())
    assert g5["status"] == "BLOCKED" and g5["can_persist"] is False
    assert g5["gates"]["critical_regression"]["status"] == "BLOCKED"

    # 6. Legitimate NOT_APPLICABLE -> PASS
    na_dir = tmp_path / "legit_na"
    evals_na = _evals_fixture("demo-skill")
    for c in evals_na["evals"][0]["criteria"]:
        c["critical"] = False
    ep_na = _write_json(na_dir / "evals.json", evals_na)
    for r in (1, 2, 3):
        _write_json(
            na_dir / f"eval-1/with_skill/run-{r}/grading.json",
            _grading_fixture("PASS", "PASS"),
        )
        _write_json(
            na_dir / f"eval-1/without_skill/run-{r}/grading.json",
            _grading_fixture("FAIL", "FAIL"),
        )
    b_na = generate_benchmark(na_dir, skill_name="demo-skill", evals_file=ep_na)
    assert (
        b_na["criteria_analysis"]["critical_regression"]["status"] == "NOT_APPLICABLE"
    )
    g_na = evaluate_gates(_good_review(), b_na, _good_trigger())
    assert g_na["status"] == "PASS" and g_na["can_persist"] is True
    assert g_na["gates"]["critical_regression"]["status"] == "PASS"
    assert g_na["gates"]["critical_regression"]["critical_status"] == "NOT_APPLICABLE"


def test_followup_weighted_uplift_run_level_consistency_no_silent_skip(
    tmp_path: Path,
) -> None:
    good = _make_valid_benchmark(tmp_path / "ws_base")

    # 1. Missing/null run-level weighted_score MUST NOT silently skip paired_delta verification
    b1 = copy.deepcopy(good)
    b1["runs"][0]["result"]["weighted_score"] = None
    b1["criteria_analysis"]["weighted_score"]["paired_delta"] = 0.99
    g1 = evaluate_gates(_good_review(), b1, _good_trigger())
    assert g1["status"] == "BLOCKED" and g1["can_persist"] is False
    assert g1["gates"]["weighted_uplift"]["status"] == "BLOCKED"

    # 2. weighted_score.paired_runs disagrees with comparison.paired_runs -> BLOCKED
    b2 = copy.deepcopy(good)
    b2["criteria_analysis"]["weighted_score"]["paired_runs"] = 1
    g2 = evaluate_gates(_good_review(), b2, _good_trigger())
    assert g2["status"] == "BLOCKED" and g2["can_persist"] is False
    assert g2["gates"]["weighted_uplift"]["status"] == "BLOCKED"

    # 3. Out-of-range run weighted_score (2.5) with matching forged delta -> BLOCKED
    b3 = copy.deepcopy(good)
    for r in b3["runs"]:
        r["result"]["weighted_score"] = (
            2.5 if r["configuration"] == "with_skill" else 0.0
        )
    b3["criteria_analysis"]["weighted_score"]["paired_delta"] = 2.5
    g3 = evaluate_gates(_good_review(), b3, _good_trigger())
    assert g3["status"] == "BLOCKED" and g3["can_persist"] is False
    assert g3["gates"]["weighted_uplift"]["status"] == "BLOCKED"

    # 4. Run-level measurement_coverage < 1.0 contradicting 100% summary coverage -> BLOCKED
    b4 = copy.deepcopy(good)
    b4["runs"][0]["result"]["measurement_coverage"] = 0.5
    g4 = evaluate_gates(_good_review(), b4, _good_trigger())
    assert g4["status"] == "BLOCKED" and g4["can_persist"] is False
    assert g4["gates"]["weighted_uplift"]["status"] == "BLOCKED"

    # 5. Summary measurement_coverage > 1.0 -> BLOCKED
    b5 = copy.deepcopy(good)
    b5["criteria_analysis"]["weighted_score"]["measurement_coverage_by_configuration"][
        "with_skill"
    ] = 1.5
    g5 = evaluate_gates(_good_review(), b5, _good_trigger())
    assert g5["status"] == "BLOCKED" and g5["can_persist"] is False
    assert g5["gates"]["weighted_uplift"]["status"] == "BLOCKED"
