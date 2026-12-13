#!/usr/bin/env python3
"""Harness 知识基准与强制文档同步治理检查引擎（Fail-Closed，零外部依赖）。

用于双层强制闸门：
1. 第一层（本地提交闸门）：由 `.pre-commit-config.yaml` 调用
   `python scripts/docs_governance.py --check-all --mode staged`
2. 第二层（GitHub 独立合并）：由 `.github/workflows/docs-governance.yml` 调用
   `python scripts/docs_governance.py --check-all --mode pr --base origin/main`
"""

from __future__ import annotations

import argparse
import datetime as dt
import json
import re
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parent.parent
REGISTRY_REL = "docs/harness/registry.json"
HARNESS_DOCS_DIR = "docs/harness"
CHANGELOG_REL = "docs/harness/CHANGELOG.md"
WAIVERS_REL = "docs/harness/waivers.json"
IMPACT_DECL_REL = "docs/harness/doc-impact.json"

MIN_JUSTIFICATION_LEN = 15
MIN_EVIDENCE_LEN = 8
FILLER_PHRASES = (
    "无需更新文档",
    "不需要更新文档",
    "无文档影响",
    "没有影响",
    "无影响",
    "no doc impact",
    "skip docs",
    "n/a",
)

# 公开仓库防泄漏扫描：检测真实本机路径与高危密钥格式（允许教学示例中的通用占位）
SENSITIVE_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    (
        "windows-user-path",
        re.compile(r"[A-Za-z]:\\Users\\(?!\.\.\.|<)[A-Za-z0-9._-]+\\"),
    ),
    ("workspace-abs-path", re.compile(r"[dD]:\\antigravity\\")),
    ("github-token", re.compile(r"\bgh[pousr]_[A-Za-z0-9_]{12,}\b")),
    ("openai-key", re.compile(r"\bsk-[A-Za-z0-9_-]{16,}\b")),
    ("bearer-token", re.compile(r"Bearer\s+[A-Za-z0-9._\-]{16,}", re.IGNORECASE)),
)

MD_LINK_RE = re.compile(r"(?<!!)\[[^\]]+\]\(([^)\s]+)\)")


@dataclass(frozen=True)
class GovernanceIssue:
    code: str
    path: str
    message: str

    def to_dict(self) -> dict[str, str]:
        return {"code": self.code, "path": self.path, "message": self.message}


def _configure_stdio() -> None:
    for stream in (sys.stdout, sys.stderr):
        reconfigure = getattr(stream, "reconfigure", None)
        if callable(reconfigure):
            reconfigure(encoding="utf-8", errors="replace")


def _norm_posix(path_str: str) -> str:
    p = path_str.replace("\\", "/")
    while p.startswith("./"):
        p = p[2:]
    return p


def _load_json(path: Path) -> tuple[dict[str, Any] | None, str | None]:
    if not path.is_file():
        return None, f"文件不存在: {path.as_posix()}"
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        return None, f"JSON 解析失败 ({path.as_posix()}): {exc}"
    if not isinstance(data, dict):
        return None, f"JSON 根节点必须是对象: {path.as_posix()}"
    return data, None


def _matches_prefix(rel_path: str, pattern: str) -> bool:
    p = _norm_posix(rel_path)
    pat = _norm_posix(pattern)
    if pat.endswith("/"):
        return p.startswith(pat)
    return p == pat or p.startswith(pat + "/")


def _is_component_documented(name: str, doc_text: str) -> bool:
    """用词边界正则校验组件名是否真实出现在文档中，避免短名（如 pr）被 project/print 误命中。"""
    pattern = re.compile(r"(?<![A-Za-z0-9_-])" + re.escape(name) + r"(?![A-Za-z0-9_-])")
    return pattern.search(doc_text) is not None


