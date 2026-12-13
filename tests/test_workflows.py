from __future__ import annotations

import ast
import asyncio
import json
import sys
from pathlib import Path
from typing import Any

import pytest

from workflows.code_review_workflow import (
    build_code_review_report,
    build_spec_prompt,
    build_standards_prompt,
    deduplicate_findings,
    run_code_review_workflow,
    validate_code_review_report,
)
from workflows.skill_eval_workflow import (
    CommandResult,
    build_aggregate_command,
    build_quality_gates_command,
    build_score_review_command,
    build_skill_eval_report,
    build_validate_command,
    run_skill_eval_workflow,
    validate_skill_eval_report,
)


def test_standards_prompt_mounts_security_checklist() -> None:
    prompt = build_standards_prompt(fixed_point="origin/main", high_risk=True)
    assert "origin/main" in prompt
    assert "Security and Hardening" in prompt
    assert "high-risk" in prompt.lower() or "高风险" in prompt


def test_spec_prompt_references_fixed_point_and_spec_source() -> None:
    prompt = build_spec_prompt(fixed_point="HEAD~3", spec_source="docs/specs/demo.md")
    assert "HEAD~3" in prompt
    assert "docs/specs/demo.md" in prompt


def test_deduplicate_findings_keeps_highest_severity_and_sorts_deterministically() -> (
    None
):
    raw_findings: list[dict[str, Any]] = [
        {
            "severity": "P2",
            "file": r"app\service.py",
            "line": 20,
            "rule": "R-002",
            "summary": "Minor naming issue",
        },
        {
            "severity": "P1",
            "file": "app/auth.py",
            "line": 10,
            "rule": "SEC-001",
            "summary": "Missing auth check",
        },
        {
            "severity": "P0",
            "file": r"app\auth.py",
            "line": 10,
            "rule": "SEC-001",
            "summary": "Missing auth check (critical)",
            "evidence": "route /admin lacks guard",
        },
        {
            "severity": "P1",
            "file": "app/auth.py",
            "line": 10,
            "rule": "SEC-001",
            "summary": "Duplicate lower severity",
        },
    ]

    deduped = deduplicate_findings(raw_findings)
    assert len(deduped) == 2
    assert deduped[0]["severity"] == "P0"
    assert deduped[0]["file"] == "app/auth.py"
    assert deduped[0]["evidence"] == "route /admin lacks guard"
    assert deduped[1]["severity"] == "P2"
    assert deduped[1]["file"] == "app/service.py"


def test_build_and_validate_code_review_report_pass_and_changes_requested() -> None:
    pass_report = build_code_review_report(
        fixed_point="main",
        spec_source=None,
        high_risk=False,
        standards_axis={
            "skipped": False,
            "skip_reason": None,
            "findings": [
                {
                    "severity": "P2",
                    "file": "app/calc.py",
                    "line": 5,
                    "rule": "STYLE-1",
                    "summary": "Consider clearer variable name",
                }
            ],
        },
        spec_axis={
            "skipped": True,
            "skip_reason": "No spec_source provided",
            "findings": [],
        },
    )
    validate_code_review_report(pass_report)
    assert pass_report["status"] == "PASS"
    assert pass_report["summary"]["blocking_count"] == 0
    assert pass_report["summary"]["non_blocking_count"] == 1
    assert pass_report["summary"]["worst_blocking"] is None

    blocked_report = build_code_review_report(
        fixed_point="main",
        spec_source="docs/spec.md",
        high_risk=True,
        standards_axis={
            "skipped": False,
            "skip_reason": None,
            "findings": [
                {
                    "severity": "P0",
                    "file": "app/db.py",
                    "line": 42,
                    "rule": "SEC-SQLI",
                    "summary": "Unsanitized SQL interpolation",
                }
            ],
        },
        spec_axis={
            "skipped": False,
            "skip_reason": None,
            "findings": [
                {
                    "severity": "P1",
                    "file": "app/api.py",
                    "line": 12,
                    "rule": "SPEC-REQ-2",
                    "summary": "Missing pagination limit",
                }
            ],
        },
    )
    validate_code_review_report(blocked_report)
    assert blocked_report["status"] == "CHANGES_REQUESTED"
    assert blocked_report["summary"]["blocking_count"] == 2
    assert blocked_report["summary"]["non_blocking_count"] == 0
    assert blocked_report["summary"]["worst_blocking"] is not None
    assert "P0" in blocked_report["summary"]["worst_blocking"]


