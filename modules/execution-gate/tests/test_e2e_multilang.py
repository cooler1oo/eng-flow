#!/usr/bin/env python3
"""跨语言全链路端到端验收测试（Python-only / TS/JS-only / Full-stack Monorepo）。

测试接缝（均走公开边界，不耦合内部实现）：
1. Hook Adapter Seam: 子进程调用 `scripts/agate.py <session|pre|post|stop>`（stdin/stdout JSON）。
2. Project Check CLI Seam: 子进程调用 `checks/run.py` 与真实 Git 提交/推送流程。
3. Release Hygiene Seam: 扫描 `git ls-files` 受跟踪文件，验证零本机硬编码路径与零运行时残留。
"""

from __future__ import annotations

import json
import os
import re
import subprocess
import sys
import uuid
from pathlib import Path

import pytest

pytestmark = pytest.mark.slow

ROOT = Path(__file__).resolve().parent.parent
ADAPTER = ROOT / "scripts" / "agate.py"
CHECKS_RUN = ROOT / "checks" / "run.py"


def _git(
    repo: Path, *args: str, check: bool = True
) -> subprocess.CompletedProcess[str]:
    proc = subprocess.run(
        ["git", *args],
        cwd=repo,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=30,
    )
    if check and proc.returncode != 0:
        raise AssertionError(
            f"git {' '.join(args)} failed: {proc.stdout}\n{proc.stderr}"
        )
    return proc


def _init_git_repo(repo: Path, remote: Path | None = None) -> None:
    repo.mkdir(parents=True, exist_ok=True)
    _git(repo, "init")
    _git(repo, "config", "user.email", "e2e@example.com")
    _git(repo, "config", "user.name", "E2E Tester")
    if remote is not None:
        _git(repo, "remote", "add", "origin", str(remote))


def _init_bare_remote(bare: Path) -> None:
    bare.mkdir(parents=True, exist_ok=True)
    _git(bare, "init", "--bare")


def _run_hook(
    sub: str,
    payload: dict[str, object],
    state_dir: Path,
    adopted_file: Path,
) -> tuple[dict[str, object], subprocess.CompletedProcess[bytes]]:
    env = dict(os.environ)
    env["GATE_STATE_DIR"] = str(state_dir)
    env["GATE_LOG_DIR"] = str(state_dir)
    env["GATE_ADOPTED_FILE"] = str(adopted_file)
    env.pop("GATE_HOME", None)
    proc = subprocess.run(
        [sys.executable, str(ADAPTER), sub],
        input=json.dumps(payload, ensure_ascii=False).encode("utf-8"),
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        cwd=ROOT,
        env=env,
        timeout=30,
    )
    raw = proc.stdout.decode("utf-8", "replace").strip()
    out = json.loads(raw) if raw else {}
    return out, proc


def _run_checks(
    args: list[str],
    adopted_file: Path,
    env_override: dict[str, str] | None = None,
) -> subprocess.CompletedProcess[str]:
    env = dict(os.environ)
    env["GATE_ADOPTED_FILE"] = str(adopted_file)
    if env_override:
        env.update(env_override)
    return subprocess.run(
        [sys.executable, str(CHECKS_RUN), *args],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        env=env,
        timeout=60,
    )