def _collect_repo_discovered_components(repo_root: Path) -> set[str]:
    """扫描仓库中必须被 registry.json 纳管的真实工作流组件路径。"""
    discovered: set[str] = set()
    modules_dir = repo_root / "modules"
    if modules_dir.is_dir():
        for skill_md in modules_dir.rglob("SKILL.md"):
            discovered.add(skill_md.relative_to(repo_root).as_posix())
        for mod_script in modules_dir.glob("*/scripts/*"):
            if (
                mod_script.is_file()
                and mod_script.suffix in (".py", ".js")
                and mod_script.name != "__init__.py"
            ):
                discovered.add(mod_script.relative_to(repo_root).as_posix())
        gate_checks = modules_dir / "execution-gate" / "checks"
        if gate_checks.is_dir():
            for chk in gate_checks.glob("*.py"):
                if chk.name != "__init__.py":
                    discovered.add(chk.relative_to(repo_root).as_posix())
    tools_dir = repo_root / "tools"
    if tools_dir.is_dir():
        for tool_py in tools_dir.rglob("*.py"):
            if tool_py.name != "__init__.py":
                discovered.add(tool_py.relative_to(repo_root).as_posix())
    workflows_dir = repo_root / "workflows"
    if workflows_dir.is_dir():
        for wf in workflows_dir.glob("*.py"):
            if wf.name != "__init__.py":
                discovered.add(wf.relative_to(repo_root).as_posix())
        ep_dir = workflows_dir / "entrypoints"
        if ep_dir.is_dir():
            for ep in ep_dir.glob("*.workflow"):
                discovered.add(ep.relative_to(repo_root).as_posix())
    contracts_dir = repo_root / "contracts"
    if contracts_dir.is_dir():
        for cf in contracts_dir.glob("*.json"):
            discovered.add(cf.relative_to(repo_root).as_posix())
    ci_dir = repo_root / ".github" / "workflows"
    if ci_dir.is_dir():
        for yml in ci_dir.glob("*.yml"):
            discovered.add(yml.relative_to(repo_root).as_posix())
    scripts_dir = repo_root / "scripts"
    if scripts_dir.is_dir():
        for sc in scripts_dir.glob("*.py"):
            if sc.name != "__init__.py":
                discovered.add(sc.relative_to(repo_root).as_posix())
    rules_agents = repo_root / "rules" / "AGENTS.md"
    if rules_agents.is_file():
        discovered.add("rules/AGENTS.md")
    return discovered


def check_consistency(repo_root: Path) -> list[GovernanceIssue]:
    """校验 registry.json 与真实仓库资产、文档链接及敏感信息的一致性。"""
    issues: list[GovernanceIssue] = []
    reg_path = repo_root / REGISTRY_REL
    reg, err = _load_json(reg_path)
    if err or reg is None:
        return [GovernanceIssue("REGISTRY_INVALID", REGISTRY_REL, err or "无法加载")]

    components = reg.get("components")
    if not isinstance(components, list) or not components:
        return [
            GovernanceIssue("REGISTRY_EMPTY", REGISTRY_REL, "components 为空或格式错误")
        ]

    registered_repo_paths: set[str] = set()
    doc_cache: dict[str, str] = {}

    for item in components:
        if not isinstance(item, dict):
            issues.append(
                GovernanceIssue("REGISTRY_ITEM_INVALID", REGISTRY_REL, "组件项非对象")
            )
            continue
        name = str(item.get("name") or "").strip()
        src = str(item.get("source_path") or "").strip()
        doc_path = str(item.get("doc_path") or "").strip()
        if not name or not src or not doc_path:
            issues.append(
                GovernanceIssue(
                    "REGISTRY_FIELD_MISSING",
                    REGISTRY_REL,
                    f"组件缺少必填字段(name/source_path/doc_path): {item}",
                )
            )
            continue

        # 仓库内组件：核验真实文件存在
        is_external = src.startswith("~") or src.startswith("harness-builtin:")
        if not is_external:
            clean_src = src.split("#", 1)[0]
            registered_repo_paths.add(_norm_posix(clean_src))
            if not (repo_root / clean_src).exists():
                issues.append(
                    GovernanceIssue(
                        "STALE_COMPONENT",
                        clean_src,
                        f"registry.json 登记的组件源文件不存在: {clean_src}",
                    )
                )

        # 核验对应文档存在且提及该组件名
        doc_file = repo_root / doc_path
        if not doc_file.is_file():
            issues.append(
                GovernanceIssue(
                    "MISSING_COMPONENT_DOC",
                    doc_path,
                    f"组件 {name} 指向的文档不存在: {doc_path}",
                )
            )
        else:
            if doc_path not in doc_cache:
                doc_cache[doc_path] = doc_file.read_text(encoding="utf-8")
            if not _is_component_documented(name, doc_cache[doc_path]):
                issues.append(
                    GovernanceIssue(
                        "COMPONENT_NOT_DOCUMENTED",
                        doc_path,
                        f"文档 {doc_path} 未包含组件 {name} 的说明",
                    )
                )

    # 反向比对：仓库实际存在的组件必须全部登记在 registry.json
    discovered = _collect_repo_discovered_components(repo_root)
    for rel in sorted(discovered):
        if rel not in registered_repo_paths:
            issues.append(
                GovernanceIssue(
                    "UNREGISTERED_COMPONENT",
                    rel,
                    f"仓库存在未在 {REGISTRY_REL} 登记的组件: {rel}",
                )
            )

    # 校验 docs/harness/**/*.md 的相对链接与敏感信息
    docs_root = repo_root / HARNESS_DOCS_DIR
    if not docs_root.is_dir():
        issues.append(
            GovernanceIssue("DOCS_DIR_MISSING", HARNESS_DOCS_DIR, "缺少手册目录")
        )
        return issues

    for md_file in sorted(docs_root.rglob("*.md")):
        rel_md = md_file.relative_to(repo_root).as_posix()
        text = md_file.read_text(encoding="utf-8")

        # 1. 敏感信息扫描
        for pat_name, regex in SENSITIVE_PATTERNS:
            if regex.search(text):
                issues.append(
                    GovernanceIssue(
                        "SENSITIVE_LEAK",
                        rel_md,
                        f"文档包含疑似本机路径或密钥模式 ({pat_name})，公开仓库禁止提交",
                    )
                )

        # 2. 相对链接有效性扫描（跳过代码块内链接）
        in_fence = False
        for line in text.splitlines():
            if line.strip().startswith("```"):
                in_fence = not in_fence
                continue
            if in_fence:
                continue
            for m in MD_LINK_RE.finditer(line):
                target = m.group(1).strip()
                if (
                    not target
                    or target.startswith(("http://", "https://", "mailto:", "#"))
                    or target.startswith("file://")
                ):
                    continue
                target_file = target.split("#", 1)[0]
                if not target_file:
                    continue
                resolved = (md_file.parent / target_file).resolve()
                repo_resolved = repo_root.resolve()
                if not resolved.is_relative_to(repo_resolved) or not resolved.exists():
                    issues.append(
                        GovernanceIssue(
                            "BROKEN_LINK",
                            rel_md,
                            f"失效链接: {target}（目标不存在或越出仓库边界）",
                        )
                    )

    return issues


