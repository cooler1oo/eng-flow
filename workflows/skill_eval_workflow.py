"""Antigravity 原生技能工程 P4~P7 评测发布 run_workflow 编排脚本。

串联 P4（validate_skill.py + 独立 Reviewer 子代理 + score_review.py）、
P5（A/B 隔离评测落盘 + Grader 评分 + aggregate_benchmark.py）与
P7（evaluate_quality_gates.py + 镜像报告到 execution-gate 检索路径），
输出并强校验符合 `contracts/schemas/skill-eval-pipeline.schema.json` 的报告。
不反向导入 `modules/` 业务代码，仅通过子进程调用脚本。
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
from collections.abc import Awaitable, Callable, Mapping, Sequence
from dataclasses import dataclass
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
SCHEMA_REL_PATH = Path("contracts/schemas/skill-eval-pipeline.schema.json")
SKILL_SCRIPTS_REL_DIR = Path("modules/skill-engineering/scripts")
DEFAULT_RUBRICS_REL_DIR = Path(
    "modules/skill-engineering/skills/skill-optimizer/references"
)

REVIEWER_JUDGE_SCHEMA: dict[str, Any] = {
    "type": "object",
    "additionalProperties": False,
    "required": ["description", "content"],
    "properties": {
        "description": {
            "type": "object",
            "required": ["scores"],
            "properties": {
                "scores": {
                    "type": "object",
                    "additionalProperties": {
                        "anyOf": [
                            {"type": "number", "minimum": 1, "maximum": 5},
                            {
                                "type": "object",
                                "required": ["score"],
                                "properties": {
                                    "score": {
                                        "type": "number",
                                        "minimum": 1,
                                        "maximum": 5,
                                    },
                                    "reasoning": {"type": "string"},
                                },
                            },
                        ]
                    },
                },
                "suggestions": {
                    "type": "array",
                    "items": {"type": "string"},
                },
            },
        },
        "content": {
            "type": "object",
            "required": ["scores"],
            "properties": {
                "scores": {
                    "type": "object",
                    "additionalProperties": {
                        "anyOf": [
                            {"type": "number", "minimum": 1, "maximum": 5},
                            {
                                "type": "object",
                                "required": ["score"],
                                "properties": {
                                    "score": {
                                        "type": "number",
                                        "minimum": 1,
                                        "maximum": 5,
                                    },
                                    "reasoning": {"type": "string"},
                                },
                            },
                        ]
                    },
                },
                "suggestions": {
                    "type": "array",
                    "items": {"type": "string"},
                },
            },
        },
    },
}

AB_EVAL_SCHEMA: dict[str, Any] = {
    "type": "object",
    "required": ["status"],
    "properties": {
        "status": {"type": "string"},
        "response": {"type": ["string", "null"]},
        "output_path": {"type": ["string", "null"]},
        "duration_seconds": {"type": ["number", "null"]},
        "tool_calls": {"type": ["integer", "null"]},
    },
}

GRADER_SCHEMA: dict[str, Any] = {
    "type": "object",
    "required": ["expectations"],
    "properties": {
        "expectations": {
            "type": "array",
            "minItems": 1,
            "items": {
                "type": "object",
                "required": ["text", "passed", "evidence"],
                "properties": {
                    "text": {"type": "string"},
                    "passed": {"type": "boolean"},
                    "evidence": {"type": "string"},
                },
            },
        }
    },
}


@dataclass(frozen=True)
class CommandResult:
    returncode: int
    stdout: str
    stderr: str


CommandRunner = Callable[[list[str], Path], CommandResult]
AgentFn = Callable[..., Awaitable[dict[str, Any]]]
ParallelFn = Callable[
    [list[Any], Callable[[Any], Awaitable[Any]]], Awaitable[list[Any]]
]
PipelineFn = Callable[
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
    """解析插件资产根目录（schemas / rubrics / skill-engineering scripts）。"""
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
    """解析目标业务工作区目录（用于同步 quality_gates_report.json 供硬闸门消费）。"""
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


def _script_path(script_name: str, repo_root: Path | None = None) -> str:
    return (_resolve_root(repo_root) / SKILL_SCRIPTS_REL_DIR / script_name).as_posix()


def _to_posix(value: str | Path) -> str:
    return Path(value).as_posix()


def load_skill_eval_schema(repo_root: Path | None = None) -> dict[str, Any]:
    schema_path = _resolve_root(repo_root) / SCHEMA_REL_PATH
    data: dict[str, Any] = json.loads(schema_path.read_text(encoding="utf-8"))
    return data


def load_rubric_specs(
    repo_root: Path | None = None,
    rubrics_dir: Path | None = None,
) -> tuple[dict[str, Any] | None, dict[str, Any] | None]:
    """加载 description.json 与 content.json 评分维度与锚点。"""
    base = (
        rubrics_dir.resolve()
        if rubrics_dir is not None
        else _resolve_root(repo_root) / DEFAULT_RUBRICS_REL_DIR
    )
    desc_path = base / "rubrics" / "description.json"
    content_path = base / "rubrics" / "content.json"
    desc = (
        json.loads(desc_path.read_text(encoding="utf-8"))
        if desc_path.is_file()
        else None
    )
    content = (
        json.loads(content_path.read_text(encoding="utf-8"))
        if content_path.is_file()
        else None
    )
    return desc, content


def build_reviewer_judge_schema(
    repo_root: Path | None = None,
    rubrics_dir: Path | None = None,
) -> dict[str, Any]:
    """基于真实 rubric 维度 ID 动态构造 Reviewer 输出 JSON Schema。"""
    desc_rubric, content_rubric = load_rubric_specs(repo_root, rubrics_dir)
    if not desc_rubric or not content_rubric:
        return REVIEWER_JUDGE_SCHEMA

    score_entry_schema: dict[str, Any] = {
        "anyOf": [
            {"type": "number", "minimum": 1, "maximum": 5},
            {
                "type": "object",
                "required": ["score"],
                "properties": {
                    "score": {"type": "number", "minimum": 1, "maximum": 5},
                    "reasoning": {"type": "string"},
                },
            },
        ]
    }

    def _section_schema(rubric: Mapping[str, Any]) -> dict[str, Any]:
        dim_ids = [str(d["id"]) for d in rubric.get("dimensions", []) if d.get("id")]
        return {
            "type": "object",
            "required": ["scores"],
            "properties": {
                "scores": {
                    "type": "object",
                    "required": dim_ids,
                    "properties": {did: score_entry_schema for did in dim_ids},
                    "additionalProperties": False,
                },
                "suggestions": {"type": "array", "items": {"type": "string"}},
            },
        }

    return {
        "type": "object",
        "additionalProperties": False,
        "required": ["description", "content"],
        "properties": {
            "description": _section_schema(desc_rubric),
            "content": _section_schema(content_rubric),
        },
    }


def _format_rubric_section(title: str, rubric: Mapping[str, Any] | None) -> str:
    if not rubric:
        return ""
    lines = [f"### {title} Rubric (scale 1..5)"]
    for dim in rubric.get("dimensions", []):
        did = dim.get("id", "")
        name = dim.get("name", did)
        weight = dim.get("weight", 0)
        question = dim.get("question", "")
        lines.append(f"- `{did}` ({name}, weight={weight}): {question}")
        for entry in dim.get("scores", []):
            if entry.get("score") in (1, 3, 5):
                lines.append(f"  - {entry['score']}: {entry.get('anchor', '')}")
    return "\n".join(lines)


def build_reviewer_prompt(
    skill_name: str,
    skill_dir: Path,
    val_data: Mapping[str, Any],
    *,
    repo_root: Path | None = None,
    rubrics_dir: Path | None = None,
) -> str:
    """构造带真实 8 维度 ID 与评分锚点的独立 Reviewer Prompt。"""
    desc_rubric, content_rubric = load_rubric_specs(repo_root, rubrics_dir)
    parts = [
        f"Independent static rubric review for skill `{skill_name}` at `{skill_dir.as_posix()}`.",
        f"Deterministic validation summary: valid={val_data.get('valid')}, "
        f"errors={len(val_data.get('errors', []))}.",
        "Read the target SKILL.md and score EVERY required dimension ID objectively (1..5).",
    ]
    desc_text = _format_rubric_section("Description", desc_rubric)
    content_text = _format_rubric_section("Content", content_rubric)
    if desc_text:
        parts.append(desc_text)
    if content_text:
        parts.append(content_text)
    return "\n\n".join(parts) + "\n"


def run_subprocess(cmd: list[str], cwd: Path) -> CommandResult:
    completed = subprocess.run(
        cmd,
        cwd=str(cwd),
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        check=False,
    )
    return CommandResult(
        returncode=completed.returncode,
        stdout=completed.stdout,
        stderr=completed.stderr,
    )


def build_validate_command(
    skill_dir: str | Path, *, repo_root: Path | None = None
) -> list[str]:
    return [
        sys.executable,
        _script_path("validate_skill.py", repo_root),
        _to_posix(skill_dir),
        "--json",
    ]


def build_score_review_command(
    validation_path: str | Path,
    judge_path: str | Path,
    *,
    rubrics_dir: str | Path | None = None,
    threshold: float = 85.0,
    repo_root: Path | None = None,
) -> list[str]:
    cmd = [
        sys.executable,
        _script_path("score_review.py", repo_root),
        _to_posix(validation_path),
        _to_posix(judge_path),
        "--threshold",
        str(threshold),
    ]
    if rubrics_dir is not None:
        cmd.extend(["--rubrics-dir", _to_posix(rubrics_dir)])
    return cmd


def build_aggregate_command(
    benchmark_dir: str | Path,
    *,
    output_path: str | Path,
    skill_name: str | None = None,
    skill_dir: str | Path | None = None,
    evals_file: str | Path | None = None,
    run_metadata_path: str | Path | None = None,
    candidate_config: str | None = None,
    baseline_config: str | None = None,
    repo_root: Path | None = None,
) -> list[str]:
    cmd = [
        sys.executable,
        _script_path("aggregate_benchmark.py", repo_root),
        _to_posix(benchmark_dir),
        "--output",
        _to_posix(output_path),
    ]
    if skill_name:
        cmd.extend(["--skill-name", skill_name])
    if skill_dir is not None:
        cmd.extend(["--skill-path", _to_posix(skill_dir)])
    if evals_file is not None:
        cmd.extend(["--evals-file", _to_posix(evals_file)])
    if run_metadata_path is not None:
        cmd.extend(["--run-metadata", _to_posix(run_metadata_path)])
    if candidate_config:
        cmd.extend(["--candidate-config", candidate_config])
    if baseline_config:
        cmd.extend(["--baseline-config", baseline_config])
    return cmd


def build_quality_gates_command(
    *,
    review_path: str | Path | None,
    benchmark_path: str | Path | None,
    trigger_eval_path: str | Path | None,
    output_path: str | Path,
    repo_root: Path | None = None,
) -> list[str]:
    cmd = [
        sys.executable,
        _script_path("evaluate_quality_gates.py", repo_root),
        "--output",
        _to_posix(output_path),
    ]
    if review_path is not None:
        cmd.extend(["--review", _to_posix(review_path)])
    if benchmark_path is not None:
        cmd.extend(["--benchmark", _to_posix(benchmark_path)])
    if trigger_eval_path is not None:
        cmd.extend(["--trigger-eval", _to_posix(trigger_eval_path)])
    return cmd


def build_skill_eval_report(
    *,
    skill_name: str,
    skill_dir: str | Path,
    review_score: float | None,
    validation_path: str | Path,
    review_score_path: str | Path,
    benchmark_path: str | Path | None,
    trigger_eval_path: str | Path | None,
    quality_gates_report_path: str | Path,
    status: str,
    can_persist: bool,
    failed_gates: Sequence[str],
    repo_root: Path | None = None,
) -> dict[str, Any]:
    """构造技能评测流水线最终契约报告并强校验（Fail-Closed）。"""
    report: dict[str, Any] = {
        "skill_name": skill_name.strip(),
        "skill_dir": _to_posix(skill_dir),
        "review_score": float(review_score) if review_score is not None else None,
        "artifacts": {
            "validation_path": _to_posix(validation_path),
            "review_score_path": _to_posix(review_score_path),
            "benchmark_path": (
                _to_posix(benchmark_path) if benchmark_path is not None else None
            ),
            "trigger_eval_path": (
                _to_posix(trigger_eval_path) if trigger_eval_path is not None else None
            ),
            "quality_gates_report_path": _to_posix(quality_gates_report_path),
        },
        "status": status,
        "can_persist": bool(can_persist),
        "failed_gates": [str(g) for g in failed_gates],
    }
    validate_skill_eval_report(report, repo_root=repo_root)
    return report


def _validate_skill_eval_report_stdlib(report: Mapping[str, Any]) -> None:
    """无 jsonschema 时的纯标准库确定性结构校验回退。"""
    required_top = (
        "skill_name",
        "skill_dir",
        "review_score",
        "artifacts",
        "status",
        "can_persist",
        "failed_gates",
    )
    for key in required_top:
        if key not in report:
            raise ValueError(
                f"skill-eval-pipeline schema violation at <root>: missing {key!r}"
            )
    for str_key in ("skill_name", "skill_dir"):
        if not isinstance(report[str_key], str) or not report[str_key].strip():
            raise ValueError(
                f"skill-eval-pipeline schema violation at {str_key}: must be non-empty string"
            )
    rs = report["review_score"]
    if rs is not None and (isinstance(rs, bool) or not isinstance(rs, (int, float))):
        raise ValueError(
            "skill-eval-pipeline schema violation at review_score: must be number or null"
        )
    if report["status"] not in ("PASS", "FAIL", "BLOCKED", "PARTIAL PASS"):
        raise ValueError(
            f"skill-eval-pipeline schema violation at status: invalid {report['status']!r}"
        )
    if not isinstance(report["can_persist"], bool):
        raise ValueError(
            "skill-eval-pipeline schema violation at can_persist: must be boolean"
        )
    if not isinstance(report["failed_gates"], list) or not all(
        isinstance(g, str) for g in report["failed_gates"]
    ):
        raise ValueError(
            "skill-eval-pipeline schema violation at failed_gates: must be string array"
        )
    artifacts = report["artifacts"]
    if not isinstance(artifacts, Mapping):
        raise ValueError(
            "skill-eval-pipeline schema violation at artifacts: must be object"
        )
    for req_art in (
        "validation_path",
        "review_score_path",
        "quality_gates_report_path",
    ):
        if (
            not isinstance(artifacts.get(req_art), str)
            or not str(artifacts.get(req_art)).strip()
        ):
            raise ValueError(
                f"skill-eval-pipeline schema violation at artifacts.{req_art}"
            )
    for opt_art in ("benchmark_path", "trigger_eval_path"):
        val = artifacts.get(opt_art)
        if val is not None and not isinstance(val, str):
            raise ValueError(
                f"skill-eval-pipeline schema violation at artifacts.{opt_art}"
            )


def validate_skill_eval_report(
    report: Mapping[str, Any],
    *,
    repo_root: Path | None = None,
) -> None:
    """按 contracts/schemas/skill-eval-pipeline.schema.json 强校验并防伪造 can_persist。"""
    if Draft202012Validator is not None:
        schema = load_skill_eval_schema(repo_root)
        validator = Draft202012Validator(schema)
        errors = sorted(validator.iter_errors(dict(report)), key=lambda e: list(e.path))
        if errors:
            first = errors[0]
            path = ".".join(str(p) for p in first.path) or "<root>"
            raise ValueError(
                f"skill-eval-pipeline schema violation at {path}: {first.message}"
            )
    else:
        _validate_skill_eval_report_stdlib(report)

    status = report["status"]
    can_persist = report["can_persist"]
    failed_gates = report["failed_gates"]
    if can_persist and (status != "PASS" or len(failed_gates) > 0):
        raise ValueError(
            "Fail-closed violation: can_persist=True requires status='PASS' "
            "and empty failed_gates"
        )
    if status == "PASS" and len(failed_gates) > 0:
        raise ValueError(
            "Inconsistent report: status='PASS' with non-empty failed_gates"
        )


def _parse_json_output(raw: str, label: str) -> dict[str, Any]:
    try:
        parsed = json.loads(raw)
    except json.JSONDecodeError as exc:
        raise ValueError(f"{label} did not produce valid JSON: {exc}") from exc
    if not isinstance(parsed, dict):
        raise ValueError(f"{label} JSON output must be an object")
    return parsed


def _write_json(path: Path, payload: Mapping[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        json.dumps(payload, indent=2, ensure_ascii=False) + "\n",
        encoding="utf-8",
    )


def _assertions_for_eval(
    raw_assertions: Any, eval_idx: int, prompt_text: str
) -> list[str]:
    if isinstance(raw_assertions, Mapping):
        for key in (f"eval-{eval_idx}", str(eval_idx)):
            val = raw_assertions.get(key)
            if isinstance(val, list) and val:
                return [str(x) for x in val if str(x).strip()]
    elif isinstance(raw_assertions, list):
        if len(raw_assertions) >= eval_idx and isinstance(
            raw_assertions[eval_idx - 1], list
        ):
            return [str(x) for x in raw_assertions[eval_idx - 1] if str(x).strip()]
        if all(isinstance(x, str) for x in raw_assertions) and raw_assertions:
            return [str(x) for x in raw_assertions if str(x).strip()]
    return [f"Response directly and accurately completes the task: {prompt_text[:160]}"]


async def run_skill_eval_workflow(
    args: Mapping[str, Any],
    *,
    agent_fn: AgentFn,
    parallel_fn: ParallelFn,
    pipeline_fn: PipelineFn,
    phase_fn: PhaseFn,
    log_fn: LogFn,
    repo_root: Path | None = None,
    target_workspace: Path | None = None,
    command_runner: CommandRunner | None = None,
) -> dict[str, Any]:
    """串联执行 P4、P5、P7 技能评测与发布门禁编排。"""
    root = resolve_plugin_root(args=args, explicit=repo_root)
    target_ws = resolve_target_workspace(args=args, explicit=target_workspace)
    runner = command_runner or run_subprocess

    skill_name = str(args.get("skill_name", "")).strip()
    skill_dir_raw = str(args.get("skill_dir", "")).strip()
    eval_ws_raw = str(args.get("eval_workspace", "")).strip()
    if not skill_name or not skill_dir_raw or not eval_ws_raw:
        raise ValueError(
            "args.skill_name, args.skill_dir, args.eval_workspace are required"
        )

    skill_dir = Path(skill_dir_raw)
    eval_ws = Path(eval_ws_raw)
    eval_ws.mkdir(parents=True, exist_ok=True)

    validation_path = eval_ws / "validation.json"
    judge_path = eval_ws / "judge.json"
    review_score_path = eval_ws / "review_score.json"
    benchmark_path: Path | None = eval_ws / "benchmark.json"
    quality_gates_report_path = eval_ws / "quality_gates_report.json"

    trigger_eval_raw = args.get("trigger_eval_path")
    trigger_eval_path = Path(str(trigger_eval_raw)) if trigger_eval_raw else None
    benchmark_dir_raw = args.get("benchmark_dir")
    benchmark_dir = (
        Path(str(benchmark_dir_raw)) if benchmark_dir_raw else eval_ws / "iteration-1"
    )
    rubrics_dir_raw = args.get("rubrics_dir")
    rubrics_dir = Path(str(rubrics_dir_raw)) if rubrics_dir_raw else None
    effective_rubrics_dir = (
        rubrics_dir
        if rubrics_dir is not None
        else (
            root / DEFAULT_RUBRICS_REL_DIR
            if (root / DEFAULT_RUBRICS_REL_DIR / "config.json").is_file()
            else None
        )
    )
    evals_file_raw = args.get("evals_file")
    evals_file = Path(str(evals_file_raw)) if evals_file_raw else None
    run_metadata_raw = args.get("run_metadata_path")
    run_metadata_path = Path(str(run_metadata_raw)) if run_metadata_raw else None
    threshold = float(args.get("threshold", 85.0))
    reviewer_type = (
        str(args.get("reviewer_type_name") or "research").strip() or "research"
    )

    state: dict[str, Any] = {"review_score": None, "benchmark_generated": False}

    async def _run_p4() -> None:
        phase_fn("P4 Static Validation & Independent Review")
        val_cmd = build_validate_command(skill_dir, repo_root=root)
        val_res = runner(val_cmd, root)
        val_data = _parse_json_output(val_res.stdout, "validate_skill.py")
        _write_json(validation_path, val_data)

        judge_schema = build_reviewer_judge_schema(root, effective_rubrics_dir)
        reviewer_prompt = build_reviewer_prompt(
            skill_name,
            skill_dir,
            val_data,
            repo_root=root,
            rubrics_dir=effective_rubrics_dir,
        )
        judge_data = await agent_fn(
            reviewer_prompt,
            schema=judge_schema,
            role=f"Skill Reviewer ({skill_name})",
            type_name=reviewer_type,
            workspace="inherit",
        )
        _write_json(judge_path, judge_data)

        score_cmd = build_score_review_command(
            validation_path,
            judge_path,
            rubrics_dir=effective_rubrics_dir,
            threshold=threshold,
            repo_root=root,
        )
        score_res = runner(score_cmd, root)
        score_data = _parse_json_output(score_res.stdout, "score_review.py")
        _write_json(review_score_path, score_data)
        overall = score_data.get("overall_score")
        state["review_score"] = float(overall) if overall is not None else None
        log_fn(f"P4 completed: review_score={state['review_score']}")

    async def _run_p5() -> None:
        nonlocal benchmark_path
        phase_fn("P5 Isolated A/B Benchmark & Aggregation")
        eval_prompts = args.get("eval_prompts")
        if isinstance(eval_prompts, list) and eval_prompts:
            ab_tasks: list[tuple[int, str, str, str]] = []
            for idx, prompt_text in enumerate(eval_prompts, start=1):
                ab_tasks.append((idx, f"eval-{idx}", "with_skill", str(prompt_text)))
                ab_tasks.append((idx, f"eval-{idx}", "without_skill", str(prompt_text)))

            ab_results = await parallel_fn(
                ab_tasks,
                lambda item: agent_fn(
                    f"[{item[1]} / {item[2]}] Execute isolated benchmark task for `{skill_name}` "
                    f"({'use' if item[2] == 'with_skill' else 'do NOT use'} skill at `{skill_dir.as_posix()}`).\n"
                    f"Task: {item[3]}\n"
                    "Return your complete deliverable inside the `response` field of `finish` "
                    "(the ephemeral branch workspace is deleted on exit).",
                    schema=AB_EVAL_SCHEMA,
                    role=f"A/B Runner {item[1]} {item[2]}",
                    type_name="self",
                    workspace="branch",
                ),
            )

            # 仅当 A/B 代理实际带回 response 时落盘并触发 Grader，防止空壳分支伪造绿灯
            grader_jobs: list[tuple[int, str, str, str, str, Path]] = []
            for task_item, res in zip(ab_tasks, ab_results, strict=True):
                idx, eval_id, config_name, prompt_text = task_item
                resp_text = (
                    str(res.get("response") or "").strip()
                    if isinstance(res, Mapping)
                    else ""
                )
                if not resp_text:
                    continue
                run_dir = benchmark_dir / eval_id / config_name / "run-1"
                out_dir = run_dir / "outputs"
                out_dir.mkdir(parents=True, exist_ok=True)
                (out_dir / "response.md").write_text(resp_text + "\n", encoding="utf-8")
                timing_payload: dict[str, Any] = {
                    "total_duration_seconds": (
                        float(res["duration_seconds"])
                        if isinstance(res, Mapping)
                        and isinstance(res.get("duration_seconds"), (int, float))
                        else 1.0
                    ),
                }
                if isinstance(res, Mapping) and isinstance(res.get("tool_calls"), int):
                    timing_payload["total_tool_calls"] = int(res["tool_calls"])
                _write_json(run_dir / "timing.json", timing_payload)
                grader_jobs.append(
                    (idx, eval_id, config_name, prompt_text, resp_text, run_dir)
                )

            if grader_jobs:
                raw_assertions = args.get("eval_assertions")
                grader_results = await parallel_fn(
                    grader_jobs,
                    lambda job: agent_fn(
                        f"Grade `{job[1]}` ({job[2]}) response against assertions (read-only).\n"
                        f"Assertions:\n"
                        + "\n".join(
                            f"- {a}"
                            for a in _assertions_for_eval(
                                raw_assertions, job[0], job[3]
                            )
                        )
                        + f"\n\nResponse:\n{job[4][:8000]}\n",
                        schema=GRADER_SCHEMA,
                        role=f"Grader {job[1]} {job[2]}",
                        type_name=reviewer_type,
                        workspace="inherit",
                    ),
                )
                for job, grade in zip(grader_jobs, grader_results, strict=True):
                    _idx, _eval_id, config_name, _prompt_text, _resp, run_dir = job
                    raw_exps = (
                        grade.get("expectations", [])
                        if isinstance(grade, Mapping)
                        else []
                    )
                    expectations: list[dict[str, Any]] = []
                    for exp in raw_exps:
                        if isinstance(exp, Mapping):
                            expectations.append(
                                {
                                    "text": str(exp.get("text", "")),
                                    "passed": bool(exp.get("passed", False)),
                                    "evidence": str(exp.get("evidence", "")),
                                }
                            )
                    total = len(expectations)
                    passed = sum(1 for e in expectations if e["passed"])
                    failed = total - passed
                    grading_payload = {
                        "configuration": config_name,
                        "expectations": expectations,
                        "summary": {
                            "passed": passed,
                            "failed": failed,
                            "total": total,
                            "pass_rate": round(passed / total, 4) if total > 0 else 0.0,
                        },
                    }
                    _write_json(run_dir / "grading.json", grading_payload)

        if benchmark_dir.is_dir():
            assert benchmark_path is not None
            agg_cmd = build_aggregate_command(
                benchmark_dir,
                output_path=benchmark_path,
                skill_name=skill_name,
                skill_dir=skill_dir,
                evals_file=evals_file,
                run_metadata_path=run_metadata_path,
                candidate_config=args.get("candidate_config"),
                baseline_config=args.get("baseline_config"),
                repo_root=root,
            )
            agg_res = runner(agg_cmd, root)
            state["benchmark_generated"] = benchmark_path.exists()
            log_fn(f"P5 completed: aggregate exit={agg_res.returncode}")
        else:
            benchmark_path = None
            log_fn(f"P5 skipped aggregation: benchmark_dir not found ({benchmark_dir})")

    async def _run_p7() -> None:
        phase_fn("P7 Release Quality Gates")
        gate_cmd = build_quality_gates_command(
            review_path=review_score_path,
            benchmark_path=benchmark_path,
            trigger_eval_path=trigger_eval_path,
            output_path=quality_gates_report_path,
            repo_root=root,
        )
        gate_res = runner(gate_cmd, root)
        if quality_gates_report_path.exists():
            gate_data = _parse_json_output(
                quality_gates_report_path.read_text(encoding="utf-8"),
                "quality_gates_report.json",
            )
        else:
            gate_data = _parse_json_output(gate_res.stdout, "evaluate_quality_gates.py")
            _write_json(quality_gates_report_path, gate_data)
        # 同步镜像到 execution-gate 默认检索路径，确保 SKILL_RELEASE_GATE 可直接消费
        if target_ws.is_dir() and target_ws.resolve() != eval_ws.resolve():
            mirror_path = (
                target_ws
                / ".scratch"
                / "skill-engineering"
                / "quality_gates_report.json"
            )
            if mirror_path.resolve() != quality_gates_report_path.resolve():
                _write_json(mirror_path, gate_data)
        state["gate_data"] = gate_data
        log_fn(
            f"P7 completed: status={gate_data.get('status')}, "
            f"can_persist={gate_data.get('can_persist')}"
        )

    stages: list[Callable[[], Awaitable[None]]] = [_run_p4, _run_p5, _run_p7]
    await pipeline_fn(stages, lambda stage: stage())

    gate_data = state["gate_data"]
    return build_skill_eval_report(
        skill_name=skill_name,
        skill_dir=skill_dir,
        review_score=state["review_score"],
        validation_path=validation_path,
        review_score_path=review_score_path,
        benchmark_path=benchmark_path,
        trigger_eval_path=trigger_eval_path,
        quality_gates_report_path=quality_gates_report_path,
        status=str(gate_data["status"]),
        can_persist=bool(gate_data["can_persist"]),
        failed_gates=gate_data.get("failed_gates", []),
        repo_root=root,
    )


async def execute_in_runtime(runtime_globals: Mapping[str, Any]) -> dict[str, Any]:
    """对接 Antigravity `run_workflow` 注入的全局原语执行技能评测 P4~P7 编排。"""
    wf_args = runtime_globals.get("args") or {}
    plugin_root = resolve_plugin_root(args=wf_args, runtime_globals=runtime_globals)
    target_ws = resolve_target_workspace(args=wf_args, runtime_globals=runtime_globals)
    return await run_skill_eval_workflow(
        wf_args,
        agent_fn=runtime_globals["agent"],
        parallel_fn=runtime_globals["parallel"],
        pipeline_fn=runtime_globals["pipeline"],
        phase_fn=runtime_globals["phase"],
        log_fn=runtime_globals["log"],
        repo_root=plugin_root,
        target_workspace=target_ws,
    )
