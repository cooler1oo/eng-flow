"""Antigravity 原生双轴代码评审（Standards + Spec）run_workflow 编排脚本。

在 Antigravity `run_workflow` 中通过顶层入口 `workflows/entrypoints/code_review.workflow`
直接运行，或调用 `await execute_in_runtime(globals())`。
同时暴露纯 Python 可测的 Prompt 构造、确定性去重汇总与 Schema 强校验函数。
"""

from __future__ import annotations

import json
import os
from collections.abc import Awaitable, Callable, Mapping, Sequence
from pathlib import Path
from typing import Any

Draft202012Validator: Any
try:
    from jsonschema import (  # type: ignore[import-untyped]
        Draft202012Validator as _Draft202012Validator,
    )

    Draft202012Validator = _Draft202012Validator
except ImportError:
    Draft202012Validator = None

_FILE_PATH = globals().get("__file__")
REPO_ROOT = (
    Path(_FILE_PATH).resolve().parent.parent
    if isinstance(_FILE_PATH, str) and _FILE_PATH
    else Path.home() / ".gemini" / "config" / "plugins" / "eng-flow"
)
SCHEMA_REL_PATH = Path("contracts/schemas/code-review-report.schema.json")
SECURITY_CHECKLIST_REL_PATH = Path("contracts/checklists/security.md")
SMELL_BASELINE_REL_PATH = Path(
    "modules/build-and-verify/skills/code-review/references/smell-baseline.md"
)
CODING_STANDARDS_MAX_CHARS = 12000

SEVERITY_RANK: dict[str, int] = {"P0": 0, "P1": 1, "P2": 2}
BLOCKING_SEVERITIES: frozenset[str] = frozenset({"P0", "P1"})

AgentFn = Callable[..., Awaitable[dict[str, Any]]]
ParallelFn = Callable[
    [list[Any], Callable[[Any], Awaitable[Any]]], Awaitable[list[Any]]
]
PhaseFn = Callable[[str], None]
LogFn = Callable[..., None]


def _default_installed_plugin_root() -> Path:
    return Path.home() / ".gemini" / "config" / "plugins" / "eng-flow"


def resolve_plugin_root(
    args: Mapping[str, Any] | None = None,
    runtime_globals: Mapping[str, Any] | None = None,
    explicit: Path | None = None,
) -> Path:
    """解析插件资产根目录（schemas / checklists / references），与目标业务工作区解耦。"""
    if explicit is not None:
        return explicit.resolve()
    if args:
        raw_arg = args.get("plugin_root")
        if isinstance(raw_arg, (str, Path)) and str(raw_arg).strip():
            return Path(str(raw_arg).strip()).resolve()
    env_root = os.environ.get("ENG_FLOW_PLUGIN_ROOT", "").strip()
    if env_root:
        return Path(env_root).resolve()
    if runtime_globals:
        rt_file = runtime_globals.get("__file__")
        if isinstance(rt_file, str) and rt_file:
            cand = Path(rt_file).resolve().parent.parent
            if (cand / SCHEMA_REL_PATH).is_file():
                return cand
    if (REPO_ROOT / SCHEMA_REL_PATH).is_file():
        return REPO_ROOT.resolve()
    return _default_installed_plugin_root().resolve()


def resolve_target_workspace(
    args: Mapping[str, Any] | None = None,
    runtime_globals: Mapping[str, Any] | None = None,
    explicit: Path | None = None,
) -> Path:
    """解析被评审的目标业务项目工作区目录。"""
    if explicit is not None:
        return explicit.resolve()
    if args:
        raw_ws = args.get("target_workspace")
        if isinstance(raw_ws, (str, Path)) and str(raw_ws).strip():
            return Path(str(raw_ws).strip()).resolve()
    if runtime_globals:
        workspaces = runtime_globals.get("WORKSPACES")
        if isinstance(workspaces, (list, tuple)) and workspaces:
            first = str(workspaces[0]).strip()
            if first:
                return Path(first).resolve()
    return Path.cwd().resolve()


def _resolve_root(repo_root: Path | None) -> Path:
    return resolve_plugin_root(explicit=repo_root)