def test_validate_code_review_report_rejects_invalid_schema_and_inconsistent_status() -> (
    None
):
    bad_schema_report: dict[str, Any] = {
        "fixed_point": "",
        "spec_source": None,
        "axes": {},
        "summary": {},
        "status": "UNKNOWN",
    }
    with pytest.raises(ValueError):
        validate_code_review_report(bad_schema_report)

    contradictory_report: dict[str, Any] = {
        "fixed_point": "main",
        "spec_source": None,
        "high_risk": False,
        "axes": {
            "standards": {
                "skipped": False,
                "skip_reason": None,
                "findings": [
                    {
                        "severity": "P0",
                        "file": "app/auth.py",
                        "line": 8,
                        "rule": "SEC-01",
                        "summary": "Auth bypass",
                    }
                ],
            },
            "spec": {"skipped": True, "skip_reason": "none", "findings": []},
        },
        "summary": {
            "blocking_count": 1,
            "non_blocking_count": 0,
            "worst_blocking": "P0: app/auth.py:8 [SEC-01] Auth bypass",
        },
        "status": "PASS",
    }
    with pytest.raises(ValueError, match="status"):
        validate_code_review_report(contradictory_report)


def test_run_code_review_workflow_parallel_orchestration_and_spec_skip() -> None:
    recorded_phases: list[str] = []
    recorded_logs: list[str] = []
    launched_agents: list[dict[str, Any]] = []

    def fake_phase(name: str) -> None:
        recorded_phases.append(name)

    def fake_log(*items: object) -> None:
        recorded_logs.append(" ".join(str(x) for x in items))

    def fake_agent(
        prompt: str,
        *,
        schema: dict[str, Any],
        role: str,
        type_name: str = "research",
        workspace: str = "inherit",
        model: str | None = None,
    ) -> Any:
        launched_agents.append(
            {
                "prompt": prompt,
                "schema": schema,
                "role": role,
                "type_name": type_name,
                "workspace": workspace,
                "model": model,
            }
        )

        async def _coro() -> dict[str, Any]:
            if "Standards" in role:
                return {
                    "skipped": False,
                    "skip_reason": None,
                    "findings": [
                        {
                            "severity": "P1",
                            "file": "app/main.py",
                            "line": 15,
                            "rule": "SEC-INPUT",
                            "summary": "Missing input validation",
                        }
                    ],
                }
            return {
                "skipped": False,
                "skip_reason": None,
                "findings": [
                    {
                        "severity": "P2",
                        "file": "app/main.py",
                        "line": 30,
                        "rule": "SPEC-DOC",
                        "summary": "Minor wording mismatch",
                    }
                ],
            }

        return _coro()

    async def fake_parallel(items: list[Any], fn: Any) -> list[Any]:
        return list(await asyncio.gather(*(fn(item) for item in items)))

    report = asyncio.run(
        run_code_review_workflow(
            {
                "fixed_point": "origin/main",
                "spec_source": "docs/spec.md",
                "high_risk": True,
            },
            agent_fn=fake_agent,
            parallel_fn=fake_parallel,
            phase_fn=fake_phase,
            log_fn=fake_log,
        )
    )
    validate_code_review_report(report)
    assert len(launched_agents) == 2
    assert all(a["type_name"] == "research" for a in launched_agents)
    assert report["status"] == "CHANGES_REQUESTED"
    assert report["summary"]["blocking_count"] == 1
    assert report["summary"]["non_blocking_count"] == 1
    assert recorded_phases

    # Without spec_source, Spec axis is skipped deterministically without invoking a second agent.
    launched_agents.clear()
    report_no_spec = asyncio.run(
        run_code_review_workflow(
            {"fixed_point": "HEAD~1", "spec_source": None, "high_risk": False},
            agent_fn=fake_agent,
            parallel_fn=fake_parallel,
            phase_fn=fake_phase,
            log_fn=fake_log,
        )
    )
    validate_code_review_report(report_no_spec)
    assert len(launched_agents) == 1
    assert report_no_spec["axes"]["spec"]["skipped"] is True