def _git_lines(repo_root: Path, *args: str) -> tuple[list[str] | None, str | None]:
    try:
        proc = subprocess.run(
            ["git", "-c", "core.quotePath=false", *args],
            cwd=str(repo_root),
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            check=False,
        )
    except OSError as exc:
        return None, f"git 执行失败: {exc}"
    if proc.returncode != 0:
        return (
            None,
            f"git {' '.join(args)} 失败(code={proc.returncode}): {proc.stderr.strip()}",
        )
    lines = [
        _norm_posix(ln.strip().strip('"'))
        for ln in proc.stdout.splitlines()
        if ln.strip()
    ]
    return lines, None


def collect_changed_files(
    repo_root: Path, mode: str, base_ref: str | None
) -> tuple[list[str] | None, str | None]:
    """按模式获取变更文件列表（全部返回 POSIX 相对路径）。"""
    if mode == "pr":
        if not base_ref:
            return None, "pr 模式必须提供 --base 参数（例如 origin/main）"
        return _git_lines(
            repo_root, "diff", "--no-renames", "--name-only", f"{base_ref}...HEAD"
        )
    if mode == "staged":
        return _git_lines(repo_root, "diff", "--no-renames", "--cached", "--name-only")
    if mode == "working-tree":
        try:
            proc = subprocess.run(
                [
                    "git",
                    "-c",
                    "core.quotePath=false",
                    "status",
                    "--porcelain",
                    "-uall",
                ],
                cwd=str(repo_root),
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                check=False,
            )
        except OSError as exc:
            return None, f"git status 执行失败: {exc}"
        if proc.returncode != 0:
            return (
                None,
                f"git status 失败(code={proc.returncode}): {proc.stderr.strip()}",
            )
        files: list[str] = []
        for raw in proc.stdout.splitlines():
            if len(raw) < 4:
                continue
            path_part = raw[3:].strip()
            if " -> " in path_part:
                old_p, new_p = path_part.split(" -> ", 1)
                for candidate in (old_p.strip().strip('"'), new_p.strip().strip('"')):
                    if candidate:
                        files.append(_norm_posix(candidate))
            else:
                cleaned = path_part.strip('"')
                if cleaned:
                    files.append(_norm_posix(cleaned))
        return sorted(set(files)), None
    return None, f"不支持的模式: {mode}"


