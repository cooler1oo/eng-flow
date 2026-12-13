#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Checks runner tests: status, markdown, and doc_checks/reuse integration."""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

KIT = Path(__file__).resolve().parent.parent
REPO_ROOT = KIT.parent.parent
TOOLS_ROOT = REPO_ROOT / "tools"
RUNNER = KIT / "checks" / "run.py"
DOC_TEMPLATE = TOOLS_ROOT / "doc_checks"


def run(
    args: list[str],
    cwd: Path | None = None,
    env: dict[str, str] | None = None,
) -> subprocess.CompletedProcess:
    return subprocess.run(
        [sys.executable, str(RUNNER), *args],
        cwd=str(cwd) if cwd else None,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        env=env,
        timeout=60,
    )


def _git(repo: Path, *args: str) -> subprocess.CompletedProcess:
    res = subprocess.run(
        ["git", *args],
        cwd=str(repo),
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=30,
    )
    assert res.returncode == 0, (
        f"git {' '.join(args)} failed ({res.returncode}):\n{res.stdout}\n{res.stderr}"
    )
    return res


def _init_git_repo(repo: Path) -> None:
    repo.mkdir(parents=True, exist_ok=True)
    _git(repo, "init")
    _git(repo, "config", "user.name", "Test Human")
    _git(repo, "config", "user.email", "human@example.com")


def test_status_on_non_git() -> None:
    with tempfile.TemporaryDirectory() as td:
        p = Path(td)
        r = run(["--status", "--target", str(p)])
        assert r.returncode == 1, r.stdout + r.stderr
        assert "缺 7 项" in r.stdout, r.stdout


def test_generic_arch_template_no_kb_coupling() -> None:
    """通用模板不强绑定 kb/ 目录，非 Python 项目不报规则空转。"""
    with tempfile.TemporaryDirectory() as td:
        p = Path(td)
        (p / "tools").mkdir()
        shutil.copytree(TOOLS_ROOT / "eng_checks", p / "tools" / "eng_checks")
        shutil.copy2(
            KIT / "checks" / "template" / "layer_rules.toml", p / "layer_rules.toml"
        )
        r = subprocess.run(
            [sys.executable, "-m", "tools.eng_checks", "--arch"],
            cwd=str(p),
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=30,
        )
        assert r.returncode == 0, r.stdout + r.stderr


def test_gate_new_tools_and_multi_segment_test_cmd() -> None:
    """验证 read_file/edit_file 映射、多段测试命令与 python.exe 识别。"""
    sys.path.insert(0, str(KIT / "scripts"))
    import gate_core

    assert gate_core.test_cmd("cd backend && pytest -q")
    assert gate_core.test_cmd(r"C:\Python312\python.exe -m pytest tests/")
    assert gate_core.test_cmd("uv run pytest")
    assert not gate_core.test_cmd("npm run build")


def test_markdown_unclosed_fence() -> None:
    with tempfile.TemporaryDirectory() as td:
        p = Path(td)
        (p / "README.md").write_text("# x\n\n```python\nprint(1)\n", encoding="utf-8")
        r = run(["--mode", "all", "--target", str(p)])
        assert r.returncode == 1, r.stdout + r.stderr
        assert "代码块未闭合" in r.stdout, r.stdout


def test_markdown_clean() -> None:
    with tempfile.TemporaryDirectory() as td:
        p = Path(td)
        (p / "README.md").write_text("# x\n\nhello\n", encoding="utf-8")
        r = run(["--mode", "all", "--target", str(p)])
        assert r.returncode == 0, r.stdout + r.stderr


def test_reuse_requires_audit_section() -> None:
    with tempfile.TemporaryDirectory() as td:
        p = Path(td)
        (p / "tools").mkdir()
        shutil.copytree(DOC_TEMPLATE, p / "tools" / "doc_checks")
        docs = p / "docs" / "tech"
        docs.mkdir(parents=True)
        (docs / "2026-01-01-design.md").write_text(
            "# 技术方案\n\n## 方案\n\n这里没有复用调研表。\n",
            encoding="utf-8",
        )
        r = subprocess.run(
            [sys.executable, "-m", "tools.doc_checks", "--all"],
            cwd=str(p),
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=30,
        )
        assert r.returncode == 1, r.stdout + r.stderr
        assert "复用调研" in r.stdout, r.stdout