def test_skill_eval_command_builders_target_expected_scripts(tmp_path: Path) -> None:
    skill_dir = tmp_path / "demo-skill"
    eval_ws = tmp_path / "eval-ws"
    repo_root = Path.cwd()

    val_cmd = build_validate_command(skill_dir, repo_root=repo_root)
    assert val_cmd[0] == sys.executable
    assert (
        val_cmd[1]
        .replace("\\", "/")
        .endswith("modules/skill-engineering/scripts/validate_skill.py")
    )
    assert "--json" in val_cmd

    score_cmd = build_score_review_command(
        eval_ws / "validation.json",
        eval_ws / "judge.json",
        threshold=85.0,
        repo_root=repo_root,
    )
    assert (
        score_cmd[1]
        .replace("\\", "/")
        .endswith("modules/skill-engineering/scripts/score_review.py")
    )
    assert "--threshold" in score_cmd

    agg_cmd = build_aggregate_command(
        eval_ws / "iteration-1",
        output_path=eval_ws / "benchmark.json",
        skill_name="demo-skill",
        skill_dir=skill_dir,
        repo_root=repo_root,
    )
    assert (
        agg_cmd[1]
        .replace("\\", "/")
        .endswith("modules/skill-engineering/scripts/aggregate_benchmark.py")
    )
    assert "--output" in agg_cmd

    gate_cmd = build_quality_gates_command(
        review_path=eval_ws / "review_score.json",
        benchmark_path=eval_ws / "benchmark.json",
        trigger_eval_path=None,
        output_path=eval_ws / "quality_gates_report.json",
        repo_root=repo_root,
    )
    assert (
        gate_cmd[1]
        .replace("\\", "/")
        .endswith("modules/skill-engineering/scripts/evaluate_quality_gates.py")
    )
    assert "--trigger-eval" not in gate_cmd


def test_validate_skill_eval_report_accepts_valid_and_rejects_forged_can_persist() -> (
    None
):
    valid_report = build_skill_eval_report(
        skill_name="demo-skill",
        skill_dir="modules/demo/skills/demo-skill",
        review_score=91.5,
        validation_path="eval/validation.json",
        review_score_path="eval/review_score.json",
        benchmark_path="eval/benchmark.json",
        trigger_eval_path=None,
        quality_gates_report_path="eval/quality_gates_report.json",
        status="PASS",
        can_persist=True,
        failed_gates=[],
    )
    validate_skill_eval_report(valid_report)
    assert valid_report["can_persist"] is True

    forged_report = dict(valid_report)
    forged_report["status"] = "FAIL"
    forged_report["failed_gates"] = ["static_review"]
    forged_report["can_persist"] = True
    with pytest.raises(ValueError, match="can_persist"):
        validate_skill_eval_report(forged_report)

    missing_field_report = dict(valid_report)
    del missing_field_report["artifacts"]
    with pytest.raises(ValueError):
        validate_skill_eval_report(missing_field_report)