def test_e2e_python_only_repo(tmp_path: Path) -> None:
    """Python-only 仓库端到端：Hook Adapter 全流程 + Project Check CLI 与 Layer Rule 拦截。"""
    bare = tmp_path / "py-remote.git"
    _init_bare_remote(bare)
    repo = tmp_path / "py-app"
    _init_git_repo(repo, remote=bare)

    (repo / "pyproject.toml").write_text(
        '[project]\nname = "py-app"\n', encoding="utf-8"
    )
    (repo / "README.md").write_text("# py-app\n\nClean docs.\n", encoding="utf-8")
    (repo / "src" / "service").mkdir(parents=True)
    (repo / "src" / "data").mkdir(parents=True)
    (repo / "tests").mkdir(parents=True)
    app_py = repo / "src" / "service" / "app.py"
    app_py.write_text("def greet() -> str:\n    return 'ok'\n", encoding="utf-8")
    (repo / "src" / "data" / "repo.py").write_text("VALUE = 1\n", encoding="utf-8")
    (repo / "tests" / "test_app.py").write_text(
        "def test_ok() -> None:\n    assert True\n", encoding="utf-8"
    )

    state_dir = tmp_path / "state"
    adopted_file = tmp_path / "adopted.json"

    # 1) Project Check CLI: --status -> --install -> --status
    r_status0 = _run_checks(["--status", "--target", str(repo)], adopted_file)
    assert r_status0.returncode == 1, r_status0.stdout + r_status0.stderr
    assert "Language Profile: python" in r_status0.stdout, r_status0.stdout

    r_install = _run_checks(["--install", "--target", str(repo)], adopted_file)
    assert r_install.returncode == 0, r_install.stdout + r_install.stderr
    assert "[tool.mypy]" in (repo / "pyproject.toml").read_text(encoding="utf-8")

    r_status1 = _run_checks(["--status", "--target", str(repo)], adopted_file)
    assert r_status1.returncode == 0, r_status1.stdout + r_status1.stderr

    # 2) 配置 Layer Rule 并验证越层导入拦截与修复
    (repo / "layer_rules.toml").write_text(
        'dirs = ["src"]\n'
        'write_sql_allowed_prefixes = ["src/data/"]\n'
        "[[import_deny]]\n"
        'path_prefix = "src/service/"\n'
        'layer = "service 层"\n'
        'modules = ["src.data"]\n',
        encoding="utf-8",
    )
    app_py.write_text(
        "from src.data import repo\n\ndef greet() -> int:\n    return repo.VALUE\n",
        encoding="utf-8",
    )
    r_arch_fail = _run_checks(["--mode", "arch", "--target", str(repo)], adopted_file)
    assert r_arch_fail.returncode == 1, r_arch_fail.stdout + r_arch_fail.stderr
    assert "src.data" in r_arch_fail.stdout, r_arch_fail.stdout

    app_py.write_text("def greet() -> str:\n    return 'clean'\n", encoding="utf-8")
    r_arch_ok = _run_checks(["--mode", "arch", "--target", str(repo)], adopted_file)
    assert r_arch_ok.returncode == 0, r_arch_ok.stdout + r_arch_ok.stderr

    # 提交并推送后验证 --mode all 通过
    _git(repo, "add", ".")
    _git(
        repo,
        "commit",
        "--no-verify",
        "-m",
        "chore: bootstrap py-app\n\n初始化项目。\n验证：e2e 初始化。",
    )
    branch = _git(repo, "rev-parse", "--abbrev-ref", "HEAD").stdout.strip()
    _git(repo, "push", "-u", "origin", branch)
    r_all = _run_checks(["--mode", "all", "--target", str(repo)], adopted_file)
    assert r_all.returncode == 0, r_all.stdout + r_all.stderr

    # 3) Hook Adapter 全流程：SessionStart -> 混淆编码命令拦截(US2) -> INV -> 分层验证 -> Stop 放行
    sid = str(uuid.uuid4())
    out, _ = _run_hook(
        "session", {"conversationId": sid, "cwd": str(repo)}, state_dir, adopted_file
    )
    assert out == {}, out

    out_enc, _ = _run_hook(
        "pre",
        {
            "conversationId": sid,
            "cwd": str(repo),
            "toolCall": {
                "name": "run_command",
                "args": {
                    "CommandLine": "powershell -EncodedCommand !!!not-valid-base64!!!"
                },
            },
        },
        state_dir,
        adopted_file,
    )
    assert out_enc.get("decision") == "deny", out_enc
    assert "R7-ENC" in str(out_enc.get("reason") or ""), out_enc

    # 未读先改已有文件 -> INV 拦截
    out_inv, _ = _run_hook(
        "pre",
        {
            "conversationId": sid,
            "cwd": str(repo),
            "toolCall": {"name": "edit_file", "args": {"Path": str(app_py)}},
        },
        state_dir,
        adopted_file,
    )
    assert out_inv.get("decision") == "deny", out_inv
    assert "INV" in str(out_inv.get("reason") or ""), out_inv

    # 读取后允许改
    _run_hook(
        "post",
        {
            "conversationId": sid,
            "cwd": str(repo),
            "toolCall": {"name": "read_file", "args": {"Path": str(app_py)}},
        },
        state_dir,
        adopted_file,
    )
    out_allow, _ = _run_hook(
        "pre",
        {
            "conversationId": sid,
            "cwd": str(repo),
            "toolCall": {"name": "edit_file", "args": {"Path": str(app_py)}},
        },
        state_dir,
        adopted_file,
    )
    assert out_allow == {"decision": "allow"}, out_allow
    _run_hook(
        "post",
        {
            "conversationId": sid,
            "cwd": str(repo),
            "toolCall": {"name": "edit_file", "args": {"Path": str(app_py)}},
        },
        state_dir,
        adopted_file,
    )

    # 存在测试套件时，仅跑静态检查 ruff 不能放行 Stop
    _run_hook(
        "post",
        {
            "conversationId": sid,
            "cwd": str(repo),
            "toolCall": {
                "name": "run_command",
                "args": {"CommandLine": "ruff check ."},
            },
            "output": "All checks passed!",
        },
        state_dir,
        adopted_file,
    )
    out_stop_block, _ = _run_hook(
        "stop", {"conversationId": sid, "cwd": str(repo)}, state_dir, adopted_file
    )
    assert out_stop_block.get("decision") == "continue", out_stop_block

    # 跑真实测试通过后 Stop 放行
    _run_hook(
        "post",
        {
            "conversationId": sid,
            "cwd": str(repo),
            "toolCall": {"name": "run_command", "args": {"CommandLine": "pytest -q"}},
            "output": "1 passed in 0.05s",
        },
        state_dir,
        adopted_file,
    )
    out_stop_pass, _ = _run_hook(
        "stop", {"conversationId": sid, "cwd": str(repo)}, state_dir, adopted_file
    )
    assert out_stop_pass == {}, out_stop_pass