def _find_active_waiver(
    repo_root: Path,
) -> tuple[dict[str, Any] | None, list[GovernanceIssue]]:
    """校验受控紧急例外（waivers.json）；任何格式错误或过期均视为无效。"""
    waiver_path = repo_root / WAIVERS_REL
    if not waiver_path.is_file():
        return None, []
    data, err = _load_json(waiver_path)
    if err or data is None:
        return None, [GovernanceIssue("WAIVER_INVALID", WAIVERS_REL, err or "解析失败")]
    waivers = data.get("waivers")
    if not isinstance(waivers, list) or not waivers:
        return None, []

    now = dt.datetime.now(dt.timezone.utc)
    issues: list[GovernanceIssue] = []
    required_str_fields = (
        "id",
        "user_approval_ref",
        "reason",
        "risk",
        "compensation_ticket",
        "expires_at",
    )
    active: dict[str, Any] | None = None
    for w in waivers:
        if not isinstance(w, dict):
            issues.append(
                GovernanceIssue("WAIVER_INVALID", WAIVERS_REL, "例外记录非对象")
            )
            continue
        if w.get("approved_by_user") is not True:
            issues.append(
                GovernanceIssue(
                    "WAIVER_UNAPPROVED",
                    WAIVERS_REL,
                    f"紧急例外 {w.get('id', '?')} 缺少用户明确批准 (approved_by_user=true)",
                )
            )
            continue
        missing = [f for f in required_str_fields if not str(w.get(f) or "").strip()]
        deferred = w.get("deferred_docs")
        if missing or not isinstance(deferred, list) or not deferred:
            issues.append(
                GovernanceIssue(
                    "WAIVER_INCOMPLETE",
                    WAIVERS_REL,
                    f"紧急例外 {w.get('id', '?')} 缺少必填审计字段: {missing or 'deferred_docs'}",
                )
            )
            continue
        exp_raw = str(w["expires_at"]).replace("Z", "+00:00")
        try:
            exp_dt = dt.datetime.fromisoformat(exp_raw)
            if exp_dt.tzinfo is None:
                exp_dt = exp_dt.replace(tzinfo=dt.timezone.utc)
        except ValueError:
            issues.append(
                GovernanceIssue(
                    "WAIVER_BAD_EXPIRY",
                    WAIVERS_REL,
                    f"紧急例外 {w['id']} 的 expires_at 格式无效: {w['expires_at']}",
                )
            )
            continue
        if exp_dt < now:
            issues.append(
                GovernanceIssue(
                    "WAIVER_EXPIRED",
                    WAIVERS_REL,
                    f"紧急例外 {w['id']} 已于 {w['expires_at']} 过期，请补齐文档并移除该记录",
                )
            )
            continue
        if active is None:
            active = w
    return active, issues


def _validate_internal_declaration(
    repo_root: Path, required_files: list[str]
) -> tuple[bool, str]:
    """校验纯内部变更声明（docs/harness/doc-impact.json），禁止敷衍绕过。"""
    decl_path = repo_root / IMPACT_DECL_REL
    if not decl_path.is_file():
        return False, f"缺少纯内部变更依据文件 {IMPACT_DECL_REL}"
    data, err = _load_json(decl_path)
    if err or data is None:
        return False, err or "无法解析 doc-impact.json"
    if data.get("classification") != "internal-only":
        return False, "doc-impact.json 的 classification 必须为 'internal-only'"
    justification = str(data.get("justification") or "").strip()
    evidence = str(data.get("evidence") or "").strip()
    if len(justification) < MIN_JUSTIFICATION_LEN:
        return (
            False,
            f"doc-impact.json 的 justification 过短（需 >= {MIN_JUSTIFICATION_LEN} 字）",
        )
    low = justification.lower()
    if any(phrase in low for phrase in FILLER_PHRASES) and len(justification) < 25:
        return (
            False,
            "doc-impact.json 理由包含敷衍表述，请写明具体内部改动与用户无感依据",
        )
    if len(evidence) < MIN_EVIDENCE_LEN:
        return False, f"doc-impact.json 的 evidence 过短（需 >= {MIN_EVIDENCE_LEN} 字）"
    declared = data.get("changed_files")
    if not isinstance(declared, list) or not declared:
        return False, "doc-impact.json 必须列出 changed_files"
    declared_set = {_norm_posix(str(f)) for f in declared}
    uncovered = [f for f in required_files if _norm_posix(f) not in declared_set]
    if uncovered:
        return False, f"doc-impact.json 未覆盖以下受影响文件: {', '.join(uncovered)}"
    return True, "纯内部变更依据校验通过"