def test_run_skill_eval_workflow_chains_p4_p5_p7_and_validates_contract(
    tmp_path: Path,
) -> None:
    skill_dir = tmp_path / "demo-skill"
    skill_dir.mkdir()
    (skill_dir / "SKILL.md").write_text(
        "---\nname: demo-skill\ndescription: Use when testing.\n---\n# Demo\n",
        encoding="utf-8",
    )
    eval_ws = tmp_path / "eval-ws"
    benchmark_dir = eval_ws / "iteration-1"
    benchmark_dir.mkdir(parents=True)

    phases: list[str] = []
    executed_cmds: list[list[str]] = []

    def fake_phase(name: str) -> None:
        phases.append(name)

    def fake_log(*items: object) -> None:
        _ = items

    def fake_agent(
        prompt: str,
        *,
        schema: dict[str, Any],
        role: str,
        type_name: str = "research",
        workspace: str = "inherit",
        model: str | None = None,
    ) -> Any:
        _ = (prompt, schema, type_name, workspace, model)

        async def _coro() -> dict[str, Any]:
            if "Reviewer" in role:
                return {
                    "description": {
                        "scores": {"clarity": 5, "specificity": 5},
                        "suggestions": [],
                    },
                    "content": {
                        "scores": {"conciseness": 5, "actionability": 5},
                        "suggestions": [],
                    },
                }
            return {"status": "ok"}

        return _coro()

    async def fake_parallel(items: list[Any], fn: Any) -> list[Any]:
        return list(await asyncio.gather(*(fn(item) for item in items)))

    async def fake_pipeline(items: list[Any], fn: Any) -> list[Any]:
        results: list[Any] = []
        for item in items:
            results.append(await fn(item))
        return results

    def fake_runner(cmd: list[str], cwd: Path) -> CommandResult:
        _ = cwd
        executed_cmds.append(cmd)
        script = Path(cmd[1]).name
        if script == "validate_skill.py":
            payload = {
                "skill_name": "demo-skill",
                "valid": True,
                "validation_score": 1.0,
                "errors": [],
                "warnings": [],
            }
            return CommandResult(0, json.dumps(payload), "")
        if script == "score_review.py":
            payload = {
                "skill_name": "demo-skill",
                "overall_score": 92.0,
                "gate_pass": True,
            }
            return CommandResult(0, json.dumps(payload), "")
        if script == "aggregate_benchmark.py":
            out_idx = cmd.index("--output") + 1
            out_path = Path(cmd[out_idx])
            out_path.parent.mkdir(parents=True, exist_ok=True)
            out_path.write_text(
                json.dumps({"status": "COMPARABLE", "runs": []}), encoding="utf-8"
            )
            return CommandResult(0, "Status: COMPARABLE\n", "")
        if script == "evaluate_quality_gates.py":
            out_idx = cmd.index("--output") + 1
            out_path = Path(cmd[out_idx])
            gate_payload = {
                "skill_name": "demo-skill",
                "status": "PASS",
                "can_persist": True,
                "failed_gates": [],
            }
            out_path.parent.mkdir(parents=True, exist_ok=True)
            out_path.write_text(json.dumps(gate_payload), encoding="utf-8")
            return CommandResult(0, json.dumps(gate_payload), "")
        raise AssertionError(f"Unexpected script: {script}")

    report = asyncio.run(
        run_skill_eval_workflow(
            {
                "skill_name": "demo-skill",
                "skill_dir": str(skill_dir),
                "eval_workspace": str(eval_ws),
                "benchmark_dir": str(benchmark_dir),
            },
            agent_fn=fake_agent,
            parallel_fn=fake_parallel,
            pipeline_fn=fake_pipeline,
            phase_fn=fake_phase,
            log_fn=fake_log,
            command_runner=fake_runner,
        )
    )
    validate_skill_eval_report(report)
    assert report["status"] == "PASS"
    assert report["can_persist"] is True
    assert report["review_score"] == 92.0
    assert report["failed_gates"] == []
    assert [Path(c[1]).name for c in executed_cmds] == [
        "validate_skill.py",
        "score_review.py",
        "aggregate_benchmark.py",
        "evaluate_quality_gates.py",
    ]
    assert len(phases) >= 3


