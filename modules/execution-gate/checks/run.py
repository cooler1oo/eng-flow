#!/usr/bin/env python3
"""全局检查入口：给任意项目装规则、查规则、跑规则。

  --target DIR  目标项目（默认当前目录）
  --mode         arch | all       跑检查
  --status                        查规则装没装（缺一项就退出码非 0）
  --install                       把规则装进目标项目（模板 + 三个 git 钩子）

为什么要有 --status：装了没装靠人记，跟没装一样。查得出来才算数。
"""

from __future__ import annotations

import argparse
import os
import shutil
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
TEMPLATE = HERE / "template"
TOOLS_ROOT = HERE.parents[2] / "tools"
SKIP_DIRS = {".git", "node_modules", ".venv", "venv", "__pycache__"}
PROFILE_SKIP_DIRS = SKIP_DIRS | {"dist", "build", "tools"}
WORKSPACE_CONTAINERS = ("apps", "packages", "services", "libs")
PYTHON_MARKERS = (
    "pyproject.toml",
    "requirements.txt",
    "setup.py",
    "setup.cfg",
    "Pipfile",
)
TS_JS_MARKERS = (
    "package.json",
    "tsconfig.json",
    "jsconfig.json",
    "vite.config.ts",
    "vite.config.js",
    "next.config.ts",
    "next.config.js",
    "next.config.mjs",
)
TS_JS_EXTS = {".ts", ".tsx", ".js", ".jsx", ".mjs", ".cjs", ".mts", ".cts"}
ESLINT_CONFIG_FILES = (
    "eslint.config.js",
    "eslint.config.mjs",
    "eslint.config.cjs",
    "eslint.config.ts",
    ".eslintrc",
    ".eslintrc.js",
    ".eslintrc.cjs",
    ".eslintrc.json",
    ".eslintrc.yml",
    ".eslintrc.yaml",
)
BIOME_CONFIG_FILES = ("biome.json", "biome.jsonc")
PLACEHOLDERS = ("<!-- PART", "TODO(生成)", "待补")
HOOKS = ("pre-commit", "commit-msg", "pre-push")
SIGNED_FILE = HERE.parent / "adopted.json"
FILES = (
    ".pre-commit-config.yaml",
    "layer_rules.toml",
    "tools/eng_checks",
    "tools/doc_checks",
)


def markdown_problems(target: Path) -> list[str]:
    out: list[str] = []
    for path in sorted(target.rglob("*.md")):
        if any(part in SKIP_DIRS for part in path.parts):
            continue
        try:
            text = path.read_text(encoding="utf-8", errors="replace")
        except OSError:
            continue
        rel = path.relative_to(target).as_posix()
        if text.count("```") % 2:
            out.append(f"{rel}: 代码块未闭合")
        for i, line in enumerate(text.splitlines(), 1):
            s = line.strip()
            if s.startswith("|") and not s.endswith("|"):
                out.append(f"{rel}:{i}: 表格行未以 | 结尾")
        for token in PLACEHOLDERS:
            if token in text:
                out.append(f"{rel}: 残留占位符 {token}")
    return out


def run_project_tool(target: Path, mode: str) -> int | None:
    if not (target / "tools" / "eng_checks" / "__init__.py").is_file():
        return None
    flag_map = {"arch": "--arch", "guard": "--ts-guard", "all": "--all"}
    flag = flag_map.get(mode, "--all")
    print(f"[checks] 用项目自带工具：{flag}")
    return subprocess.run(
        [sys.executable, "-B", "-m", "tools.eng_checks", flag], cwd=target
    ).returncode


def _signed_file() -> Path:
    override = os.environ.get("GATE_ADOPTED_FILE", "").strip()
    return Path(override) if override else SIGNED_FILE


def find_git_root(start: Path) -> Path | None:
    """从活动目录向上查找 .git 根目录（兼容普通仓库目录与 worktree .git 文件）。"""
    cur = start.resolve()
    if cur.is_file():
        cur = cur.parent
    for candidate in (cur, *cur.parents):
        if (candidate / ".git").exists():
            return candidate
    return None


def _hooks_dir(repo_root: Path) -> Path:
    dot_git = repo_root / ".git"
    if dot_git.is_dir():
        return dot_git / "hooks"
    if dot_git.is_file():
        try:
            r = subprocess.run(
                ["git", "rev-parse", "--git-path", "hooks"],
                cwd=repo_root,
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=10,
            )
            if r.returncode == 0 and r.stdout.strip():
                p = Path(r.stdout.strip())
                return p if p.is_absolute() else (repo_root / p).resolve()
        except OSError:
            pass
    return dot_git / "hooks"