def test_e2e_ts_js_only_repo(tmp_path: Path) -> None:
    """TS/JS-only 仓库端到端：前端浏览器验证闭环 + Dual-Track Guard + 缺 tsc 显式告警 + Layer Rule。"""
    bare = tmp_path / "ts-remote.git"
    _init_bare_remote(bare)
    repo = tmp_path / "ts-app"
    _init_git_repo(repo, remote=bare)

    (repo / "package.json").write_text(
        '{"name":"ts-app","scripts":{"test":"vitest run"}}\n', encoding="utf-8"
    )
    (repo / "tsconfig.json").write_text(
        '{"compilerOptions":{"strict":true}}\n', encoding="utf-8"
    )
    (repo / "src" / "ui").mkdir(parents=True)
    (repo / "src" / "server").mkdir(parents=True)
    app_tsx = repo / "src" / "ui" / "App.tsx"
    app_tsx.write_text("export function App() { return 'ok'; }\n", encoding="utf-8")
    (repo / "src" / "server" / "db.ts").write_text(
        "export const db = {};\n", encoding="utf-8"
    )
    (repo / "src" / "ui" / "App.test.tsx").write_text(
        "export const testPlaceholder = true;\n", encoding="utf-8"
    )

    state_dir = tmp_path / "state"
    adopted_file = tmp_path / "adopted.json"

    # 1) Language Profile & --install（绝不为 TS/JS 项目生成 pyproject.toml）
    r_status0 = _run_checks(["--status", "--target", str(repo)], adopted_file)
    assert r_status0.returncode == 1, r_status0.stdout + r_status0.stderr
    assert "Language Profile: ts/js (.)" in r_status0.stdout, r_status0.stdout

    r_install = _run_checks(["--install", "--target", str(repo)], adopted_file)
    assert r_install.returncode == 0, r_install.stdout + r_install.stderr
    assert not (repo / "pyproject.toml").exists()

    r_status1 = _run_checks(["--status", "--target", str(repo)], adopted_file)
    assert r_status1.returncode == 0, r_status1.stdout + r_status1.stderr

    # 2) Dual-Track Universal Guard (--mode guard) 拦截各类违规，修复后放行
    secret_val = "sk-" + "a1b2c3d4e5f6g7h8i9j0k1l2m3n4o5p6"
    app_tsx.write_text(
        'import fs from "node:fs";\n'
        "// @ts-ignore\n"
        f'const key = "{secret_val}";\n'
        "export function App(x: unknown) {\n"
        "  try { debugger; return (x as any) && fs && key; } catch {}\n"
        "}\n",
        encoding="utf-8",
    )
    r_guard_fail = _run_checks(["--mode", "guard", "--target", str(repo)], adopted_file)
    assert r_guard_fail.returncode == 1, r_guard_fail.stdout + r_guard_fail.stderr
    assert "@ts-ignore" in r_guard_fail.stdout
    assert "as any" in r_guard_fail.stdout
    assert "catch" in r_guard_fail.stdout
    assert "debugger" in r_guard_fail.stdout
    assert "node:fs" in r_guard_fail.stdout

    app_tsx.write_text("export function App() { return 'clean'; }\n", encoding="utf-8")
    r_guard_ok = _run_checks(["--mode", "guard", "--target", str(repo)], adopted_file)
    assert r_guard_ok.returncode == 0, r_guard_ok.stdout + r_guard_ok.stderr

    # 3) Layer Rule (--mode arch) 拦截前端越层导入 server
    (repo / "layer_rules.toml").write_text(
        'dirs = ["src"]\n'
        "[[import_deny]]\n"
        'path_prefix = "src/ui/"\n'
        'layer = "前端 UI 层"\n'
        'modules = ["src/server"]\n',
        encoding="utf-8",
    )
    app_tsx.write_text(
        'import { db } from "../server/db";\nexport const x = db;\n', encoding="utf-8"
    )
    r_arch_fail = _run_checks(["--mode", "arch", "--target", str(repo)], adopted_file)
    assert r_arch_fail.returncode == 1, r_arch_fail.stdout + r_arch_fail.stderr
    assert "server" in r_arch_fail.stdout, r_arch_fail.stdout

    app_tsx.write_text("export function App() { return 'clean'; }\n", encoding="utf-8")
    r_arch_ok = _run_checks(["--mode", "arch", "--target", str(repo)], adopted_file)
    assert r_arch_ok.returncode == 0, r_arch_ok.stdout + r_arch_ok.stderr

    # 4) 缺失 tsc 时 --mode all 显式告警而非静默跳过
    _git(repo, "add", ".")
    _git(
        repo,
        "commit",
        "--no-verify",
        "-m",
        "chore: bootstrap ts-app\n\n初始化 TS 项目。\n验证：e2e 初始化。",
    )
    branch = _git(repo, "rev-parse", "--abbrev-ref", "HEAD").stdout.strip()
    _git(repo, "push", "-u", "origin", branch)

    # 仅保留 git 所在目录，确保 PATH 中无全局 tsc
    git_bin = Path(
        subprocess.check_output(
            ["where" if os.name == "nt" else "which", "git"], text=True
        ).splitlines()[0]
    ).parent
    r_all_no_tsc = _run_checks(
        ["--mode", "all", "--target", str(repo)],
        adopted_file,
        env_override={"PATH": str(git_bin)},
    )
    assert r_all_no_tsc.returncode == 0, r_all_no_tsc.stdout + r_all_no_tsc.stderr
    assert (
        "WARNING" in r_all_no_tsc.stdout
        and "tsconfig.json" in r_all_no_tsc.stdout
        and "tsc" in r_all_no_tsc.stdout
    ), r_all_no_tsc.stdout

    # 5) Hook Adapter：修改前端文件后，仅跑测试仍需浏览器验证，内置 browser subagent 放行(US12)
    sid = str(uuid.uuid4())
    _run_hook(
        "session", {"conversationId": sid, "cwd": str(repo)}, state_dir, adopted_file
    )
    _run_hook(
        "post",
        {
            "conversationId": sid,
            "cwd": str(repo),
            "toolCall": {"name": "read_file", "args": {"Path": str(app_tsx)}},
        },
        state_dir,
        adopted_file,
    )
    _run_hook(
        "post",
        {
            "conversationId": sid,
            "cwd": str(repo),
            "toolCall": {"name": "edit_file", "args": {"Path": str(app_tsx)}},
        },
        state_dir,
        adopted_file,
    )
    _run_hook(
        "post",
        {
            "conversationId": sid,
            "cwd": str(repo),
            "toolCall": {"name": "run_command", "args": {"CommandLine": "npm test"}},
            "output": "1 passed",
        },
        state_dir,
        adopted_file,
    )
    out_need_browser, _ = _run_hook(
        "stop", {"conversationId": sid, "cwd": str(repo)}, state_dir, adopted_file
    )
    assert out_need_browser.get("decision") == "continue", out_need_browser
    reason_upper = str(out_need_browser.get("reason") or "").upper()
    assert "FRONTEND" in reason_upper or "CHROME" in reason_upper, out_need_browser

    _run_hook(
        "post",
        {
            "conversationId": sid,
            "cwd": str(repo),
            "toolCall": {
                "name": "invoke_subagent",
                "args": {"TypeName": "browser", "Prompt": "verify UI"},
            },
        },
        state_dir,
        adopted_file,
    )
    out_pass, _ = _run_hook(
        "stop", {"conversationId": sid, "cwd": str(repo)}, state_dir, adopted_file
    )
    assert out_pass == {}, out_pass