def test_run_skill_eval_workflow_ab_isolation_and_fail_closed_gate(
    tmp_path: Path,
) -> None:
    skill_dir = tmp_path / "demo-skill"
    skill_dir.mkdir()
    eval_ws = tmp_path / "eval-ws"
    ab_calls: list[dict[str, Any]] = []

    def fake_agent(
        prompt: str,
        *,
        schema: dict[str, Any],
        role: str,
        type_name: str = "research",
        workspace: str = "inherit",
        model: str | None = None,
    ) -> Any:
        _ = (prompt, schema, model)
        if role.startswith("A/B Runner"):
            ab_calls.append({"role": role, "workspace": workspace, "type": type_name})

        async def _coro() -> dict[str, Any]:
            if "Reviewer" in role:
                return {
                    "description": {"scores": {"clarity": 3}, "suggestions": []},
                    "content": {"scores": {"conciseness": 3}, "suggestions": []},
                }
            return {"status": "ok", "output_path": None}

        return _coro()

    async def fake_parallel(items: list[Any], fn: Any) -> list[Any]:
        return list(await asyncio.gather(*(fn(item) for item in items)))

    async def fake_pipeline(items: list[Any], fn: Any) -> list[Any]:
        results: list[Any] = []
        for item in items:
            results.append(await fn(item))
        return results

    def fake_runner(cmd: list[str], cwd: Path) -> CommandResult:
        _ = cwd
        script = Path(cmd[1]).name
        if script == "validate_skill.py":
            return CommandResult(
                0,
                json.dumps({"valid": True, "validation_score": 0.9, "errors": []}),
                "",
            )
        if script == "score_review.py":
            return CommandResult(2, json.dumps({"overall_score": 72.0}), "")
        if script == "evaluate_quality_gates.py":
            out_path = Path(cmd[cmd.index("--output") + 1])
            payload = {
                "status": "FAIL",
                "can_persist": False,
                "failed_gates": ["static_review", "benchmark_integrity"],
            }
            out_path.write_text(json.dumps(payload), encoding="utf-8")
            return CommandResult(2, json.dumps(payload), "")
        raise AssertionError(f"Unexpected script: {script}")

    report = asyncio.run(
        run_skill_eval_workflow(
            {
                "skill_name": "demo-skill",
                "skill_dir": str(skill_dir),
                "eval_workspace": str(eval_ws),
                "eval_prompts": ["prompt 1", "prompt 2"],
            },
            agent_fn=fake_agent,
            parallel_fn=fake_parallel,
            pipeline_fn=fake_pipeline,
            phase_fn=lambda _: None,
            log_fn=lambda *_: None,
            command_runner=fake_runner,
        )
    )
    validate_skill_eval_report(report)
    assert len(ab_calls) == 4
    assert all(call["workspace"] == "branch" for call in ab_calls)
    assert report["status"] == "FAIL"
    assert report["can_persist"] is False
    assert report["failed_gates"] == ["static_review", "benchmark_integrity"]
    assert report["artifacts"]["benchmark_path"] is None


def test_workflows_never_import_modules_package() -> None:
    workflows_dir = Path(__file__).resolve().parent.parent / "workflows"
    py_files = sorted(workflows_dir.glob("*.py"))
    assert py_files
    for py_file in py_files:
        tree = ast.parse(py_file.read_text(encoding="utf-8"), filename=str(py_file))
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                for alias in node.names:
                    assert not alias.name.startswith("modules"), (
                        f"{py_file.name} must not import {alias.name}"
                    )
            elif isinstance(node, ast.ImportFrom) and node.module:
                assert not node.module.startswith("modules"), (
                    f"{py_file.name} must not import from {node.module}"
                )


