"""双层强制文档同步治理机制（docs_governance.py + execution-gate Stop 钩子）对抗与端到端测试。"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

from scripts import docs_governance as gov

REPO_ROOT = Path(__file__).resolve().parent.parent


def _init_mini_repo(tmp_path: Path) -> Path:
    """构造带最小合法 Harness 文档与注册表的隔离 Git 仓库，用于确定性端到端测试。"""
    repo = tmp_path / "mini_repo"
    repo.mkdir()
    (repo / "modules" / "workflow-core" / "skills" / "demo-skill").mkdir(parents=True)
    (
        repo / "modules" / "workflow-core" / "skills" / "demo-skill" / "SKILL.md"
    ).write_text(
        "---\nname: demo-skill\ndescription: demo\n---\n# Demo\n", encoding="utf-8"
    )
    (repo / "scripts").mkdir(parents=True)
    shutil.copy2(
        REPO_ROOT / "scripts" / "docs_governance.py",
        repo / "scripts" / "docs_governance.py",
    )
    (repo / "scripts" / "helper.py").write_text("x = 1\n", encoding="utf-8")

    (repo / "docs" / "harness" / "components").mkdir(parents=True)
    (repo / "docs" / "harness" / "README.md").write_text(
        "# Handbook\n\nSee [core](components/core.md) and [CHANGELOG](CHANGELOG.md).\n",
        encoding="utf-8",
    )
    (repo / "docs" / "harness" / "components" / "core.md").write_text(
        "# Core\n\n- demo-skill\n- docs_governance.py\n- helper.py\n",
        encoding="utf-8",
    )
    (repo / "docs" / "harness" / "CHANGELOG.md").write_text(
        "# Changelog\n\n## [v1.0.0]\nInitial.\n", encoding="utf-8"
    )
    (repo / "docs" / "harness" / "waivers.json").write_text(
        json.dumps({"schema_version": "1.0.0", "waivers": []}, indent=2),
        encoding="utf-8",
    )

    registry = {
        "schema_version": "1.0.0",
        "impact_rules": [
            {
                "id": "workflow-core-skills",
                "pattern": "modules/workflow-core/skills/",
                "severity": "must-update-docs",
                "allow_internal_waiver": False,
                "required_docs": ["docs/harness/components/core.md"],
            },
            {
                "id": "repo-scripts",
                "pattern": "scripts/",
                "severity": "must-update-docs",
                "allow_internal_waiver": True,
                "required_docs": ["docs/harness/components/core.md"],
            },
        ],
        "non_user_impact_prefixes": ["docs/", "tests/"],
        "components": [
            {
                "id": "skill:demo-skill",
                "name": "demo-skill",
                "category": "skill",
                "source_path": "modules/workflow-core/skills/demo-skill/SKILL.md",
                "doc_path": "docs/harness/components/core.md",
            },
            {
                "id": "script:scripts/docs_governance.py",
                "name": "docs_governance.py",
                "category": "script",
                "source_path": "scripts/docs_governance.py",
                "doc_path": "docs/harness/components/core.md",
            },
            {
                "id": "script:scripts/helper.py",
                "name": "helper.py",
                "category": "script",
                "source_path": "scripts/helper.py",
                "doc_path": "docs/harness/components/core.md",
            },
        ],
    }
    (repo / "docs" / "harness" / "registry.json").write_text(
        json.dumps(registry, indent=2), encoding="utf-8"
    )

    subprocess.run(["git", "init"], cwd=str(repo), check=True, capture_output=True)
    subprocess.run(
        ["git", "config", "user.email", "test@example.com"],
        cwd=str(repo),
        check=True,
        capture_output=True,
    )
    subprocess.run(
        ["git", "config", "user.name", "Tester"],
        cwd=str(repo),
        check=True,
        capture_output=True,
    )
    subprocess.run(["git", "add", "."], cwd=str(repo), check=True, capture_output=True)
    subprocess.run(
        ["git", "commit", "-m", "init"],
        cwd=str(repo),
        check=True,
        capture_output=True,
    )
    return repo


def test_real_repo_consistency_passes() -> None:
    """真实仓库本身必须 100% 通过资产一致性、断链与敏感信息防泄漏检查。"""
    issues = gov.check_consistency(REPO_ROOT)
    assert issues == [], f"真实仓库一致性检查发现问题: {issues}"


def test_workflow_change_without_docs_is_blocked(tmp_path: Path) -> None:
    """场景 1：影响文档的工作流变更未同步文档 -> 阻断。"""
    repo = _init_mini_repo(tmp_path)
    code, report = gov.run_governance(
        repo,
        do_consistency=True,
        do_diff=True,
        mode="working-tree",
        base_ref=None,
        explicit_changed_files=["modules/workflow-core/skills/demo-skill/SKILL.md"],
    )
    assert code == 2
    assert report["status"] == "BLOCKED"
    assert any(i["code"] == "MISSING_DOC_UPDATE" for i in report["issues"])


def test_workflow_change_with_incremental_docs_and_changelog_passes(
    tmp_path: Path,
) -> None:
    """场景 2：工作流变更且增量更新了对应组件文档与 CHANGELOG -> 放行。"""
    repo = _init_mini_repo(tmp_path)
    code, report = gov.run_governance(
        repo,
        do_consistency=True,
        do_diff=True,
        mode="working-tree",
        base_ref=None,
        explicit_changed_files=[
            "modules/workflow-core/skills/demo-skill/SKILL.md",
            "docs/harness/components/core.md",
            "docs/harness/CHANGELOG.md",
        ],
    )
    assert code == 0
    assert report["status"] == "PASS"


def test_internal_only_change_rules(tmp_path: Path) -> None:
    """场景 3：纯内部改动有充分依据放行；敷衍理由阻断；面向用户 Skill 禁止纯内部豁免。"""
    repo = _init_mini_repo(tmp_path)
    decl_path = repo / "docs" / "harness" / "doc-impact.json"

    # 3a. 敷衍理由 -> 阻断
    decl_path.write_text(
        json.dumps(
            {
                "classification": "internal-only",
                "changed_files": ["scripts/helper.py"],
                "justification": "无需更新文档，无影响",
                "evidence": "ok",
            },
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )
    code, report = gov.run_governance(
        repo,
        do_consistency=False,
        do_diff=True,
        mode="working-tree",
        base_ref=None,
        explicit_changed_files=["scripts/helper.py"],
    )
    assert code == 2
    assert any(i["code"] == "MISSING_DOC_UPDATE" for i in report["issues"])

    # 3b. 充分理由与证据 -> 放行
    decl_path.write_text(
        json.dumps(
            {
                "classification": "internal-only",
                "changed_files": ["scripts/helper.py"],
                "justification": "仅重构 helper.py 内部变量命名与类型注解，命令行接口、参数及退出码均无任何对外变化",
                "evidence": "pytest 全量通过，git diff 仅涉及局部变量名调整",
            },
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )
    code_ok, report_ok = gov.run_governance(
        repo,
        do_consistency=False,
        do_diff=True,
        mode="working-tree",
        base_ref=None,
        explicit_changed_files=["scripts/helper.py"],
    )
    assert code_ok == 0
    assert report_ok["meta"]["internal_only_accepted"] is True

    # 3c. 面向用户的 SKILL.md 试图走纯内部豁免 -> 仍然阻断
    decl_path.write_text(
        json.dumps(
            {
                "classification": "internal-only",
                "changed_files": ["modules/workflow-core/skills/demo-skill/SKILL.md"],
                "justification": "尝试把用户可见技能变更声明为纯内部变更以跳过文档更新",
                "evidence": "即使有证据也不允许豁免面向用户技能",
            },
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )
    code_skill, _ = gov.run_governance(
        repo,
        do_consistency=False,
        do_diff=True,
        mode="working-tree",
        base_ref=None,
        explicit_changed_files=["modules/workflow-core/skills/demo-skill/SKILL.md"],
    )
    assert code_skill == 2


def test_unknown_path_change_is_fail_closed_blocked(tmp_path: Path) -> None:
    """场景 4：无法归类的未知路径改动 -> Fail-Closed 阻断。"""
    repo = _init_mini_repo(tmp_path)
    code, report = gov.run_governance(
        repo,
        do_consistency=False,
        do_diff=True,
        mode="working-tree",
        base_ref=None,
        explicit_changed_files=["mystery_subsystem/new_engine.py"],
    )
    assert code == 2
    assert any(i["code"] == "UNKNOWN_IMPACT_PATH" for i in report["issues"])


def test_broken_link_unregistered_and_sensitive_leak_blocked(tmp_path: Path) -> None:
    """场景 5：文档失效链接、未登记组件与敏感路径泄露均阻断。"""
    repo = _init_mini_repo(tmp_path)
    # 注入断链与敏感路径
    (repo / "docs" / "harness" / "README.md").write_text(
        "# Broken\n[missing](not-exist.md)\nPath: C:\\Users\\alice\\secret\\\n",
        encoding="utf-8",
    )
    # 注入未登记脚本
    (repo / "scripts" / "unregistered_tool.py").write_text("pass\n", encoding="utf-8")

    issues = gov.check_consistency(repo)
    codes = {i.code for i in issues}
    assert "BROKEN_LINK" in codes
    assert "SENSITIVE_LEAK" in codes
    assert "UNREGISTERED_COMPONENT" in codes


def test_controlled_emergency_waiver_validation(tmp_path: Path) -> None:
    """受控紧急例外：未获用户批准或已过期阻断；合法未过期放行并留审计记录。"""
    repo = _init_mini_repo(tmp_path)
    waivers_path = repo / "docs" / "harness" / "waivers.json"

    # 1. 未批准 -> 阻断
    waivers_path.write_text(
        json.dumps(
            {
                "waivers": [
                    {
                        "id": "W-1",
                        "approved_by_user": False,
                        "user_approval_ref": "self",
                        "reason": "urgent",
                        "risk": "stale",
                        "deferred_docs": ["docs/harness/components/core.md"],
                        "compensation_ticket": "Issue #1",
                        "expires_at": "2099-01-01T00:00:00Z",
                    }
                ]
            }
        ),
        encoding="utf-8",
    )
    code_unapproved, report_unapproved = gov.run_governance(
        repo,
        do_consistency=False,
        do_diff=True,
        mode="working-tree",
        base_ref=None,
        explicit_changed_files=["modules/workflow-core/skills/demo-skill/SKILL.md"],
    )
    assert code_unapproved == 2
    assert any(i["code"] == "WAIVER_UNAPPROVED" for i in report_unapproved["issues"])

    # 2. 用户批准且未过期 -> 放行并记录审计
    waivers_path.write_text(
        json.dumps(
            {
                "waivers": [
                    {
                        "id": "W-2",
                        "approved_by_user": True,
                        "user_approval_ref": "User approved in chat #42",
                        "reason": "emergency hotfix",
                        "risk": "docs lag 24h",
                        "deferred_docs": ["docs/harness/components/core.md"],
                        "compensation_ticket": "Issue #42",
                        "expires_at": "2099-01-01T00:00:00Z",
                    }
                ]
            }
        ),
        encoding="utf-8",
    )
    code_ok, report_ok = gov.run_governance(
        repo,
        do_consistency=False,
        do_diff=True,
        mode="working-tree",
        base_ref=None,
        explicit_changed_files=["modules/workflow-core/skills/demo-skill/SKILL.md"],
    )
    assert code_ok == 0
    assert report_ok["meta"]["waiver_used"]["id"] == "W-2"


def test_execution_gate_stop_hook_decoupled_from_docs_governance_and_cli_blocks(
    tmp_path: Path,
) -> None:
    """场景 6：Stop 钩子不再因文档未同步卡死 WIP，文档同步门禁由 staged/pr 门禁 Fail-Closed 兜底。"""
    repo = _init_mini_repo(tmp_path)
    agate = REPO_ROOT / "modules" / "execution-gate" / "scripts" / "agate.py"
    state_dir = tmp_path / "gate_state"
    state_dir.mkdir()
    env = dict(os.environ)
    env["GATE_STATE_DIR"] = str(state_dir)
    env["GATE_LOG_DIR"] = str(state_dir)
    env["GATE_ADOPTED_FILE"] = str(state_dir / "adopted.json")

    payload = json.dumps({"conversationId": "test-doc-gate-sid", "cwd": str(repo)})

    # 1. 修改 Skill 但不改文档 -> Stop 钩子不卡死 WIP（返回 {}），但 staged 门禁必须 Fail-Closed 阻断
    skill_path = (
        repo / "modules" / "workflow-core" / "skills" / "demo-skill" / "SKILL.md"
    )
    skill_path.write_text(
        "---\nname: demo-skill\ndescription: updated\n---\n# Demo Updated\n",
        encoding="utf-8",
    )
    res_stop = subprocess.run(
        [sys.executable, str(agate), "stop"],
        input=payload,
        capture_output=True,
        text=True,
        encoding="utf-8",
        env=env,
        check=True,
    )
    assert json.loads(res_stop.stdout) == {}

    subprocess.run(
        ["git", "add", str(skill_path)],
        cwd=str(repo),
        check=True,
        capture_output=True,
    )
    code_staged_block, report_block = gov.run_governance(
        repo, do_consistency=True, do_diff=True, mode="staged", base_ref=None
    )
    assert code_staged_block == 2
    assert any(i["code"] == "MISSING_DOC_UPDATE" for i in report_block["issues"])

    # 2. 增量同步更新 core.md 与 CHANGELOG.md 并暂存后 -> staged 门禁放行（返回 0）
    core_doc = repo / "docs" / "harness" / "components" / "core.md"
    changelog_doc = repo / "docs" / "harness" / "CHANGELOG.md"
    core_doc.write_text(
        "# Core\n\n- demo-skill (updated)\n- docs_governance.py\n- helper.py\n",
        encoding="utf-8",
    )
    changelog_doc.write_text(
        "# Changelog\n\n## [v1.0.1]\nUpdated demo-skill.\n", encoding="utf-8"
    )
    subprocess.run(
        ["git", "add", str(core_doc), str(changelog_doc)],
        cwd=str(repo),
        check=True,
        capture_output=True,
    )
    code_staged_pass, _ = gov.run_governance(
        repo, do_consistency=True, do_diff=True, mode="staged", base_ref=None
    )
    assert code_staged_pass == 0


def test_git_rename_and_non_ascii_paths_and_hardened_waivers(tmp_path: Path) -> None:
    """回归：git mv 重命名保留旧路径、中文路径不被转义、waiver 覆盖与过期校验、registry.json 不可绕过 .md。"""
    repo = _init_mini_repo(tmp_path)

    # 1. 中文文档路径不被 git core.quotePath 转义误报 UNKNOWN_IMPACT_PATH
    cn_doc = repo / "docs" / "中文说明.md"
    cn_doc.write_text("# 中文说明\n", encoding="utf-8")
    changed_wt, err_wt = gov.collect_changed_files(repo, "working-tree", None)
    assert err_wt is None and changed_wt is not None
    assert "docs/中文说明.md" in changed_wt
    code_cn, _ = gov.run_governance(
        repo, do_consistency=False, do_diff=True, mode="working-tree", base_ref=None
    )
    assert code_cn == 0
    cn_doc.unlink()

    # 2. git mv 重命名受影响文件到 tests/ 时，旧路径必须被捕获且触发阻断
    (repo / "tests").mkdir(exist_ok=True)
    subprocess.run(
        ["git", "mv", "scripts/helper.py", "tests/helper_moved.py"],
        cwd=str(repo),
        check=True,
        capture_output=True,
    )
    staged_files, err_st = gov.collect_changed_files(repo, "staged", None)
    assert err_st is None and staged_files is not None
    assert "scripts/helper.py" in staged_files
    assert "tests/helper_moved.py" in staged_files
    subprocess.run(
        ["git", "reset", "--hard", "HEAD"],
        cwd=str(repo),
        check=True,
        capture_output=True,
    )

    # 3. 仅改 registry.json + CHANGELOG.md 不能绕过对应 .md 文档更新
    code_reg_only, rep_reg_only = gov.run_governance(
        repo,
        do_consistency=False,
        do_diff=True,
        mode="working-tree",
        base_ref=None,
        explicit_changed_files=[
            "modules/workflow-core/skills/demo-skill/SKILL.md",
            "docs/harness/registry.json",
            "docs/harness/CHANGELOG.md",
        ],
    )
    assert code_reg_only == 2
    assert any(i["code"] == "MISSING_DOC_UPDATE" for i in rep_reg_only["issues"])

    # 4. 过期 waiver 与未覆盖 deferred_docs 的 waiver 均必须阻断
    (repo / "docs" / "harness" / "waivers.json").write_text(
        json.dumps(
            {
                "waivers": [
                    {
                        "id": "W-OLD",
                        "approved_by_user": True,
                        "user_approval_ref": "chat #1",
                        "reason": "expired",
                        "risk": "low",
                        "deferred_docs": ["docs/harness/components/core.md"],
                        "compensation_ticket": "Issue #1",
                        "expires_at": "2020-01-01T00:00:00Z",
                    },
                    {
                        "id": "W-UNCOVERED",
                        "approved_by_user": True,
                        "user_approval_ref": "chat #2",
                        "reason": "wrong doc",
                        "risk": "low",
                        "deferred_docs": ["docs/harness/components/other.md"],
                        "compensation_ticket": "Issue #2",
                        "expires_at": "2099-01-01T00:00:00Z",
                    },
                ]
            }
        ),
        encoding="utf-8",
    )
    code_w, rep_w = gov.run_governance(
        repo,
        do_consistency=False,
        do_diff=True,
        mode="working-tree",
        base_ref=None,
        explicit_changed_files=["modules/workflow-core/skills/demo-skill/SKILL.md"],
    )
    assert code_w == 2
    codes_w = {i["code"] for i in rep_w["issues"]}
    assert "WAIVER_EXPIRED" in codes_w
    assert "MISSING_DOC_UPDATE" in codes_w


def test_short_component_name_requires_word_boundary_match(tmp_path: Path) -> None:
    """短组件名（如 pr）必须按词边界匹配，避免被 project/print 误判为已记录文档。"""
    repo = _init_mini_repo(tmp_path)
    (repo / "modules" / "workflow-core" / "skills" / "pr").mkdir(parents=True)
    (repo / "modules" / "workflow-core" / "skills" / "pr" / "SKILL.md").write_text(
        "---\nname: pr\ndescription: pr helper\n---\n# PR\n", encoding="utf-8"
    )
    reg_path = repo / "docs" / "harness" / "registry.json"
    reg = json.loads(reg_path.read_text(encoding="utf-8"))
    reg["components"].append(
        {
            "id": "skill:pr",
            "name": "pr",
            "category": "skill",
            "source_path": "modules/workflow-core/skills/pr/SKILL.md",
            "doc_path": "docs/harness/components/core.md",
        }
    )
    reg_path.write_text(json.dumps(reg, indent=2), encoding="utf-8")

    # 正文只含 project/print（不含独立词 pr）-> 必须报 COMPONENT_NOT_DOCUMENTED
    core_md = repo / "docs" / "harness" / "components" / "core.md"
    core_md.write_text(
        "# Core\n\n- demo-skill\n- docs_governance.py\n- helper.py\n\nThis project can print prompts.\n",
        encoding="utf-8",
    )
    issues_miss = gov.check_consistency(repo)
    assert any(
        i.code == "COMPONENT_NOT_DOCUMENTED" and "pr" in i.message for i in issues_miss
    ), issues_miss

    # 补上独立反引号 `pr` -> 校验通过
    core_md.write_text(
        core_md.read_text(encoding="utf-8") + "- `pr`: pull request helper\n",
        encoding="utf-8",
    )
    assert gov.check_consistency(repo) == []


def test_auto_discovery_covers_module_scripts_tools_entrypoints_and_rules(
    tmp_path: Path,
) -> None:
    """自动发现应覆盖 modules/*/scripts、tools/、workflows/entrypoints、contracts/*.json 与 rules/AGENTS.md。"""
    repo = _init_mini_repo(tmp_path)
    (repo / "modules" / "demo" / "scripts").mkdir(parents=True)
    (repo / "modules" / "demo" / "scripts" / "hook.js").write_text(
        "// js\n", encoding="utf-8"
    )
    (repo / "tools" / "eng_checks").mkdir(parents=True)
    (repo / "tools" / "eng_checks" / "new_rule.py").write_text(
        "pass\n", encoding="utf-8"
    )
    (repo / "workflows" / "entrypoints").mkdir(parents=True)
    (repo / "workflows" / "entrypoints" / "demo.workflow").write_text(
        "pass\n", encoding="utf-8"
    )
    (repo / "rules").mkdir(parents=True)
    (repo / "rules" / "AGENTS.md").write_text("# rules\n", encoding="utf-8")

    issues = gov.check_consistency(repo)
    unreg = {i.path for i in issues if i.code == "UNREGISTERED_COMPONENT"}
    assert "modules/demo/scripts/hook.js" in unreg
    assert "tools/eng_checks/new_rule.py" in unreg
    assert "workflows/entrypoints/demo.workflow" in unreg
    assert "rules/AGENTS.md" in unreg
