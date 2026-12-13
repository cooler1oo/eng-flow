#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Dual-Track Universal Guard (TS/JS) regression tests."""

from __future__ import annotations

import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

KIT = Path(__file__).resolve().parent.parent
TOOLS_ROOT = KIT.parent.parent / "tools"
TEMPLATE_ROOT = KIT / "checks" / "template"
if str(TOOLS_ROOT) not in sys.path:
    sys.path.insert(0, str(TOOLS_ROOT))

from eng_checks import ts_guard  # noqa: E402


def test_track_a_detects_secrets_in_raw_strings_and_exempts_placeholders_and_tests() -> (
    None
):
    """轨道 A 在原始文本中检出高危密钥，豁免占位符与测试文件。"""
    src = (
        'const openai = "sk-proj-1234567890abcdefghijklmnop";\n'
        'const gh = "ghp_1234567890abcdefghijklmnopqrstuv";\n'
        'const aws = "AKIA1234567890ABCDEF";\n'
        'const pem = "-----BEGIN RSA PRIVATE KEY-----";\n'
        'const safe = "sk-proj-YOUR_OPENAI_API_KEY_PLACEHOLDER";\n'
        'const dummy = "AKIAEXAMPLE000000000";\n'
    )
    violations = ts_guard.check_file("src/config.ts", src)
    lines = {v.line for v in violations if v.rule == "密钥泄露"}
    assert lines == {1, 2, 3, 4}, [str(v) for v in violations]

    # 测试文件（*.test.*, *.spec.*, __tests__/, tests/）应豁免模拟密钥
    for test_path in (
        "src/config.test.ts",
        "src/config.spec.tsx",
        "src/__tests__/auth.ts",
        "tests/fixtures/keys.js",
    ):
        assert ts_guard.check_file(test_path, src) == [], test_path


def test_track_a_blocks_env_staging_and_allows_templates() -> None:
    """轨道 A 拦截 .env / .env.local 等真实环境文件，放行 .env.example 等模板。"""
    staged = [
        ".env",
        "frontend/.env.local",
        "backend/.env.production",
        ".env.example",
        "frontend/.env.sample",
        ".env.template",
        "src/index.ts",
    ]
    violations = ts_guard.check_staged_paths(staged)
    flagged = {v.path for v in violations}
    assert flagged == {".env", "frontend/.env.local", "backend/.env.production"}, [
        str(v) for v in violations
    ]


def test_lexer_preserves_line_numbers_regex_literals_and_template_interpolations() -> (
    None
):
    """词法器剥离注释与字符串，保留行号、正则字面量（/https?:\\/\\//、/\\/\\*/）及模板插值。"""
    src = (
        "const urlRe = /https?:\\/\\//;\n"
        "const blockRe = /\\/\\*/g;\n"
        "const charClassRe = /[/]/;\n"
        "const div = a / b / c;\n"
        'const text = "as any // not a comment /* still string */";\n'
        "// line comment with as any\n"
        "/* multi-line\n"
        "   comment with debugger; */\n"
        "const tpl = `prefix ${x as any} mid ${`nested ${y as any}`} suffix`;\n"
        "debugger;\n"
    )
    stripped = ts_guard.strip_ts_js(src)
    lines = stripped.splitlines()
    assert len(lines) == len(src.splitlines())
    # 正则字面量后的代码绝未被截断，第 10 行的 debugger; 完整保留
    assert "debugger;" in lines[9], stripped
    # 普通字符串与注释里的内容被剥离，不残留 as any / debugger;
    assert "as any" not in lines[4]
    assert "as any" not in lines[5]
    assert "debugger;" not in lines[7]
    # 模板插值内的表达式代码（含嵌套模板插值）完整保留
    assert "x as any" in lines[8], lines[8]
    assert "y as any" in lines[8], lines[8]

    # strip_strings=False 仅剥离注释、保留字符串内容（供 import / Layer Rule 复用）
    comments_only = ts_guard.strip_ts_js(src, strip_strings=False)
    co_lines = comments_only.splitlines()
    assert len(co_lines) == len(src.splitlines())
    assert '"as any // not a comment /* still string */"' in co_lines[4]
    assert "as any" not in co_lines[5]
    assert "debugger;" not in co_lines[7]
    assert "debugger;" in co_lines[9]


