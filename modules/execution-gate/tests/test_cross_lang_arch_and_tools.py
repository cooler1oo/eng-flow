#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""跨语言声明式 Layer Rule 与本地工具自适应告警测试。"""

from __future__ import annotations

import os
import shutil
import stat
import subprocess
import sys
import tempfile
from pathlib import Path

KIT = Path(__file__).resolve().parent.parent
TOOLS_ROOT = KIT.parent.parent / "tools"
RUNNER = KIT / "checks" / "run.py"
TEMPLATE_ROOT = KIT / "checks" / "template"
if str(TOOLS_ROOT) not in sys.path:
    sys.path.insert(0, str(TOOLS_ROOT))

from eng_checks import arch, ts_guard  # noqa: E402


def _run_cli(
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


def _init_git_repo(repo: Path) -> None:
    repo.mkdir(parents=True, exist_ok=True)
    for cmd in (
        ["git", "init"],
        ["git", "config", "user.name", "Test Human"],
        ["git", "config", "user.email", "human@example.com"],
    ):
        res = subprocess.run(
            cmd, cwd=str(repo), capture_output=True, text=True, timeout=30
        )
        assert res.returncode == 0, res.stdout + res.stderr


def _write_fake_bin(bin_dir: Path, name: str, exit_code: int, message: str) -> Path:
    """跨平台构造本地 node_modules/.bin 可执行桩脚本（零 Node 依赖）。"""
    bin_dir.mkdir(parents=True, exist_ok=True)
    if os.name == "nt":
        path = bin_dir / f"{name}.cmd"
        path.write_text(
            f"@echo off\r\necho {message}\r\nexit /b {exit_code}\r\n", encoding="utf-8"
        )
        return path
    path = bin_dir / name
    path.write_text(
        f"#!/bin/sh\necho '{message}'\nexit {exit_code}\n", encoding="utf-8"
    )
    path.chmod(path.stat().st_mode | stat.S_IXUSR)
    return path


def test_extract_ts_imports_ignores_fake_imports_in_strings_and_comments() -> None:
    """多行 import/export/require/import() 准确提取，注释与字符串内的伪导入不被误报。"""
    src = (
        "// import { fake1 } from '../store/db';\n"
        "/* export * from '../store/db'; require('pg'); import('mysql2'); */\n"
        "const doc1 = \"import { fake2 } from '../store/db'\";\n"
        'const doc2 = \'const x = require("pg"); const y = import("mysql2");\';\n'
        "const tpl = `export { a } from '../store/db' and require('sqlite3')`;\n"
        "const re = /https?:\\/\\//;\n"
        "import {\n"
        "  saveOrder,\n"
        "  loadOrder,\n"
        "} from '../store/order';\n"
        "export {\n"
        "  OrderRepo,\n"
        "} from '../infra/repo.js';\n"
        "const pg = require('pg');\n"
        "const mod = await import(\n"
        "  'mysql2/promise'\n"
        ");\n"
    )
    found = ts_guard.extract_ts_imports(src)
    specs = [spec for _, spec in found]
    assert specs == [
        "../store/order",
        "../infra/repo.js",
        "pg",
        "mysql2/promise",
    ], found
    # 行号应指向真实导入语句起始行
    lines = [ln for ln, _ in found]
    assert lines == [7, 11, 14, 15], found


def test_shared_layer_rules_enforce_imports_write_sql_and_drivers_for_python_and_ts() -> (
    None
):
    """同一份声明式 layer_rules 规则对 Python 与 TS/JS 均准确拦截跨层导入、写 SQL 与直连驱动。"""
    rules: dict[str, object] = {
        "dirs": ["."],
        "write_sql_allowed_prefixes": ["src/store/", "frontend/src/data/"],
        "import_deny": [
            {
                "path_prefix": "src/domain/",
                "layer": "领域层",
                "modules": ["src.store", "src/infra", "@app/store"],
            }
        ],
        "driver_deny": [
            {
                "modules": ["psycopg", "pg", "@prisma/client", "sqlite3"],
                "allowed_prefixes": ["src/store/", "frontend/src/data/"],
            }
        ],
    }

    # 1) Python 违规：跨层导入 + 非数据层写 SQL + 直连数据库驱动
    py_bad = (
        "from src.store.repo import save\n"
        "import psycopg\n"
        'SQL = "INSERT INTO orders (id) VALUES (1)"\n'
    )
    py_violations = arch.check_file("src/domain/order.py", py_bad, rules)
    py_rules = {v.rule for v in py_violations}
    assert py_rules == {"领域层依赖违规", "不得直连数据库驱动", "禁止越层写库"}, [
        str(v) for v in py_violations
    ]

    # 2) TS 违规：相对路径归一导入 + 别名模块前缀 + 多行 export/require/import() + 写 SQL + 直连驱动
    ts_bad = (
        "// import { ignored } from '../store/db';\n"
        "// INSERT INTO orders (id) VALUES (1);\n"
        "const fake = \"import { x } from '../store/db'; require('pg');\";\n"
        "import {\n"
        "  saveOrder,\n"
        "} from '../store/order.ts';\n"
        "export * from '../infra/client';\n"
        "import { helper } from '../store_utils/helper';\n"  # 同前缀不同目录，不应误报
        "const repo = require('@app/store/user');\n"
        "const prisma = await import('@prisma/client');\n"
        "import { Pool } from 'pg/lib/pool';\n"
        "const q = `\n"
        "  DELETE FROM orders\n"
        "  WHERE id = ${id}\n"
        "`;\n"
    )
    ts_violations = arch.check_file("src/domain/order.ts", ts_bad, rules)
    by_rule = [(v.line, v.rule, v.detail) for v in ts_violations]
    # 跨层导入：第 4 行 (../store/order.ts)、第 7 行 (../infra/client)、第 9 行 (@app/store/user)
    import_lines = {v.line for v in ts_violations if v.rule == "领域层依赖违规"}
    assert import_lines == {4, 7, 9}, by_rule
    # 直连驱动：第 10 行 (@prisma/client)、第 11 行 (pg/lib/pool)
    driver_lines = {v.line for v in ts_violations if v.rule == "不得直连数据库驱动"}
    assert driver_lines == {10, 11}, by_rule
    # 非数据层写 SQL：第 12 行模板字符串，第 2 行注释不误报
    sql_lines = {v.line for v in ts_violations if v.rule == "禁止越层写库"}
    assert sql_lines == {12}, by_rule

    # 3) 数据层白名单内的 TS 文件写 SQL 与直连驱动均放行
    ts_data_ok = (
        "import { Pool } from 'pg';\n"
        "const sql = 'UPDATE users SET active = 1 WHERE id = $1';\n"
    )
    assert arch.check_file("frontend/src/data/user_repo.ts", ts_data_ok, rules) == []


def test_monorepo_cli_mode_arch_enforces_cross_language_layer_rules() -> None:
    """全栈 Monorepo 临时仓库通过 checks/run.py --mode arch 同时拦截 Python 与 TS/JS 越层违规。"""
    with tempfile.TemporaryDirectory() as td:
        repo = Path(td) / "monorepo"
        _init_git_repo(repo)
        (repo / "tools").mkdir()
        shutil.copytree(TOOLS_ROOT / "eng_checks", repo / "tools" / "eng_checks")
        (repo / "layer_rules.toml").write_text(
            'dirs = ["backend", "frontend"]\n'
            'write_sql_allowed_prefixes = ["backend/data/", "frontend/data/"]\n'
            "\n"
            "[[import_deny]]\n"
            'path_prefix = "backend/domain/"\n'
            'layer = "后端领域层"\n'
            'modules = ["backend.data"]\n'
            "\n"
            "[[import_deny]]\n"
            'path_prefix = "frontend/domain/"\n'
            'layer = "前端领域层"\n'
            'modules = ["frontend/data"]\n'
            "\n"
            "[[driver_deny]]\n"
            'modules = ["sqlite3", "pg"]\n'
            'allowed_prefixes = ["backend/data/", "frontend/data/"]\n',
            encoding="utf-8",
        )

        # Python 后端违规
        (repo / "backend" / "domain").mkdir(parents=True)
        (repo / "backend" / "domain" / "svc.py").write_text(
            "from backend.data import db\nimport sqlite3\n",
            encoding="utf-8",
        )
        # TS/JS 前端违规
        (repo / "frontend" / "domain").mkdir(parents=True)
        (repo / "frontend" / "domain" / "view.tsx").write_text(
            "import { query } from '../data/client';\n"
            "import { Pool } from 'pg';\n"
            "const sql = 'INSERT INTO logs (msg) VALUES (1)';\n",
            encoding="utf-8",
        )

        res = _run_cli(["--mode", "arch", "--target", str(repo)])
        assert res.returncode == 1, res.stdout + res.stderr
        assert "backend/domain/svc.py" in res.stdout, res.stdout
        assert "frontend/domain/view.tsx" in res.stdout, res.stdout
        assert "后端领域层依赖违规" in res.stdout, res.stdout
        assert "前端领域层依赖违规" in res.stdout, res.stdout
        assert "禁止越层写库" in res.stdout, res.stdout
        assert "不得直连数据库驱动" in res.stdout, res.stdout

        # 修复两处违规后重跑应通过
        (repo / "backend" / "domain" / "svc.py").write_text(
            "VALUE = 1\n", encoding="utf-8"
        )
        (repo / "frontend" / "domain" / "view.tsx").write_text(
            "export const value = 1;\n", encoding="utf-8"
        )
        res_ok = _run_cli(["--mode", "arch", "--target", str(repo)])
        assert res_ok.returncode == 0, res_ok.stdout + res_ok.stderr


def test_missing_tsc_with_tsconfig_emits_explicit_warning() -> None:
    """存在 tsconfig.json（根目录或 Monorepo 一级子目录）但找不到 tsc 时，必须输出显式告警。"""
    with tempfile.TemporaryDirectory() as td:
        repo = Path(td) / "mono-missing-tsc"
        _init_git_repo(repo)
        (repo / "backend").mkdir()
        (repo / "backend" / "pyproject.toml").write_text(
            "[project]\nname='api'\n", encoding="utf-8"
        )
        (repo / "frontend").mkdir()
        (repo / "frontend" / "package.json").write_text(
            '{"name":"web"}\n', encoding="utf-8"
        )
        (repo / "frontend" / "tsconfig.json").write_text("{}\n", encoding="utf-8")

        # 清空 PATH 确保不会命中本机全局 tsc
        clean_env = dict(os.environ)
        clean_env["PATH"] = ""

        res = _run_cli(["--mode", "all", "--target", str(repo)], env=clean_env)
        combined = res.stdout + res.stderr
        assert res.returncode == 0, combined
        assert "WARNING" in combined or "告警" in combined, combined
        assert "tsconfig.json" in combined and "tsc" in combined, combined


def test_adaptive_local_tools_prefer_local_node_modules_and_enforce_failures() -> None:
    """本地存在 tsc / Biome / ESLint 时自适应调用（优先 node_modules/.bin），失败时返回非 0。"""
    with tempfile.TemporaryDirectory() as td:
        root = Path(td)
        repo = root / "mono-tools"
        _init_git_repo(repo)
        frontend = repo / "frontend"
        frontend.mkdir()
        (frontend / "package.json").write_text('{"name":"web"}\n', encoding="utf-8")
        (frontend / "tsconfig.json").write_text("{}\n", encoding="utf-8")
        (frontend / "biome.json").write_text("{}\n", encoding="utf-8")
        (frontend / "eslint.config.js").write_text(
            "export default [];\n", encoding="utf-8"
        )

        # 构造 PATH 上的全局 tsc（应被本地 node_modules/.bin/tsc 覆盖）
        global_bin = root / "global_bin"
        _write_fake_bin(global_bin, "tsc", 1, "GLOBAL_TSC_SHOULD_NOT_RUN")

        # 构造项目本地 node_modules/.bin 下的 tsc、biome、eslint（全部通过）
        local_bin = frontend / "node_modules" / ".bin"
        _write_fake_bin(local_bin, "tsc", 0, "LOCAL_TSC_OK")
        _write_fake_bin(local_bin, "biome", 0, "LOCAL_BIOME_OK")
        _write_fake_bin(local_bin, "eslint", 0, "LOCAL_ESLINT_OK")

        env = dict(os.environ)
        env["PATH"] = str(global_bin) + os.pathsep + env.get("PATH", "")

        res_ok = _run_cli(["--mode", "all", "--target", str(repo)], env=env)
        out_ok = res_ok.stdout + res_ok.stderr
        assert res_ok.returncode == 0, out_ok
        assert "LOCAL_TSC_OK" in out_ok, out_ok
        assert "GLOBAL_TSC_SHOULD_NOT_RUN" not in out_ok, out_ok
        assert "LOCAL_BIOME_OK" in out_ok, out_ok
        assert "LOCAL_ESLINT_OK" in out_ok, out_ok
        assert "WARNING" not in out_ok, out_ok

        # 当本地 eslint 报错时，--mode all 应返回非 0
        _write_fake_bin(local_bin, "eslint", 1, "LOCAL_ESLINT_FAIL")
        res_fail = _run_cli(["--mode", "all", "--target", str(repo)], env=env)
        out_fail = res_fail.stdout + res_fail.stderr
        assert res_fail.returncode == 1, out_fail
        assert "LOCAL_ESLINT_FAIL" in out_fail, out_fail