def test_gate_stop_checks_hint() -> None:
    """The Stop hook must actually find checks/run.py inside the plugin."""
    with tempfile.TemporaryDirectory() as td:
        root = Path(td)
        plugin = root / "execution-gate"
        shutil.copytree(KIT, plugin)
        project = root / "project"
        project.mkdir()
        (project / ".git").mkdir()
        env = dict(os.environ)
        env["GATE_HOME"] = str(plugin)
        env["PLUGIN_ROOT"] = str(plugin)
        env["GATE_STATE_DIR"] = str(plugin / "data")
        env["GATE_LOG_DIR"] = str(plugin / "data")
        env["GATE_RULES_FILE"] = str(plugin / "rules" / "AGENTS.md")
        r = subprocess.run(
            [sys.executable, str(plugin / "scripts" / "agate.py"), "stop"],
            cwd=str(project),
            input=json.dumps({"conversationId": "checks-hint"}),
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            env=env,
            timeout=30,
        )
        assert "checks" in r.stderr and "run.py" in r.stderr, r.stderr + r.stdout


def test_gate_stop_discovers_git_root_from_subdir_and_worktree() -> None:
    """Stop 钩子应从子目录向上查找 .git 根，同时兼容普通目录与 worktree .git 文件（US 15）。"""
    with tempfile.TemporaryDirectory() as td:
        root = Path(td)
        plugin = root / "execution-gate"
        shutil.copytree(KIT, plugin)
        adopted_path = plugin / "adopted.json"
        if adopted_path.exists():
            adopted_path.unlink()

        base_env = dict(os.environ)
        base_env["GATE_HOME"] = str(plugin)
        base_env["PLUGIN_ROOT"] = str(plugin)
        base_env["GATE_STATE_DIR"] = str(plugin / "data")
        base_env["GATE_LOG_DIR"] = str(plugin / "data")
        base_env.pop("GATE_ADOPTED_FILE", None)

        # 1) Monorepo 深层子目录：未登记时给出一次性提示并按 repo 根目录记账
        mono = root / "mono-repo"
        subdir = mono / "frontend" / "src"
        subdir.mkdir(parents=True)
        (mono / ".git").mkdir()

        r_hint = subprocess.run(
            [sys.executable, str(plugin / "scripts" / "agate.py"), "stop"],
            cwd=str(subdir),
            input=json.dumps(
                {"conversationId": "stop-subdir-hint", "cwd": str(subdir)}
            ),
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            env=base_env,
            timeout=30,
        )
        assert r_hint.returncode == 0, r_hint.stderr
        assert "checks" in r_hint.stderr and "run.py" in r_hint.stderr, (
            r_hint.stderr + r_hint.stdout
        )
        mono_key = os.path.normcase(str(mono.resolve()))
        adopted_data = json.loads(adopted_path.read_text(encoding="utf-8"))
        assert ("_hinted_" + mono_key) in adopted_data, adopted_data

        # 2) Monorepo 已登记但规则缺失：从子目录触发 Stop 应拦截（continue）
        adopted_path.write_text(json.dumps({mono_key: True}), encoding="utf-8")
        r_block = subprocess.run(
            [sys.executable, str(plugin / "scripts" / "agate.py"), "stop"],
            cwd=str(subdir),
            input=json.dumps(
                {"conversationId": "stop-subdir-block", "cwd": str(subdir)}
            ),
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            env=base_env,
            timeout=30,
        )
        out_block = json.loads(r_block.stdout.strip() or "{}")
        assert out_block.get("decision") == "continue", out_block
        assert "rules incomplete" in (out_block.get("reason") or ""), out_block

        # 3) Git worktree（.git 为文件）：从 worktree 子目录触发 Stop 同样能识别根目录并提示/拦截
        wt = root / "wt-repo"
        wt_sub = wt / "packages" / "app"
        wt_sub.mkdir(parents=True)
        (wt / ".git").write_text(
            "gitdir: ../mono-repo/.git/worktrees/wt-repo\n", encoding="utf-8"
        )
        wt_key = os.path.normcase(str(wt.resolve()))

        r_wt_hint = subprocess.run(
            [sys.executable, str(plugin / "scripts" / "agate.py"), "stop"],
            cwd=str(wt_sub),
            input=json.dumps({"conversationId": "stop-wt-hint", "cwd": str(wt_sub)}),
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            env=base_env,
            timeout=30,
        )
        assert "checks" in r_wt_hint.stderr and "run.py" in r_wt_hint.stderr, (
            r_wt_hint.stderr + r_wt_hint.stdout
        )

        adopted_path.write_text(json.dumps({wt_key: True}), encoding="utf-8")
        r_wt_block = subprocess.run(
            [sys.executable, str(plugin / "scripts" / "agate.py"), "stop"],
            cwd=str(wt_sub),
            input=json.dumps({"conversationId": "stop-wt-block", "cwd": str(wt_sub)}),
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            env=base_env,
            timeout=30,
        )
        out_wt = json.loads(r_wt_block.stdout.strip() or "{}")
        assert out_wt.get("decision") == "continue", out_wt
        assert "rules incomplete" in (out_wt.get("reason") or ""), out_wt