def check_diff(
    repo_root: Path, changed_files: list[str]
) -> tuple[list[GovernanceIssue], dict[str, Any]]:
    """按 Fail-Closed 原则检查变更集是否满足增量文档同步要求。"""
    meta: dict[str, Any] = {
        "changed_count": len(changed_files),
        "waiver_used": None,
        "internal_only_accepted": False,
    }
    if not changed_files:
        return [], meta

    reg, err = _load_json(repo_root / REGISTRY_REL)
    if err or reg is None:
        return [
            GovernanceIssue("REGISTRY_INVALID", REGISTRY_REL, err or "无法加载")
        ], meta

    impact_rules = reg.get("impact_rules") or []
    non_impact_prefixes = reg.get("non_user_impact_prefixes") or []
    changed_set = {_norm_posix(f) for f in changed_files}

    matched_rules: list[tuple[str, dict[str, Any]]] = []
    unknown_files: list[str] = []

    for f in sorted(changed_set):
        hit = False
        for rule in impact_rules:
            if _matches_prefix(f, str(rule.get("pattern") or "")):
                matched_rules.append((f, rule))
                hit = True
                break
        if hit:
            continue
        if any(_matches_prefix(f, str(p)) for p in non_impact_prefixes):
            continue
        unknown_files.append(f)

    issues: list[GovernanceIssue] = []

    # Fail-Closed: 无法归类的变更路径直接阻断
    for uf in unknown_files:
        issues.append(
            GovernanceIssue(
                "UNKNOWN_IMPACT_PATH",
                uf,
                f"无法判断变更路径 '{uf}' 是否影响使用者文档（Fail-Closed 阻断）；请在 {REGISTRY_REL} 显式归类",
            )
        )

    if not matched_rules:
        return issues, meta

    # 校验是否已同步文档（增量更新：命中规则对应的 required_docs 至少有一份 .md 目标文档更新 + CHANGELOG 更新）
    missing_doc_entries: list[tuple[str, dict[str, Any]]] = []
    changelog_updated = CHANGELOG_REL in changed_set
    for f, rule in matched_rules:
        req_docs = [_norm_posix(d) for d in (rule.get("required_docs") or [])]
        md_req_docs = [d for d in req_docs if d != REGISTRY_REL]
        check_targets = md_req_docs if md_req_docs else req_docs
        doc_updated = any(d in changed_set for d in check_targets)
        if not doc_updated or not changelog_updated:
            missing_doc_entries.append((f, rule))

    if not missing_doc_entries:
        return issues, meta

    # 若未更新文档，先检查是否存在合法的纯内部变更声明（仅当所有缺失项均允许内部豁免）
    internal_fail_reason = ""
    all_allow_internal = all(
        bool(rule.get("allow_internal_waiver")) for _, rule in missing_doc_entries
    )
    if all_allow_internal:
        ok_internal, internal_msg = _validate_internal_declaration(
            repo_root, [f for f, _ in missing_doc_entries]
        )
        if ok_internal:
            meta["internal_only_accepted"] = True
            return issues, meta
        internal_fail_reason = internal_msg

    # 检查是否存在经用户明确批准且未过期的受控紧急例外，且必须覆盖所有缺失规则的文档且无过期/非法记录
    active_waiver, waiver_issues = _find_active_waiver(repo_root)
    issues.extend(waiver_issues)
    if active_waiver is not None and not waiver_issues:
        deferred_set = {
            _norm_posix(str(d)) for d in (active_waiver.get("deferred_docs") or [])
        }
        uncovered_entries: list[tuple[str, dict[str, Any]]] = []
        for f, rule in missing_doc_entries:
            req_docs = [_norm_posix(d) for d in (rule.get("required_docs") or [])]
            md_req_docs = [d for d in req_docs if d != REGISTRY_REL]
            check_targets = md_req_docs if md_req_docs else req_docs
            if not any(d in deferred_set for d in check_targets):
                uncovered_entries.append((f, rule))
        if not uncovered_entries:
            meta["waiver_used"] = {
                "id": active_waiver["id"],
                "user_approval_ref": active_waiver["user_approval_ref"],
                "compensation_ticket": active_waiver["compensation_ticket"],
                "expires_at": active_waiver["expires_at"],
            }
            return issues, meta
        missing_doc_entries = uncovered_entries

    # 精准报告每一项缺失的增量更新目标
    for f, rule in missing_doc_entries:
        req_docs = rule.get("required_docs") or []
        allow_int = bool(rule.get("allow_internal_waiver"))
        hint = f"请增量更新 {', '.join(req_docs)} 中受影响章节及 {CHANGELOG_REL}" + (
            f"；若确属纯内部重构，请在 {IMPACT_DECL_REL} 提供充分依据"
            + (
                f"（当前校验未通过：{internal_fail_reason}）"
                if internal_fail_reason
                else ""
            )
            if allow_int
            else "（面向用户组件变更不允许纯内部豁免）"
        )
        issues.append(
            GovernanceIssue(
                "MISSING_DOC_UPDATE",
                f,
                f"工作流变更 '{f}'（规则 {rule.get('id')}）未同步文档：{hint}",
            )
        )

    return issues, meta