def load_code_review_schema(repo_root: Path | None = None) -> dict[str, Any]:
    schema_path = _resolve_root(repo_root) / SCHEMA_REL_PATH
    data: dict[str, Any] = json.loads(schema_path.read_text(encoding="utf-8"))
    return data


def build_axis_output_schema(repo_root: Path | None = None) -> dict[str, Any]:
    """复用 contracts/schemas/code-review-report.schema.json 中的 axis_report 定义。"""
    full_schema = load_code_review_schema(repo_root)
    return {
        "$schema": full_schema["$schema"],
        "$ref": "#/$defs/axis_report",
        "$defs": full_schema["$defs"],
    }


def load_security_checklist(repo_root: Path | None = None) -> str:
    checklist_path = _resolve_root(repo_root) / SECURITY_CHECKLIST_REL_PATH
    return checklist_path.read_text(encoding="utf-8").strip()


def load_smell_baseline(repo_root: Path | None = None) -> str | None:
    baseline_path = _resolve_root(repo_root) / SMELL_BASELINE_REL_PATH
    if not baseline_path.is_file():
        return None
    text = baseline_path.read_text(encoding="utf-8").strip()
    return text or None


def load_coding_standards(target_workspace: Path | None = None) -> str | None:
    if target_workspace is None:
        return None
    standards_path = target_workspace.resolve() / "CODING_STANDARDS.md"
    if not standards_path.is_file():
        return None
    text = standards_path.read_text(encoding="utf-8", errors="replace").strip()
    if not text:
        return None
    if len(text) > CODING_STANDARDS_MAX_CHARS:
        return text[:CODING_STANDARDS_MAX_CHARS] + "\n... [truncated]"
    return text


def build_standards_prompt(
    fixed_point: str,
    *,
    high_risk: bool = False,
    repo_root: Path | None = None,
    target_workspace: Path | None = None,
) -> str:
    """构造 Standards 只读评审子代理 Prompt，自动挂载安全清单、异味基线与目标仓库规范。"""
    ref = fixed_point.strip()
    if not ref:
        raise ValueError("fixed_point must be a non-empty string")
    plugin_root = _resolve_root(repo_root)
    checklist = load_security_checklist(plugin_root)
    smell_baseline = load_smell_baseline(plugin_root)
    coding_standards = load_coding_standards(target_workspace)
    risk_note = (
        "HIGH-RISK CHANGE: enforce every trust-boundary, auth, secret, and data-loss check strictly."
        if high_risk
        else "Standard risk level: check correctness, security baselines, and repo coding standards."
    )
    sections: list[str] = [
        f"Standards Code Review since `{ref}` (read-only).\n"
        f"{risk_note}\n"
        "Inspect `git diff` since the fixed point and return findings classified as P0/P1/P2.\n"
        "Use POSIX-style relative file paths and include concrete evidence.",
        "--- Mounted Security Checklist (contracts/checklists/security.md) ---\n"
        f"{checklist}",
    ]
    if smell_baseline:
        sections.append(
            "--- Mounted Fowler Smell Baseline (code-review/references/smell-baseline.md) ---\n"
            f"{smell_baseline}"
        )
    if coding_standards:
        sections.append(
            f"--- Target Repository CODING_STANDARDS.md ---\n{coding_standards}"
        )
    return "\n\n".join(sections) + "\n"


def build_spec_prompt(fixed_point: str, spec_source: str) -> str:
    """构造 Spec 只读评审子代理 Prompt。"""
    ref = fixed_point.strip()
    spec = spec_source.strip()
    if not ref:
        raise ValueError("fixed_point must be a non-empty string")
    if not spec:
        raise ValueError("spec_source must be a non-empty string")
    return (
        f"Spec Compliance Review since `{ref}` against `{spec}` (read-only).\n"
        "Verify every requirement, acceptance criterion, and edge case in the spec against the diff.\n"
        "Report missing requirements, behavioral drift, or scope violations as P0/P1/P2 findings.\n"
    )


def _normalize_file_path(raw_path: str) -> str:
    return raw_path.replace("\\", "/").strip()