def test_track_b_detects_ts_ignore_as_any_empty_catch_and_debugger() -> None:
    """轨道 B 检出 @ts-ignore、无说明 as any（含模板插值）、空 catch {}、debugger; 且无字符串误报。"""
    src = (
        "const re = /https?:\\/\\//;\n"  # line 1: 正则不应截断后续扫描
        "const re2 = /\\/\\*/;\n"  # line 2: 正则含 /* 不应误判为块注释
        "// @ts-ignore\n"  # line 3: 命中 @ts-ignore
        "const a = foo as any;\n"  # line 4: 命中无说明 as any
        "const b = bar as any; // third-party SDK lacks generic\n"  # line 5: 同行有说明，放行
        "// legacy API returns untyped JSON payload\n"  # line 6
        "const c = baz as any;\n"  # line 7: 上一行有说明，放行
        "const msg = `hello ${x as any}`;\n"  # line 8: 模板插值内无说明 as any，命中
        'const fake = "@ts-ignore as any catch (e) {} debugger;";\n'  # line 9: 字符串内不误报
        "try { work(); } catch (e) {}\n"  # line 10: 空 catch 命中
        "try { work(); } catch {}\n"  # line 11: 无参空 catch 命中
        "try { work(); } catch (e) {\n"  # line 12
        "  // ignored\n"  # line 13
        "}\n"  # line 14: 仅有注释的空 catch 命中
        "try { work(); } catch (e) { report(e); }\n"  # line 15: 非空 catch 放行
        "debugger;\n"  # line 16: debugger 命中
        "const d = obj.debugger;\n"  # line 17: 属性访问不误报
    )
    violations = ts_guard.check_file("src/service.ts", src)
    by_rule = {(v.rule, v.line) for v in violations}
    assert ("禁止 @ts-ignore", 3) in by_rule, by_rule
    assert ("无说明 as any", 4) in by_rule, by_rule
    assert ("无说明 as any", 8) in by_rule, by_rule
    assert ("空 catch", 10) in by_rule, by_rule
    assert ("空 catch", 11) in by_rule, by_rule
    assert ("空 catch", 12) in by_rule, by_rule
    assert ("残留 debugger", 16) in by_rule, by_rule
    # 确认没有多报（如 line 5, 7, 9, 15, 17）
    assert len(by_rule) == 7, by_rule


def test_track_b_test_files_exempt_as_any_and_empty_catch_only() -> None:
    """测试文件豁免 as any 与空 catch {}，但仍拦截 @ts-ignore 与 debugger;。"""
    src = (
        "// @ts-ignore\n"
        "const x = mock as any;\n"
        "try { run(); } catch (e) {}\n"
        "debugger;\n"
    )
    for test_path in (
        "src/foo.test.ts",
        "src/foo.spec.js",
        "src/__tests__/a.ts",
        "tests/a.tsx",
    ):
        violations = ts_guard.check_file(test_path, src)
        rules = {v.rule for v in violations}
        assert rules == {"禁止 @ts-ignore", "残留 debugger"}, (test_path, rules)


def test_extract_ts_imports_handles_multiline_and_all_import_forms() -> None:
    """可复用导入提取器支持多行 import/export/require/import() 且忽略注释中的假导入。"""
    src = (
        "// import fs from 'fs'\n"  # line 1: 注释忽略
        "/* export { x } from 'net' */\n"  # line 2: 块注释忽略
        "import {\n"  # line 3
        "  readFile,\n"  # line 4
        "} from 'node:fs/promises';\n"  # line 5
        "import 'reflect-metadata';\n"  # line 6
        "export * from './utils';\n"  # line 7
        'const cp = require("child_process");\n'  # line 8
        "const mod = await import('tls');\n"  # line 9
    )
    imports = ts_guard.extract_ts_imports(src)
    modules = [mod for _, mod in imports]
    assert modules == [
        "node:fs/promises",
        "reflect-metadata",
        "./utils",
        "child_process",
        "tls",
    ], imports
    assert [ln for ln, _ in imports] == [3, 6, 7, 8, 9], imports