def run_governance(
    repo_root: Path,
    *,
    do_consistency: bool,
    do_diff: bool,
    mode: str,
    base_ref: str | None,
    explicit_changed_files: list[str] | None = None,
) -> tuple[int, dict[str, Any]]:
    issues: list[GovernanceIssue] = []
    meta: dict[str, Any] = {"mode": mode, "base_ref": base_ref}

    if do_consistency:
        issues.extend(check_consistency(repo_root))

    if do_diff:
        changed: list[str] | None
        if explicit_changed_files is not None:
            changed = [_norm_posix(f) for f in explicit_changed_files if f.strip()]
            diff_err = None
        else:
            changed, diff_err = collect_changed_files(repo_root, mode, base_ref)
        if diff_err is not None or changed is None:
            issues.append(
                GovernanceIssue(
                    "DIFF_UNAVAILABLE",
                    ".",
                    f"无法获取变更列表（Fail-Closed 阻断）: {diff_err}",
                )
            )
        else:
            diff_issues, diff_meta = check_diff(repo_root, changed)
            issues.extend(diff_issues)
            meta.update(diff_meta)

    status = "PASS" if not issues else "BLOCKED"
    report = {
        "status": status,
        "issue_count": len(issues),
        "meta": meta,
        "issues": [i.to_dict() for i in issues],
    }
    return (0 if not issues else 2), report


def main(argv: list[str] | None = None) -> int:
    _configure_stdio()
    parser = argparse.ArgumentParser(
        description="Harness 知识基准与强制文档同步治理检查（Fail-Closed）"
    )
    parser.add_argument("--repo-root", type=Path, default=REPO_ROOT)
    parser.add_argument("--check-consistency", action="store_true")
    parser.add_argument("--check-diff", action="store_true")
    parser.add_argument("--check-all", action="store_true")
    parser.add_argument(
        "--mode",
        choices=("working-tree", "staged", "pr"),
        default="working-tree",
    )
    parser.add_argument("--base", dest="base_ref", default=None)
    parser.add_argument(
        "--changed-files",
        action="append",
        default=None,
        help="显式指定变更文件列表（用于离线测试与模拟）",
    )
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args(argv)

    do_consistency = args.check_all or args.check_consistency
    do_diff = args.check_all or args.check_diff
    if not do_consistency and not do_diff:
        do_consistency = True
        do_diff = True

    explicit: list[str] | None = None
    if args.changed_files is not None:
        explicit = []
        for item in args.changed_files:
            explicit.extend(p.strip() for p in item.split(",") if p.strip())

    code, report = run_governance(
        args.repo_root.resolve(),
        do_consistency=do_consistency,
        do_diff=do_diff,
        mode=args.mode,
        base_ref=args.base_ref,
        explicit_changed_files=explicit,
    )

    if args.json:
        print(json.dumps(report, indent=2, ensure_ascii=False))
    else:
        if code == 0:
            waiver = report["meta"].get("waiver_used")
            if waiver:
                print(
                    f"[PASS WITH WAIVER] 使用受控紧急例外 {waiver['id']} "
                    f"(补偿工单: {waiver['compensation_ticket']}, 截止: {waiver['expires_at']})"
                )
            elif report["meta"].get("internal_only_accepted"):
                print("[PASS] 纯内部变更依据核验通过，文档一致性检查通过。")
            else:
                print("[PASS] Harness 知识基准一致性与文档同步治理检查全部通过。")
        else:
            print(
                f"[BLOCKED] 文档同步治理检查未通过（共 {report['issue_count']} 项阻断）："
            )
            for item in report["issues"]:
                print(f"  - [{item['code']}] {item['path']}: {item['message']}")
    return code


if __name__ == "__main__":
    raise SystemExit(main())