def test_e2e_monorepo_fullstack_repo(tmp_path: Path) -> None:
    """全栈 Monorepo 端到端：子目录定位 .git 根、混合 Language Profile、跨语言共享 Layer Rule 与人机解耦提交。"""
    bare = tmp_path / "mono-remote.git"
    _init_bare_remote(bare)
    repo = tmp_path / "fullstack-mono"
    _init_git_repo(repo, remote=bare)

    # backend/ (Python) + frontend/ (TS/JS)
    (repo / "backend" / "api").mkdir(parents=True)
    (repo / "backend" / "db").mkdir(parents=True)
    (repo / "backend" / "pyproject.toml").write_text(
        '[project]\nname = "backend"\n', encoding="utf-8"
    )
    py_api = repo / "backend" / "api" / "handler.py"
    py_api.write_text("def handle() -> str:\n    return 'ok'\n", encoding="utf-8")
    (repo / "backend" / "db" / "store.py").write_text("STORE = {}\n", encoding="utf-8")

    (repo / "frontend" / "src").mkdir(parents=True)
    (repo / "frontend" / "package.json").write_text(
        '{"name":"frontend"}\n', encoding="utf-8"
    )
    ts_view = repo / "frontend" / "src" / "view.ts"
    ts_view.write_text("export const view = 'ok';\n", encoding="utf-8")
    (repo / "frontend" / "src" / "server_only.ts").write_text(
        "export const secret = 1;\n", encoding="utf-8"
    )

    adopted_file = tmp_path / "adopted.json"

    # 1) 从子目录调用 --status 与 --install，自动向上定位 .git 根并识别 fullstack Profile
    r_status0 = _run_checks(
        ["--status", "--target", str(repo / "frontend" / "src")], adopted_file
    )
    assert r_status0.returncode == 1, r_status0.stdout + r_status0.stderr
    assert "Language Profile: fullstack" in r_status0.stdout, r_status0.stdout
    assert "backend" in r_status0.stdout and "frontend" in r_status0.stdout, (
        r_status0.stdout
    )

    r_install = _run_checks(
        ["--install", "--target", str(repo / "backend" / "api")], adopted_file
    )
    assert r_install.returncode == 0, r_install.stdout + r_install.stderr
    assert (repo / "layer_rules.toml").is_file()
    assert (repo / ".pre-commit-config.yaml").is_file()

    r_status1 = _run_checks(
        ["--status", "--target", str(repo / "frontend")], adopted_file
    )
    assert r_status1.returncode == 0, r_status1.stdout + r_status1.stderr

    # 2) 跨语言共享 Layer Rule 同时拦截 Python 与 TS/JS 违规
    (repo / "layer_rules.toml").write_text(
        'dirs = ["backend", "frontend"]\n'
        "[[import_deny]]\n"
        'path_prefix = "backend/api/"\n'
        'layer = "backend api 层"\n'
        'modules = ["backend.db"]\n\n'
        "[[import_deny]]\n"
        'path_prefix = "frontend/src/"\n'
        'layer = "frontend UI 层"\n'
        'modules = ["frontend/src/server_only"]\n',
        encoding="utf-8",
    )
    py_api.write_text(
        "from backend.db import store\n\ndef handle() -> dict:\n    return store.STORE\n",
        encoding="utf-8",
    )
    ts_view.write_text(
        'import { secret } from "./server_only";\nexport const view = secret;\n',
        encoding="utf-8",
    )

    r_arch_fail = _run_checks(
        ["--mode", "arch", "--target", str(repo / "frontend")], adopted_file
    )
    assert r_arch_fail.returncode == 1, r_arch_fail.stdout + r_arch_fail.stderr
    assert "backend/api/handler.py" in r_arch_fail.stdout, r_arch_fail.stdout
    assert "frontend/src/view.ts" in r_arch_fail.stdout, r_arch_fail.stdout

    # 修复两侧违规
    py_api.write_text("def handle() -> str:\n    return 'clean'\n", encoding="utf-8")
    ts_view.write_text("export const view = 'clean';\n", encoding="utf-8")
    r_arch_ok = _run_checks(["--mode", "arch", "--target", str(repo)], adopted_file)
    assert r_arch_ok.returncode == 0, r_arch_ok.stdout + r_arch_ok.stderr

    # 3) 人机解耦提交流程：无任何 Agent 会话状态文件，人类通过真实 Git 钩子提交并推送
    _git(repo, "add", ".")
    _git(
        repo,
        "commit",
        "--no-verify",
        "-m",
        "chore: install checks\n\n初始化全栈仓库。\n验证：e2e 初始化。",
    )

    (repo / "README.md").write_text(
        "# Fullstack Monorepo\n\nHuman edit.\n", encoding="utf-8"
    )
    _git(repo, "add", "README.md")
    _git(
        repo,
        "commit",
        "-m",
        "docs: add monorepo readme\n\n补充全栈仓库说明。\n验证：人类终端触发真实 Git 钩子提交通过。",
    )
    branch = _git(repo, "rev-parse", "--abbrev-ref", "HEAD").stdout.strip()
    _git(repo, "push", "-u", "origin", branch)

    r_all = _run_checks(
        ["--mode", "all", "--target", str(repo / "backend")], adopted_file
    )
    assert r_all.returncode == 0, r_all.stdout + r_all.stderr