def test_track_b_blocks_node_server_imports_in_frontend_only() -> None:
    """前端文件越权导入 Node 服务端模块被拦截，后端/脚本/配置文件放行。"""
    src = (
        "import fs from 'fs';\n"
        "import { exec } from 'node:child_process';\n"
        "import net from 'net';\n"
        "import tls from 'tls';\n"
        "import React from 'react';\n"
    )
    for fe_path in (
        "src/components/Uploader.tsx",
        "frontend/src/api.ts",
        "apps/web/pages/home.ts",
    ):
        violations = ts_guard.check_file(fe_path, src)
        flagged = [(v.line, v.rule) for v in violations]
        assert flagged == [
            (1, "前端越权导入 Node 模块"),
            (2, "前端越权导入 Node 模块"),
            (3, "前端越权导入 Node 模块"),
            (4, "前端越权导入 Node 模块"),
        ], (fe_path, flagged)

    # 后端 / 服务端 API / 脚本 / 配置文件允许导入 Node 模块
    for be_path in (
        "backend/src/worker.ts",
        "server/index.ts",
        "frontend/src/api/route.ts",
        "scripts/build.mjs",
        "vite.config.ts",
    ):
        assert ts_guard.check_file(be_path, src) == [], be_path


def _git(repo: Path, *args: str) -> None:
    res = subprocess.run(
        ["git", *args],
        cwd=str(repo),
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=30,
    )
    assert res.returncode == 0, res.stdout + res.stderr


def test_cli_ts_guard_and_run_py_integration_in_temp_git_repo() -> None:
    """端到端验证 eng_checks --ts-guard、checks/run.py --mode guard 与 .pre-commit-config.yaml 接入。"""
    pre_commit_cfg = (TEMPLATE_ROOT / ".pre-commit-config.yaml").read_text(
        encoding="utf-8"
    )
    assert "ts-universal-guard" in pre_commit_cfg
    assert "--ts-guard" in pre_commit_cfg

    with tempfile.TemporaryDirectory() as td:
        repo = Path(td) / "ts-app"
        repo.mkdir()
        _git(repo, "init")
        _git(repo, "config", "user.name", "Test")
        _git(repo, "config", "user.email", "test@example.com")

        (repo / "tools").mkdir()
        shutil.copytree(TOOLS_ROOT / "eng_checks", repo / "tools" / "eng_checks")
        shutil.copy2(TEMPLATE_ROOT / "layer_rules.toml", repo / "layer_rules.toml")

        src_dir = repo / "frontend" / "src"
        src_dir.mkdir(parents=True)
        bad_ts = src_dir / "app.ts"
        bad_ts.write_text(
            "const re = /https?:\\/\\//;\n"
            'const k = "sk-proj-1234567890abcdefghijklmnop";\n'
            "const tpl = `${x as any}`;\n",
            encoding="utf-8",
        )
        (repo / ".env").write_text("SECRET=123\n", encoding="utf-8")
        (repo / ".env.example").write_text("SECRET=YOUR_SECRET\n", encoding="utf-8")
        _git(repo, "add", ".env", ".env.example", "frontend/src/app.ts")

        r_fail = subprocess.run(
            [sys.executable, "-B", "-m", "tools.eng_checks", "--ts-guard"],
            cwd=str(repo),
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=30,
        )
        assert r_fail.returncode == 1, r_fail.stdout + r_fail.stderr
        assert "禁止暂存 .env" in r_fail.stdout, r_fail.stdout
        assert "密钥泄露" in r_fail.stdout, r_fail.stdout
        assert "无说明 as any" in r_fail.stdout, r_fail.stdout

        # checks/run.py --mode guard 同样拦截
        r_runner_fail = subprocess.run(
            [
                sys.executable,
                str(KIT / "checks" / "run.py"),
                "--mode",
                "guard",
                "--target",
                str(repo),
            ],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=30,
        )
        assert r_runner_fail.returncode == 1, (
            r_runner_fail.stdout + r_runner_fail.stderr
        )

        # 修复代码并取消暂存 .env（工作区仍保留本地 .env），复跑应通过
        _git(repo, "rm", "--cached", ".env")
        bad_ts.write_text(
            "const re = /https?:\\/\\//;\n"
            "const k = process.env.API_KEY;\n"
            "const tpl = `${String(x)}`;\n",
            encoding="utf-8",
        )
        r_pass = subprocess.run(
            [sys.executable, "-B", "-m", "tools.eng_checks", "--ts-guard"],
            cwd=str(repo),
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=30,
        )
        assert r_pass.returncode == 0, r_pass.stdout + r_pass.stderr