def test_git_root_discovery_from_subdirectory() -> None:
    """从 Git 仓库深层子目录运行 --install 和 --status 时，应向上定位 .git 根目录。"""
    with tempfile.TemporaryDirectory() as td:
        root = Path(td)
        repo = root / "my-repo"
        _init_git_repo(repo)
        subdir = repo / "backend" / "src"
        subdir.mkdir(parents=True)
        adopted = root / "adopted.json"
        env = dict(os.environ)
        env["GATE_ADOPTED_FILE"] = str(adopted)

        # 未安装时从子目录查 --status 应返回 1
        r_before = run(["--status", "--target", str(subdir)], env=env)
        assert r_before.returncode == 1, r_before.stdout + r_before.stderr

        # 从子目录执行 --install，应安装到 repo 根目录并在 adopted.json 记录根目录
        r_install = run(["--install", "--target", str(subdir)], env=env)
        assert r_install.returncode == 0, r_install.stdout + r_install.stderr
        assert (repo / ".pre-commit-config.yaml").is_file()
        assert (repo / "layer_rules.toml").is_file()
        assert (repo / "tools" / "eng_checks" / "__init__.py").is_file()
        assert not (subdir / ".pre-commit-config.yaml").exists()

        data = json.loads(adopted.read_text(encoding="utf-8"))
        assert os.path.normcase(str(repo.resolve())) in data, data
        assert os.path.normcase(str(subdir.resolve())) not in data, data

        # 安装后从子目录查 --status 应返回 0
        r_after = run(["--status", "--target", str(subdir)], env=env)
        assert r_after.returncode == 0, r_after.stdout + r_after.stderr


def test_language_profile_detection_single_and_monorepo() -> None:
    """在 Python-only、TS/JS-only 与全栈 Monorepo 临时仓库中准确识别 Language Profile。"""
    with tempfile.TemporaryDirectory() as td:
        root = Path(td)
        adopted = root / "adopted.json"
        env = dict(os.environ)
        env["GATE_ADOPTED_FILE"] = str(adopted)

        # 1) Python-only 仓库
        py_repo = root / "py-only"
        _init_git_repo(py_repo)
        (py_repo / "pyproject.toml").write_text(
            "[project]\nname='demo'\n", encoding="utf-8"
        )
        r_py = run(["--status", "--target", str(py_repo)], env=env)
        assert "Language Profile: python" in r_py.stdout, r_py.stdout
        assert "ts/js" not in r_py.stdout, r_py.stdout

        # 2) TS/JS-only 仓库（即便安装了 tools/eng_checks 后也不应误判为 python/fullstack）
        ts_repo = root / "ts-only"
        _init_git_repo(ts_repo)
        (ts_repo / "package.json").write_text('{"name":"web"}\n', encoding="utf-8")
        (ts_repo / "tsconfig.json").write_text("{}\n", encoding="utf-8")
        r_ts_install = run(["--install", "--target", str(ts_repo)], env=env)
        assert r_ts_install.returncode == 0, r_ts_install.stdout + r_ts_install.stderr
        r_ts = run(["--status", "--target", str(ts_repo)], env=env)
        assert r_ts.returncode == 0, r_ts.stdout + r_ts.stderr
        assert "Language Profile: ts/js" in r_ts.stdout, r_ts.stdout
        assert "fullstack" not in r_ts.stdout, r_ts.stdout

        # 3) Full-stack Monorepo（一级子目录 backend/ + frontend/）
        mono1 = root / "mono-basic"
        _init_git_repo(mono1)
        (mono1 / "backend").mkdir()
        (mono1 / "backend" / "pyproject.toml").write_text(
            "[project]\nname='api'\n", encoding="utf-8"
        )
        (mono1 / "frontend").mkdir()
        (mono1 / "frontend" / "package.json").write_text(
            '{"name":"ui"}\n', encoding="utf-8"
        )
        r_m1 = run(["--status", "--target", str(mono1 / "frontend")], env=env)
        assert "Language Profile: fullstack" in r_m1.stdout, r_m1.stdout
        assert "backend" in r_m1.stdout and "frontend" in r_m1.stdout, r_m1.stdout

        # 4) Full-stack Monorepo（apps/* + packages/*）
        mono2 = root / "mono-workspaces"
        _init_git_repo(mono2)
        (mono2 / "apps" / "web").mkdir(parents=True)
        (mono2 / "apps" / "web" / "tsconfig.json").write_text("{}\n", encoding="utf-8")
        (mono2 / "packages" / "api").mkdir(parents=True)
        (mono2 / "packages" / "api" / "requirements.txt").write_text(
            "pytest\n", encoding="utf-8"
        )
        r_m2 = run(["--status", "--target", str(mono2 / "apps" / "web")], env=env)
        assert "Language Profile: fullstack" in r_m2.stdout, r_m2.stdout
        assert "packages/api" in r_m2.stdout and "apps/web" in r_m2.stdout, r_m2.stdout