def _normalize_finding(finding: Mapping[str, Any]) -> dict[str, Any]:
    severity = str(finding["severity"]).strip()
    if severity not in SEVERITY_RANK:
        raise ValueError(f"Unsupported finding severity: {severity!r}")
    file_path = _normalize_file_path(str(finding["file"]))
    line_raw = finding.get("line")
    line = int(line_raw) if isinstance(line_raw, int) else None
    rule = str(finding["rule"]).strip()
    summary = str(finding["summary"]).strip()
    normalized: dict[str, Any] = {
        "severity": severity,
        "file": file_path,
        "line": line,
        "rule": rule,
        "summary": summary,
    }
    evidence = finding.get("evidence")
    if isinstance(evidence, str) and evidence.strip():
        normalized["evidence"] = evidence.strip()
    return normalized


def deduplicate_findings(
    findings: Sequence[Mapping[str, Any]],
) -> list[dict[str, Any]]:
    """按 (file, line, rule) 确定性去重，冲突时保留最高严重级别并确定性排序。"""
    by_key: dict[tuple[str, int | None, str], dict[str, Any]] = {}
    for raw in findings:
        item = _normalize_finding(raw)
        key = (item["file"], item["line"], item["rule"])
        existing = by_key.get(key)
        if existing is None:
            by_key[key] = item
            continue
        if SEVERITY_RANK[item["severity"]] < SEVERITY_RANK[existing["severity"]]:
            if "evidence" not in item and "evidence" in existing:
                item["evidence"] = existing["evidence"]
            by_key[key] = item
        elif (
            SEVERITY_RANK[item["severity"]] == SEVERITY_RANK[existing["severity"]]
            and "evidence" not in existing
            and "evidence" in item
        ):
            existing["evidence"] = item["evidence"]

    return sorted(
        by_key.values(),
        key=lambda f: (
            SEVERITY_RANK[f["severity"]],
            f["file"],
            f["line"] if f["line"] is not None else -1,
            f["rule"],
            f["summary"],
        ),
    )


def _format_finding_brief(finding: Mapping[str, Any]) -> str:
    loc = (
        f"{finding['file']}:{finding['line']}"
        if finding.get("line") is not None
        else str(finding["file"])
    )
    return f"{finding['severity']}: {loc} [{finding['rule']}] {finding['summary']}"


def _normalize_axis(axis: Mapping[str, Any]) -> dict[str, Any]:
    skipped = bool(axis.get("skipped", False))
    skip_reason_raw = axis.get("skip_reason")
    skip_reason = (
        str(skip_reason_raw).strip()
        if isinstance(skip_reason_raw, str) and skip_reason_raw.strip()
        else None
    )
    raw_findings = axis.get("findings", [])
    findings = [] if skipped else deduplicate_findings(raw_findings)
    return {
        "skipped": skipped,
        "skip_reason": skip_reason,
        "findings": findings,
    }


def build_code_review_report(
    *,
    fixed_point: str,
    spec_source: str | None,
    high_risk: bool,
    standards_axis: Mapping[str, Any],
    spec_axis: Mapping[str, Any],
    repo_root: Path | None = None,
) -> dict[str, Any]:
    """汇总双轴评审结果、执行去重统计并强制通过 Schema 校验。"""
    ref = fixed_point.strip()
    if not ref:
        raise ValueError("fixed_point must be a non-empty string")
    norm_spec = (
        spec_source.strip()
        if isinstance(spec_source, str) and spec_source.strip()
        else None
    )

    standards = _normalize_axis(standards_axis)
    spec = _normalize_axis(spec_axis)

    all_findings = deduplicate_findings([*standards["findings"], *spec["findings"]])
    blocking = [f for f in all_findings if f["severity"] in BLOCKING_SEVERITIES]
    non_blocking = [f for f in all_findings if f["severity"] not in BLOCKING_SEVERITIES]

    report: dict[str, Any] = {
        "fixed_point": ref,
        "spec_source": norm_spec,
        "high_risk": bool(high_risk),
        "axes": {
            "standards": standards,
            "spec": spec,
        },
        "summary": {
            "blocking_count": len(blocking),
            "non_blocking_count": len(non_blocking),
            "worst_blocking": _format_finding_brief(blocking[0]) if blocking else None,
        },
        "status": "PASS" if not blocking else "CHANGES_REQUESTED",
    }
    validate_code_review_report(report, repo_root=repo_root)
    return report