def _dir_languages(directory: Path) -> tuple[bool, bool]:
    """检测单个目录是否包含 Python 或 TS/JS 项目特征。"""
    has_py = any((directory / m).is_file() for m in PYTHON_MARKERS)
    has_ts = any((directory / m).is_file() for m in TS_JS_MARKERS)
    if has_py and has_ts:
        return True, True
    try:
        for entry in directory.iterdir():
            if not entry.is_file():
                continue
            suffix = entry.suffix.lower()
            if suffix == ".py":
                has_py = True
            elif suffix in TS_JS_EXTS:
                has_ts = True
            if has_py and has_ts:
                break
    except OSError:
        pass
    return has_py, has_ts


def detect_language_profile(root: Path) -> dict[str, object]:
    """扫描仓库根目录、一级子目录及 apps/*/packages/* 生成 Language Profile。"""
    candidates: list[tuple[str, Path]] = [(".", root)]
    try:
        first_level = sorted(
            (
                p
                for p in root.iterdir()
                if p.is_dir()
                and not p.name.startswith(".")
                and p.name not in PROFILE_SKIP_DIRS
            ),
            key=lambda p: p.name,
        )
    except OSError:
        first_level = []

    for child in first_level:
        candidates.append((child.name, child))
        if child.name in WORKSPACE_CONTAINERS:
            try:
                second_level = sorted(
                    (
                        sub
                        for sub in child.iterdir()
                        if sub.is_dir()
                        and not sub.name.startswith(".")
                        and sub.name not in PROFILE_SKIP_DIRS
                    ),
                    key=lambda p: p.name,
                )
            except OSError:
                second_level = []
            for sub in second_level:
                candidates.append((f"{child.name}/{sub.name}", sub))

    py_dirs: list[str] = []
    ts_dirs: list[str] = []
    for rel, path in candidates:
        has_py, has_ts = _dir_languages(path)
        if has_py:
            py_dirs.append(rel)
        if has_ts:
            ts_dirs.append(rel)

    if py_dirs and ts_dirs:
        kind = "fullstack"
    elif py_dirs:
        kind = "python"
    elif ts_dirs:
        kind = "ts/js"
    else:
        kind = "generic"
    return {"kind": kind, "python": py_dirs, "ts_js": ts_dirs}


def format_language_profile(profile: dict[str, object]) -> str:
    kind = str(profile.get("kind", "generic"))
    py_dirs = profile.get("python", [])
    ts_dirs = profile.get("ts_js", [])
    py_text = ", ".join(str(p) for p in py_dirs) if isinstance(py_dirs, list) else ""
    ts_text = ", ".join(str(p) for p in ts_dirs) if isinstance(ts_dirs, list) else ""
    if kind == "fullstack":
        return f"fullstack (python: {py_text}; ts/js: {ts_text})"
    if kind == "python":
        return f"python ({py_text})"
    if kind == "ts/js":
        return f"ts/js ({ts_text})"
    return "generic"


def _find_local_or_path_bin(
    tool_name: str, proj_dir: Path, repo_root: Path
) -> str | None:
    """按 项目本地 node_modules/.bin -> 仓库根 node_modules/.bin -> PATH 顺序查找工具。"""
    suffixes = (".cmd", ".exe", ".bat", "") if os.name == "nt" else ("",)
    search_roots = [proj_dir]
    if repo_root != proj_dir:
        search_roots.append(repo_root)
    for base in search_roots:
        bin_dir = base / "node_modules" / ".bin"
        if not bin_dir.is_dir():
            continue
        for ext in suffixes:
            candidate = bin_dir / f"{tool_name}{ext}"
            if candidate.is_file():
                return str(candidate)
    return shutil.which(tool_name)


def _has_eslint_config(proj_dir: Path) -> bool:
    if any((proj_dir / name).is_file() for name in ESLINT_CONFIG_FILES):
        return True
    pkg = proj_dir / "package.json"
    if pkg.is_file():
        import json

        try:
            data = json.loads(pkg.read_text(encoding="utf-8", errors="replace"))
            if isinstance(data, dict) and "eslintConfig" in data:
                return True
        except (OSError, ValueError):
            pass
    return False


def _has_biome_config(proj_dir: Path) -> bool:
    return any((proj_dir / name).is_file() for name in BIOME_CONFIG_FILES)