def test_install_failure_does_not_record_adoption() -> None:
    """安装失败（非 Git 目录或 pre-commit 返回非 0）绝不写入 adopted.json。"""
    with tempfile.TemporaryDirectory() as td:
        root = Path(td)
        adopted = root / "adopted.json"
        env = dict(os.environ)
        env["GATE_ADOPTED_FILE"] = str(adopted)

        # 1) 非 Git 目录
        non_git = root / "not-a-repo"
        non_git.mkdir()
        r_non_git = run(["--install", "--target", str(non_git)], env=env)
        assert r_non_git.returncode == 2, r_non_git.stdout + r_non_git.stderr
        assert not adopted.exists()

        # 2) pre-commit 退出码非 0
        repo = root / "broken-install"
        _init_git_repo(repo)
        fake_pkg = root / "fake_site" / "pre_commit"
        fake_pkg.mkdir(parents=True)
        (fake_pkg / "__init__.py").write_text("", encoding="utf-8")
        (fake_pkg / "__main__.py").write_text("raise SystemExit(1)\n", encoding="utf-8")

        fail_env = dict(env)
        old_pp = fail_env.get("PYTHONPATH", "")
        fail_env["PYTHONPATH"] = str(root / "fake_site") + (
            os.pathsep + old_pp if old_pp else ""
        )

        r_fail = run(["--install", "--target", str(repo)], env=fail_env)
        assert r_fail.returncode != 0, r_fail.stdout + r_fail.stderr
        assert not adopted.exists(), (
            adopted.read_text(encoding="utf-8") if adopted.exists() else ""
        )


def test_git_hooks_and_eng_checks_decoupled_from_agent_state() -> None:
    """Git 钩子与 eng_checks --all 不依赖 Agent 会话状态或 last-green 哈希，人类手动提交与推送顺畅通过。"""
    with tempfile.TemporaryDirectory() as td:
        root = Path(td)
        bare = root / "remote.git"
        bare.mkdir()
        _git(bare, "init", "--bare")

        repo = root / "human-repo"
        _init_git_repo(repo)
        _git(repo, "remote", "add", "origin", str(bare))
        (repo / "package.json").write_text('{"name":"demo"}\n', encoding="utf-8")

        adopted = root / "adopted.json"
        env = dict(os.environ)
        env["GATE_ADOPTED_FILE"] = str(adopted)

        r_install = run(["--install", "--target", str(repo)], env=env)
        assert r_install.returncode == 0, r_install.stdout + r_install.stderr

        # 初始化提交模板文件本身（避免把模板安装代码计入单次业务提交行数）
        _git(repo, "add", ".")
        _git(
            repo,
            "commit",
            "--no-verify",
            "-m",
            "chore: install project checks\n\n安装项目级质量闸门模板。\n验证：初始化仓库。",
        )

        # 确认不存在任何 last-green 标记，人类直接通过真实 Git 钩子（pre-commit + commit-msg）提交
        assert not (repo / ".pytest_cache" / "kb-last-green.json").exists()
        (repo / "README.md").write_text("# Demo\n\ninitial\n", encoding="utf-8")
        _git(repo, "add", "README.md")
        _git(
            repo,
            "commit",
            "-m",
            "docs: add readme\n\n补充项目说明文档。\n验证：人类终端手动提交。",
        )

        # 再次修改文件并提交（模拟人类改文档或格式化后提交），不得因哈希变化自锁
        (repo / "README.md").write_text(
            "# Demo\n\nupdated by human\n", encoding="utf-8"
        )
        _git(repo, "add", "README.md")
        _git(
            repo,
            "commit",
            "-m",
            "docs: update readme\n\n补充说明。\n验证：人工复核内容。",
        )

        branch = _git(repo, "rev-parse", "--abbrev-ref", "HEAD").stdout.strip()
        _git(repo, "push", "-u", "origin", branch)

        # --mode all（调用 tools.eng_checks --all）在无 Agent 会话状态、无 last-green 标记时应通过
        r_all = run(["--mode", "all", "--target", str(repo)], env=env)
        assert r_all.returncode == 0, r_all.stdout + r_all.stderr
        assert "没跑过测试" not in r_all.stdout
        assert "kb-last-green" not in (
            repo / "tools" / "eng_checks" / "git_rules.py"
        ).read_text(encoding="utf-8")