def _validate_code_review_report_stdlib(report: Mapping[str, Any]) -> None:
    """无 jsonschema 时的纯标准库确定性结构校验回退。"""
    required_top = (
        "fixed_point",
        "spec_source",
        "high_risk",
        "axes",
        "summary",
        "status",
    )
    for key in required_top:
        if key not in report:
            raise ValueError(
                f"code-review-report schema violation at <root>: missing {key!r}"
            )
    if not isinstance(report["fixed_point"], str) or not report["fixed_point"].strip():
        raise ValueError(
            "code-review-report schema violation at fixed_point: must be non-empty string"
        )
    if report["spec_source"] is not None and not isinstance(report["spec_source"], str):
        raise ValueError(
            "code-review-report schema violation at spec_source: must be string or null"
        )
    if not isinstance(report["high_risk"], bool):
        raise ValueError(
            "code-review-report schema violation at high_risk: must be boolean"
        )
    if report["status"] not in ("PASS", "CHANGES_REQUESTED"):
        raise ValueError(
            f"code-review-report schema violation at status: invalid {report['status']!r}"
        )

    axes = report["axes"]
    if not isinstance(axes, Mapping):
        raise ValueError("code-review-report schema violation at axes: must be object")
    for axis_name in ("standards", "spec"):
        axis = axes.get(axis_name)
        if not isinstance(axis, Mapping):
            raise ValueError(
                f"code-review-report schema violation at axes.{axis_name}: must be object"
            )
        if not isinstance(axis.get("skipped"), bool):
            raise ValueError(
                f"code-review-report schema violation at axes.{axis_name}.skipped: must be boolean"
            )
        findings = axis.get("findings")
        if not isinstance(findings, list):
            raise ValueError(
                f"code-review-report schema violation at axes.{axis_name}.findings: must be array"
            )
        for idx, item in enumerate(findings):
            if not isinstance(item, Mapping):
                raise ValueError(
                    f"code-review-report schema violation at axes.{axis_name}.findings.{idx}: must be object"
                )
            if item.get("severity") not in SEVERITY_RANK:
                raise ValueError(
                    f"code-review-report schema violation at axes.{axis_name}.findings.{idx}.severity"
                )
            for req_f in ("file", "rule", "summary"):
                if (
                    not isinstance(item.get(req_f), str)
                    or not str(item.get(req_f)).strip()
                ):
                    raise ValueError(
                        f"code-review-report schema violation at axes.{axis_name}.findings.{idx}.{req_f}"
                    )
            line_val = item.get("line")
            if line_val is not None and (
                isinstance(line_val, bool)
                or not isinstance(line_val, int)
                or line_val < 1
            ):
                raise ValueError(
                    f"code-review-report schema violation at axes.{axis_name}.findings.{idx}.line"
                )

    summary = report["summary"]
    if not isinstance(summary, Mapping):
        raise ValueError(
            "code-review-report schema violation at summary: must be object"
        )
    for cnt_key in ("blocking_count", "non_blocking_count"):
        val = summary.get(cnt_key)
        if isinstance(val, bool) or not isinstance(val, int) or val < 0:
            raise ValueError(
                f"code-review-report schema violation at summary.{cnt_key}: must be non-negative int"
            )
    wb = summary.get("worst_blocking")
    if wb is not None and not isinstance(wb, str):
        raise ValueError(
            "code-review-report schema violation at summary.worst_blocking: must be string or null"
        )