def run_adaptive_local_tools(
    repo_root: Path, profile: dict[str, object] | None = None
) -> int:
    """根据 Language Profile 自适应调用本地 tsc / Biome / ESLint；缺失 tsc 时显式告警。"""
    active_profile = profile or detect_language_profile(repo_root)
    ts_dirs = active_profile.get("ts_js", [])
    if not isinstance(ts_dirs, list) or not ts_dirs:
        return 0

    failed = False
    for raw_rel in ts_dirs:
        rel = str(raw_rel)
        proj_dir = repo_root if rel == "." else repo_root / rel
        if not proj_dir.is_dir():
            continue

        # 1. TypeScript: 检测到 tsconfig.json 时优先本地 tsc --noEmit，缺失则显式告警
        if (proj_dir / "tsconfig.json").is_file():
            tsc_bin = _find_local_or_path_bin("tsc", proj_dir, repo_root)
            if tsc_bin:
                print(f"[checks] 运行 tsc --noEmit ({rel})")
                rc = subprocess.run([tsc_bin, "--noEmit"], cwd=proj_dir).returncode
                if rc != 0:
                    failed = True
            else:
                tsconfig_rel = "tsconfig.json" if rel == "." else f"{rel}/tsconfig.json"
                print(
                    f"[checks] WARNING: 检测到 {tsconfig_rel}，但未找到本地或全局 tsc，"
                    "已跳过 TypeScript 类型检查（请运行 npm install 或安装 typescript）"
                )

        # 2. Biome: 检测到 biome.json(c) 且本地/PATH 存在 biome 时执行
        if _has_biome_config(proj_dir):
            biome_bin = _find_local_or_path_bin("biome", proj_dir, repo_root)
            if biome_bin:
                print(f"[checks] 运行 biome check ({rel})")
                rc = subprocess.run([biome_bin, "check", "."], cwd=proj_dir).returncode
                if rc != 0:
                    failed = True

        # 3. ESLint: 检测到 ESLint 配置且本地/PATH 存在 eslint 时执行
        if _has_eslint_config(proj_dir):
            eslint_bin = _find_local_or_path_bin("eslint", proj_dir, repo_root)
            if eslint_bin:
                print(f"[checks] 运行 eslint ({rel})")
                rc = subprocess.run([eslint_bin, "."], cwd=proj_dir).returncode
                if rc != 0:
                    failed = True

    return 1 if failed else 0


def status(target: Path) -> int:
    repo_root = find_git_root(target) or target
    profile = detect_language_profile(repo_root)
    print(f"[checks] Language Profile: {format_language_profile(profile)}")
    missing: list[str] = []
    hooks = _hooks_dir(repo_root)
    for name in HOOKS:
        mark = "✓" if (hooks / name).is_file() else "✗"
        print(f"  钩子 {name:<12} {mark}")
        if mark == "✗":
            missing.append(f"钩子 {name}")
    for rel in FILES:
        mark = "✓" if (repo_root / rel).exists() else "✗"
        print(f"  文件 {rel:<24} {mark}")
        if mark == "✗":
            missing.append(f"文件 {rel}")
    pyproject = repo_root / "pyproject.toml"
    if pyproject.is_file():
        has_mypy = "[tool.mypy]" in pyproject.read_text(
            encoding="utf-8", errors="replace"
        )
        print(f"  配置 [tool.mypy]            {'✓' if has_mypy else '✗'}")
        if not has_mypy:
            missing.append("配置 [tool.mypy]")
    if missing:
        print(f"[checks] 缺 {len(missing)} 项，请跑 --install")
        return 1
    print("[checks] 规则已就位")
    return 0


def resolve_tools_source(pkg: str) -> Path:
    """定位唯一的检查工具源码目录（优先仓库/插件根 tools/<pkg>，兼容回退 template/<pkg>）。"""
    for candidate in (TOOLS_ROOT / pkg, TEMPLATE / pkg):
        if candidate.is_dir():
            return candidate
    raise FileNotFoundError(
        f"未找到检查工具源码目录：{pkg}（已查找 {TOOLS_ROOT} 与 {TEMPLATE}）"
    )