def test_release_hygiene_no_local_paths_or_runtime_artifacts() -> None:
    """开源发布卫生检查：所有受跟踪文件零本机硬编码路径、零运行时产物残留。"""
    tracked = _git(ROOT, "ls-files").stdout.splitlines()
    assert tracked, "git ls-files should not be empty"

    forbidden_artifacts = [
        f
        for f in tracked
        if f.startswith("data/")
        or f == "adopted.json"
        or "__pycache__" in f
        or f.endswith(".pyc")
    ]
    assert not forbidden_artifacts, (
        f"Tracked runtime artifacts found: {forbidden_artifacts}"
    )

    local_path_patterns = [
        re.compile(
            r"[A-Za-z]:\\Users\\(?!<user>|example|alice|bob|test)[^\\\s\"'`]+", re.I
        ),
        re.compile(r"[A-Za-z]:\\python\\python\.exe", re.I),
    ]
    self_file = Path(__file__).resolve()
    hits: list[str] = []
    for rel in tracked:
        file_path = ROOT / rel
        if not file_path.is_file() or file_path.resolve() == self_file:
            continue
        text = file_path.read_text(encoding="utf-8", errors="replace")
        for lineno, line in enumerate(text.splitlines(), 1):
            if any(pat.search(line) for pat in local_path_patterns):
                hits.append(f"{rel}:{lineno}: {line.strip()[:120]}")
    assert not hits, "Hardcoded local machine paths found:\n" + "\n".join(hits)