def test_top_level_workflow_entrypoints_compile_and_run_in_foreign_workspace(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """验证顶层 .workflow 入口在外部空业务目录（不含 contracts/modules）下可编译并端到端运行。"""
    repo_root = Path(__file__).resolve().parent.parent
    biz_repo = tmp_path / "foreign-biz-app"
    biz_repo.mkdir()
    (biz_repo / "CODING_STANDARDS.md").write_text(
        "# Biz Standards\n- Never use bare except.\n", encoding="utf-8"
    )
    monkeypatch.chdir(biz_repo)

    seen_prompts: list[str] = []

    def fake_agent(
        prompt: str,
        *,
        schema: dict[str, Any],
        role: str,
        type_name: str = "research",
        workspace: str = "inherit",
        model: str | None = None,
    ) -> Any:
        _ = (schema, role, type_name, workspace, model)
        seen_prompts.append(prompt)

        async def _coro() -> dict[str, Any]:
            return {"skipped": False, "skip_reason": None, "findings": []}

        return _coro()

    async def fake_parallel(items: list[Any], fn: Any) -> list[Any]:
        return list(await asyncio.gather(*(fn(item) for item in items)))

    cr_entry = repo_root / "workflows" / "entrypoints" / "code_review.workflow"
    cr_code = compile(
        cr_entry.read_text(encoding="utf-8"),
        str(cr_entry),
        "exec",
        flags=ast.PyCF_ALLOW_TOP_LEVEL_AWAIT,
    )
    cr_globals: dict[str, Any] = {
        "__file__": str(cr_entry),
        "WORKSPACES": (str(biz_repo),),
        "args": {"fixed_point": "origin/main", "spec_source": None, "high_risk": False},
        "agent": fake_agent,
        "parallel": fake_parallel,
        "phase": lambda _: None,
        "log": lambda *_: None,
    }
    coro = eval(cr_code, cr_globals)
    assert coro is not None
    asyncio.run(coro)
    out = capsys.readouterr().out
    parsed = json.loads(out)
    assert parsed["status"] == "PASS"
    assert seen_prompts
    assert (
        "smell-baseline.md" in seen_prompts[0]
        or "Fowler Smell Baseline" in seen_prompts[0]
    )
    assert "Never use bare except." in seen_prompts[0]

    # 校验 skill_eval.workflow 同样可被 PyCF_ALLOW_TOP_LEVEL_AWAIT 编译通过
    se_entry = repo_root / "workflows" / "entrypoints" / "skill_eval.workflow"
    compile(
        se_entry.read_text(encoding="utf-8"),
        str(se_entry),
        "exec",
        flags=ast.PyCF_ALLOW_TOP_LEVEL_AWAIT,
    )


def test_skill_eval_workflow_real_scripts_end_to_end_with_grader_and_mirror(
    tmp_path: Path,
) -> None:
    """端到端实跑 4 个真实技能工程脚本（非 mock）：P4 8 维度打分 + P5 A/B 落盘与 Grader + P7 镜像报告。"""
    repo_root = Path(__file__).resolve().parent.parent
    biz_ws = tmp_path / "external-biz-repo"
    biz_ws.mkdir()
    skill_dir = tmp_path / "demo-real-skill"
    skill_dir.mkdir()
    (skill_dir / "SKILL.md").write_text(
        "---\n"
        "name: demo-real-skill\n"
        "description: Validates CSV rows and generates clean summaries. "
        "Use when checking CSV files or summarizing tabular reports.\n"
        "---\n\n"
        "# Demo Real Skill\n\n"
        "1. Read the CSV file.\n"
        "2. Validate required columns.\n"
        "3. Emit a summary report.\n",
        encoding="utf-8",
    )
    eval_ws = tmp_path / "eval-ws"
    reviewer_prompts: list[str] = []
    grader_roles: list[str] = []

    def fake_agent(
        prompt: str,
        *,
        schema: dict[str, Any],
        role: str,
        type_name: str = "research",
        workspace: str = "inherit",
        model: str | None = None,
    ) -> Any:
        _ = (schema, type_name, workspace, model)

        async def _coro() -> dict[str, Any]:
            if role.startswith("Skill Reviewer"):
                reviewer_prompts.append(prompt)
                return {
                    "description": {
                        "scores": {
                            "specificity": 5,
                            "trigger_term_quality": 5,
                            "completeness": 5,
                            "distinctiveness_conflict_risk": 5,
                        },
                        "suggestions": [],
                    },
                    "content": {
                        "scores": {
                            "conciseness": 5,
                            "actionability": 5,
                            "workflow_clarity": 5,
                            "progressive_disclosure": 5,
                        },
                        "suggestions": [],
                    },
                }
            if role.startswith("A/B Runner"):
                return {
                    "status": "ok",
                    "response": "Validated CSV rows and generated summary report.",
                    "output_path": None,
                    "duration_seconds": 1.2,
                    "tool_calls": 2,
                }
            if role.startswith("Grader"):
                grader_roles.append(role)
                return {
                    "expectations": [
                        {
                            "text": "Validates CSV rows",
                            "passed": True,
                            "evidence": "Output explicitly confirms CSV validation.",
                        }
                    ]
                }
            raise AssertionError(f"Unexpected role: {role}")

        return _coro()

    async def fake_parallel(items: list[Any], fn: Any) -> list[Any]:
        return list(await asyncio.gather(*(fn(item) for item in items)))

    async def fake_pipeline(items: list[Any], fn: Any) -> list[Any]:
        out: list[Any] = []
        for item in items:
            out.append(await fn(item))
        return out

    report = asyncio.run(
        run_skill_eval_workflow(
            {
                "skill_name": "demo-real-skill",
                "skill_dir": str(skill_dir),
                "eval_workspace": str(eval_ws),
                "eval_prompts": ["Validate sample.csv and summarize rows."],
                "eval_assertions": [["Validates CSV rows"]],
            },
            agent_fn=fake_agent,
            parallel_fn=fake_parallel,
            pipeline_fn=fake_pipeline,
            phase_fn=lambda _: None,
            log_fn=lambda *_: None,
            repo_root=repo_root,
            target_workspace=biz_ws,
        )
    )
    validate_skill_eval_report(report, repo_root=repo_root)
    assert reviewer_prompts
    for dim_id in (
        "specificity",
        "trigger_term_quality",
        "completeness",
        "distinctiveness_conflict_risk",
        "conciseness",
        "actionability",
        "workflow_clarity",
        "progressive_disclosure",
    ):
        assert dim_id in reviewer_prompts[0]
    assert len(grader_roles) == 2
    assert report["review_score"] is not None and report["review_score"] >= 85.0
    assert (eval_ws / "validation.json").is_file()
    assert (eval_ws / "review_score.json").is_file()
    assert (eval_ws / "benchmark.json").is_file()
    assert (eval_ws / "quality_gates_report.json").is_file()
    # 验证已镜像到 execution-gate 默认检索路径
    mirror_file = (
        biz_ws / ".scratch" / "skill-engineering" / "quality_gates_report.json"
    )
    assert mirror_file.is_file()


def test_workflow_stdlib_validation_fallback_without_jsonschema(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """无 jsonschema 时，两个编排模块的纯标准库回退校验仍能放行合法报告并拦截非法/伪造报告。"""
    import workflows.code_review_workflow as cr_mod
    import workflows.skill_eval_workflow as se_mod

    monkeypatch.setattr(cr_mod, "Draft202012Validator", None)
    monkeypatch.setattr(se_mod, "Draft202012Validator", None)

    valid_cr = build_code_review_report(
        fixed_point="main",
        spec_source=None,
        high_risk=False,
        standards_axis={"skipped": False, "skip_reason": None, "findings": []},
        spec_axis={"skipped": True, "skip_reason": "none", "findings": []},
    )
    validate_code_review_report(valid_cr)
    with pytest.raises(ValueError):
        validate_code_review_report({"fixed_point": "", "status": "BAD"})

    valid_se = build_skill_eval_report(
        skill_name="demo",
        skill_dir="skills/demo",
        review_score=90.0,
        validation_path="v.json",
        review_score_path="r.json",
        benchmark_path=None,
        trigger_eval_path=None,
        quality_gates_report_path="q.json",
        status="PASS",
        can_persist=True,
        failed_gates=[],
    )
    validate_skill_eval_report(valid_se)
    forged_se = dict(valid_se)
    forged_se["status"] = "FAIL"
    forged_se["failed_gates"] = ["static_review"]
    with pytest.raises(ValueError):
        validate_skill_eval_report(forged_se)


def test_validate_skill_windows_js_code_block_with_utf8_no_file_lock(
    tmp_path: Path,
) -> None:
    """P0-4 回归：validate_skill.py 在 Windows 下校验含中文注释的 JS 代码块不撞文件锁。"""
    import subprocess

    repo_root = Path(__file__).resolve().parent.parent
    val_script = (
        repo_root / "modules" / "skill-engineering" / "scripts" / "validate_skill.py"
    )
    skill_dir = tmp_path / "js-utf8-skill"
    skill_dir.mkdir()
    (skill_dir / "SKILL.md").write_text(
        "---\n"
        "name: js-utf8-skill\n"
        "description: Formats JS snippets cleanly. Use when formatting JavaScript examples.\n"
        "---\n\n"
        "# JS UTF-8 Skill\n\n"
        "```js\n"
        "// 中文注释测试\n"
        "const total = 1 + 2;\n"
        "console.log(total);\n"
        "```\n",
        encoding="utf-8",
    )
    proc = subprocess.run(
        [sys.executable, str(val_script), str(skill_dir), "--json"],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        check=False,
    )
    assert proc.returncode == 0, proc.stderr or proc.stdout
    data = json.loads(proc.stdout)
    assert data["valid"] is True
    assert data["errors"] == []