def test_install_preserves_existing_configs_unless_force() -> None:
    """--install 默认不覆写项目已有 .pre-commit-config.yaml 与 layer_rules.toml，传 --force 才覆写。"""
    with tempfile.TemporaryDirectory() as td:
        root = Path(td)
        repo = root / "custom-repo"
        _init_git_repo(repo)
        custom_pre = "# custom pre-commit\nrepos: []\n"
        custom_layer = '# custom layer rules\ndirs = ["src"]\n'
        (repo / ".pre-commit-config.yaml").write_text(custom_pre, encoding="utf-8")
        (repo / "layer_rules.toml").write_text(custom_layer, encoding="utf-8")

        adopted = root / "adopted.json"
        env = dict(os.environ)
        env["GATE_ADOPTED_FILE"] = str(adopted)

        r_keep = run(["--install", "--target", str(repo)], env=env)
        assert r_keep.returncode == 0, r_keep.stdout + r_keep.stderr
        assert (repo / ".pre-commit-config.yaml").read_text(
            encoding="utf-8"
        ) == custom_pre
        assert (repo / "layer_rules.toml").read_text(encoding="utf-8") == custom_layer
        assert (repo / "tools" / "eng_checks" / "__init__.py").is_file()
        assert (repo / "tools" / "doc_checks" / "__init__.py").is_file()

        r_force = run(["--install", "--force", "--target", str(repo)], env=env)
        assert r_force.returncode == 0, r_force.stdout + r_force.stderr
        assert (repo / ".pre-commit-config.yaml").read_text(
            encoding="utf-8"
        ) != custom_pre
        assert (repo / "layer_rules.toml").read_text(encoding="utf-8") != custom_layer


def test_reuse_generic_runtime_marks_and_no_tablet_hardcoding() -> None:
    """复用调研支持通用项目运行环境且保持 Termux 兼容，报错文案不再硬编码平板假设。"""
    if str(REPO_ROOT) not in sys.path:
        sys.path.insert(0, str(REPO_ROOT))
    from tools.doc_checks import reuse

    valid_doc = (
        "# 技术方案\n\n"
        "## 复用调研\n\n"
        "| 组件 | 候选 | 星数 | 许可 | 结论 | 运行环境 | 理由 |\n"
        "| --- | --- | --- | --- | --- | --- | --- |\n"
        "| 校验器 | encode/httpx | 12000 | BSD-3-Clause | 复用 | Linux / Python | 成熟异步 HTTP 客户端，免费开源满足需求 |\n"
        "| 构建器 | docker/buildx | 3500 | Apache-2.0 | 复用 | Docker | 官方容器构建插件，免费免维护 |\n"
        "| 历史工具 | termux/termux-api | 2400 | GPL-3.0 | 复用 | Termux | 仅内部使用不对外分发，满足兼容诉求 |\n"
    )
    assert (
        reuse.audit_text(valid_doc, "docs/tech/2026-01-01-demo.md", mode="strict") == []
    )

    missing_rt_doc = (
        "# 技术方案\n\n"
        "## 复用调研\n\n"
        "| 组件 | 候选 | 星数 | 许可 | 结论 | 运行环境 | 理由 |\n"
        "| --- | --- | --- | --- | --- | --- | --- |\n"
        "| 校验器 | encode/httpx | 12000 | BSD-3-Clause | 复用 | - | 成熟异步 HTTP 客户端，免费开源满足需求 |\n"
    )
    violations = reuse.audit_text(
        missing_rt_doc, "docs/tech/2026-01-01-demo.md", mode="strict"
    )
    assert violations
    assert all("平板" not in v.message for v in violations)


def main() -> int:
    tests = [
        test_status_on_non_git,
        test_markdown_unclosed_fence,
        test_markdown_clean,
        test_reuse_requires_audit_section,
        test_gate_stop_checks_hint,
    ]
    passed = 0
    for test in tests:
        try:
            test()
            print(f"PASS  {test.__name__}")
            passed += 1
        except Exception as exc:  # noqa: BLE001
            print(f"FAIL  {test.__name__}: {exc}")
    print(f"{passed} passed, {len(tests) - passed} failed")
    return 0 if passed == len(tests) else 1


if __name__ == "__main__":
    raise SystemExit(main())