def install(target: Path, force: bool = False) -> int:
    repo_root = find_git_root(target)
    if repo_root is None:
        print("[checks] 目标还不是 git 仓库，先 git init")
        return 2
    target = repo_root
    profile = detect_language_profile(target)
    print(f"[checks] Language Profile: {format_language_profile(profile)}")
    for name in (".pre-commit-config.yaml", "layer_rules.toml"):
        dest_cfg = target / name
        if dest_cfg.exists() and not force:
            print(f"  跳过 {name}（已存在，如需覆写请传 --force）")
            continue
        shutil.copy2(TEMPLATE / name, dest_cfg)
        print(f"  写入 {name}")
    for pkg in ("eng_checks", "doc_checks"):
        src = resolve_tools_source(pkg)
        dest = target / "tools" / pkg
        if dest.exists() and src.resolve() == dest.resolve():
            print(f"  跳过 tools/{pkg}/（源目录与目标目录相同）")
            continue
        dest.parent.mkdir(parents=True, exist_ok=True)
        if dest.exists():
            shutil.rmtree(dest)
        shutil.copytree(src, dest, ignore=shutil.ignore_patterns("__pycache__"))
        print(f"  写入 tools/{pkg}/")
    cmd = [sys.executable, "-m", "pre_commit", "install"]
    for hook in HOOKS:
        cmd += ["--hook-type", hook]
    # Antigravity/WS may not expose git on PATH even though the repo exists.
    # pre-commit shells out to `git`; prepend common Windows install dirs.
    env = os.environ.copy()
    if not shutil.which("git"):
        for git_dir in (
            r"C:\Program Files\Git\cmd",
            r"C:\Program Files\Git\bin",
            os.path.expanduser(r"~\AppData\Local\Programs\Git\cmd"),
        ):
            if os.path.isfile(os.path.join(git_dir, "git.exe")):
                env["PATH"] = git_dir + os.pathsep + env.get("PATH", "")
                break
    code = subprocess.run(cmd, cwd=target, env=env).returncode
    print(f"[checks] 钩子安装退出码={code}")
    if code != 0:
        print("[checks] 钩子安装未成功，不写入已签字记录（请先安装 pre-commit 后重试）")
        return code
    _sign(str(target))

    # 仅在已有 pyproject.toml（Python 项目）且缺少 [tool.mypy] 时补最小配置，
    # 绝不覆盖项目已有设置，也不强行给非 Python 项目创建 pyproject.toml。
    pyproject = target / "pyproject.toml"
    if pyproject.is_file():
        text = pyproject.read_text(encoding="utf-8")
        if "[tool.mypy]" not in text:
            block = (
                "\n[tool.mypy]\n"
                'python_version = "3.10"\n'
                "ignore_missing_imports = true\n"
                "disallow_untyped_defs = true\n"
                "disallow_incomplete_defs = true\n"
                "warn_return_any = true\n"
                "check_untyped_defs = true\n"
            )
            pyproject.write_text(text + block, encoding="utf-8")
            print("  补写 [tool.mypy]")
    return code


def _sign(path: str) -> None:
    """在仓库外记一笔「该项目已声明接入」。没这笔记录就只能提示、不能拦。"""
    import json

    signed_file = _signed_file()
    data: dict[str, object] = {}
    try:
        with signed_file.open(encoding="utf-8") as fh:
            loaded = json.load(fh)
        if isinstance(loaded, dict):
            data = loaded
    except (OSError, ValueError):
        pass
    data[os.path.normcase(path)] = True
    signed_file.parent.mkdir(parents=True, exist_ok=True)
    signed_file.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")


def _configure_stdio() -> None:
    """在 Windows GBK 等窄编码终端下避免输出 ✓/✗ 触发 UnicodeEncodeError。"""
    for stream in (sys.stdout, sys.stderr):
        reconfigure = getattr(stream, "reconfigure", None)
        if callable(reconfigure):
            try:
                reconfigure(encoding="utf-8", errors="replace")
            except (OSError, ValueError):
                pass


def main() -> int:
    _configure_stdio()
    ap = argparse.ArgumentParser()
    ap.add_argument("--target", default=".")
    ap.add_argument("--mode", choices=["arch", "guard", "all"], default="arch")
    ap.add_argument("--status", action="store_true")
    ap.add_argument("--install", action="store_true")
    ap.add_argument(
        "--force",
        action="store_true",
        help="配合 --install 使用：强制覆写目标项目已有的 .pre-commit-config.yaml 与 layer_rules.toml",
    )
    args = ap.parse_args()
    target = Path(args.target).resolve()
    if not target.is_dir():
        print(f"[checks] 目标不是目录：{target}")
        return 2
    if args.install:
        return install(target, force=args.force)
    if args.status:
        return status(target)

    repo_root = find_git_root(target) or target
    code = run_project_tool(repo_root, args.mode)
    if code is not None:
        if args.mode == "all":
            local_code = run_adaptive_local_tools(repo_root)
            return code if code != 0 else local_code
        return code

    base_code = 0
    # 项目自带文档检查时直接调用，避免重复实现。
    if (repo_root / "tools" / "doc_checks" / "__init__.py").is_file():
        print("[checks] 用项目自带文档检查")
        base_code = subprocess.run(
            [sys.executable, "-B", "-m", "tools.doc_checks", "--all"], cwd=repo_root
        ).returncode
    else:
        problems = markdown_problems(repo_root)
        if not problems:
            print(f"[checks] 通用检查通过：{repo_root}")
        else:
            for item in problems:
                print(item)
            print(f"[checks] {len(problems)} 处不合规")
            base_code = 1

    if args.mode == "all":
        local_code = run_adaptive_local_tools(repo_root)
        return base_code if base_code != 0 else local_code
    return base_code


if __name__ == "__main__":
    try:
        sys.exit(main())
    except SystemExit:
        raise
    except Exception as exc:  # noqa: BLE001  # 内部错误与「缺项」分开：退出码 3
        sys.stderr.write("checks internal error: %s\n" % type(exc).__name__)
        sys.exit(3)