def validate_code_review_report(
    report: Mapping[str, Any],
    *,
    repo_root: Path | None = None,
) -> None:
    """按 contracts/schemas/code-review-report.schema.json 强校验并核验语义一致性。"""
    if Draft202012Validator is not None:
        schema = load_code_review_schema(repo_root)
        validator = Draft202012Validator(schema)
        errors = sorted(validator.iter_errors(dict(report)), key=lambda e: list(e.path))
        if errors:
            first = errors[0]
            path = ".".join(str(p) for p in first.path) or "<root>"
            raise ValueError(
                f"code-review-report schema violation at {path}: {first.message}"
            )
    else:
        _validate_code_review_report_stdlib(report)

    summary = report["summary"]
    blocking_count = int(summary["blocking_count"])
    status = report["status"]
    expected_status = "PASS" if blocking_count == 0 else "CHANGES_REQUESTED"
    if status != expected_status:
        raise ValueError(
            f"Inconsistent status={status!r} for blocking_count={blocking_count} "
            f"(expected {expected_status!r})"
        )
    if blocking_count > 0 and not summary["worst_blocking"]:
        raise ValueError("worst_blocking must be non-null when blocking_count > 0")
    if blocking_count == 0 and summary["worst_blocking"] is not None:
        raise ValueError("worst_blocking must be null when blocking_count == 0")


async def run_code_review_workflow(
    args: Mapping[str, Any],
    *,
    agent_fn: AgentFn,
    parallel_fn: ParallelFn,
    phase_fn: PhaseFn,
    log_fn: LogFn,
    repo_root: Path | None = None,
    target_workspace: Path | None = None,
) -> dict[str, Any]:
    """执行原生双轴代码评审编排：并发调度 Standards 与 Spec 只读子代理并强校验输出。"""
    plugin_root = resolve_plugin_root(args=args, explicit=repo_root)
    target_ws = resolve_target_workspace(args=args, explicit=target_workspace)

    fixed_point = str(args.get("fixed_point", "")).strip()
    if not fixed_point:
        raise ValueError("args.fixed_point is required")
    spec_source_raw = args.get("spec_source")
    spec_source = (
        str(spec_source_raw).strip()
        if isinstance(spec_source_raw, str) and spec_source_raw.strip()
        else None
    )
    high_risk = bool(args.get("high_risk", False))
    reviewer_type = (
        str(args.get("reviewer_type_name") or "research").strip() or "research"
    )
    axis_schema = build_axis_output_schema(plugin_root)

    phase_fn("Two-Axis Review")
    tasks: list[tuple[str, str, str]] = [
        (
            "standards",
            "Standards Reviewer",
            build_standards_prompt(
                fixed_point,
                high_risk=high_risk,
                repo_root=plugin_root,
                target_workspace=target_ws,
            ),
        )
    ]
    if spec_source is not None:
        tasks.append(
            (
                "spec",
                "Spec Reviewer",
                build_spec_prompt(fixed_point, spec_source),
            )
        )

    results = await parallel_fn(
        tasks,
        lambda item: agent_fn(
            item[2],
            schema=axis_schema,
            role=item[1],
            type_name=reviewer_type,
            workspace="inherit",
        ),
    )
    result_by_axis = {tasks[idx][0]: results[idx] for idx in range(len(tasks))}

    standards_axis = result_by_axis["standards"]
    spec_axis = result_by_axis.get(
        "spec",
        {
            "skipped": True,
            "skip_reason": "No spec_source provided",
            "findings": [],
        },
    )

    phase_fn("Aggregate & Validate")
    report = build_code_review_report(
        fixed_point=fixed_point,
        spec_source=spec_source,
        high_risk=high_risk,
        standards_axis=standards_axis,
        spec_axis=spec_axis,
        repo_root=plugin_root,
    )
    log_fn(
        f"Code review finished: status={report['status']}, "
        f"blocking={report['summary']['blocking_count']}, "
        f"non_blocking={report['summary']['non_blocking_count']}"
    )
    return report


async def execute_in_runtime(runtime_globals: Mapping[str, Any]) -> dict[str, Any]:
    """对接 Antigravity `run_workflow` 注入的全局原语执行双轴代码评审。"""
    wf_args = runtime_globals.get("args") or {}
    plugin_root = resolve_plugin_root(args=wf_args, runtime_globals=runtime_globals)
    target_ws = resolve_target_workspace(args=wf_args, runtime_globals=runtime_globals)
    return await run_code_review_workflow(
        wf_args,
        agent_fn=runtime_globals["agent"],
        parallel_fn=runtime_globals["parallel"],
        phase_fn=runtime_globals["phase"],
        log_fn=runtime_globals["log"],
        repo_root=plugin_root,
        target_workspace=target_ws,
    )
