#!/usr/bin/env python3
"""Zero-drift plugin synchronizer and SHA-256 verifier for eng-flow.

Syncs plugin runtime assets (`plugin.json`, `hooks.json`, `contracts/`,
`modules/`, `rules/`, `tools/`, `workflows/`) from this repository into the target Antigravity
plugin directory and verifies byte-for-byte SHA-256 parity.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import shutil
import sys
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parent.parent
ASSET_FILES: tuple[str, ...] = ("plugin.json", "hooks.json")
ASSET_DIRS: tuple[str, ...] = ("contracts", "modules", "rules", "tools", "workflows")
SKIP_DIR_NAMES: frozenset[str] = frozenset(
    {"__pycache__", ".git", ".pytest_cache", ".mypy_cache", ".ruff_cache"}
)
SKIP_FILE_SUFFIXES: frozenset[str] = frozenset({".pyc", ".pyo"})
SKIP_FILE_NAMES: frozenset[str] = frozenset({".DS_Store"})
SKIP_REL_PREFIXES: tuple[str, ...] = (
    "modules/execution-gate/data",
    "modules/execution-gate/adopted.json",
)
# 源仓库内不打包为插件运行资产的路径；若目标目录历史遗留则由 --install 自动清理
SOURCE_EXCLUDE_PREFIXES: tuple[str, ...] = (
    "modules/execution-gate/hooks.json",
    "modules/execution-gate/plugin.json",
    "modules/execution-gate/tests",
)


def _configure_stdio() -> None:
    for stream in (sys.stdout, sys.stderr):
        reconfigure = getattr(stream, "reconfigure", None)
        if callable(reconfigure):
            reconfigure(encoding="utf-8", errors="replace")


def default_target_dir() -> Path:
    """Return the default Antigravity plugin directory under the current user's home."""
    return Path.home() / ".gemini" / "config" / "plugins" / "eng-flow"


def _sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(65536), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _is_skipped(rel_posix: str) -> bool:
    parts = Path(rel_posix).parts
    if any(part in SKIP_DIR_NAMES for part in parts):
        return True
    name = parts[-1] if parts else ""
    if name in SKIP_FILE_NAMES or Path(name).suffix.lower() in SKIP_FILE_SUFFIXES:
        return True
    for prefix in SKIP_REL_PREFIXES:
        if rel_posix == prefix or rel_posix.startswith(prefix + "/"):
            return True
    return False


def _is_source_excluded(rel_posix: str) -> bool:
    for prefix in SOURCE_EXCLUDE_PREFIXES:
        if rel_posix == prefix or rel_posix.startswith(prefix + "/"):
            return True
    return False


def collect_source_assets(source_root: Path) -> dict[str, Path]:
    """Collect all managed plugin asset files relative to source_root (POSIX keys)."""
    root = source_root.resolve()
    assets: dict[str, Path] = {}

    for fname in ASSET_FILES:
        fp = root / fname
        if not fp.is_file():
            raise FileNotFoundError(f"Required plugin asset missing: {fname}")
        assets[fname] = fp

    for dname in ASSET_DIRS:
        dp = root / dname
        if not dp.is_dir():
            raise FileNotFoundError(f"Required plugin directory missing: {dname}")
        for path in sorted(dp.rglob("*")):
            if not path.is_file():
                continue
            rel = path.relative_to(root).as_posix()
            if _is_skipped(rel) or _is_source_excluded(rel):
                continue
            assets[rel] = path

    return assets


def collect_target_files(target_root: Path) -> dict[str, Path]:
    """Collect all non-skipped files currently present in target_root."""
    if not target_root.is_dir():
        return {}
    root = target_root.resolve()
    found: dict[str, Path] = {}
    for path in sorted(root.rglob("*")):
        if not path.is_file():
            continue
        rel = path.relative_to(root).as_posix()
        if _is_skipped(rel):
            continue
        found[rel] = path
    return found


def install_plugin(source_root: Path, target_root: Path) -> dict[str, Any]:
    """Synchronize managed plugin assets into target_root with zero drift."""
    assets = collect_source_assets(source_root)
    target_root.mkdir(parents=True, exist_ok=True)

    copied = 0
    unchanged = 0
    for rel, src_path in assets.items():
        dst_path = target_root / rel
        dst_path.parent.mkdir(parents=True, exist_ok=True)
        if dst_path.is_file() and _sha256_file(dst_path) == _sha256_file(src_path):
            unchanged += 1
            continue
        shutil.copy2(src_path, dst_path)
        copied += 1

    existing = collect_target_files(target_root)
    removed: list[str] = []
    for rel, dst_path in sorted(existing.items()):
        if rel not in assets:
            dst_path.unlink()
            removed.append(rel)

    # Prune empty directories left behind by removed files (never touching skipped dirs).
    for dir_path in sorted(
        (p for p in target_root.rglob("*") if p.is_dir()),
        key=lambda p: len(p.parts),
        reverse=True,
    ):
        rel = dir_path.relative_to(target_root).as_posix()
        if _is_skipped(rel):
            continue
        try:
            dir_path.rmdir()
        except OSError:
            pass

    return {
        "action": "install",
        "source": str(source_root.resolve()),
        "target": str(target_root.resolve()),
        "total_assets": len(assets),
        "copied": copied,
        "unchanged": unchanged,
        "removed": removed,
    }


def verify_plugin(source_root: Path, target_root: Path) -> dict[str, Any]:
    """Verify byte-for-byte SHA-256 parity between source assets and target_root."""
    assets = collect_source_assets(source_root)
    target_files = collect_target_files(target_root)

    missing: list[str] = []
    extra: list[str] = []
    mismatched: list[dict[str, str]] = []

    for rel, src_path in sorted(assets.items()):
        dst_path = target_files.get(rel)
        if dst_path is None:
            missing.append(rel)
            continue
        src_hash = _sha256_file(src_path)
        dst_hash = _sha256_file(dst_path)
        if src_hash != dst_hash:
            mismatched.append(
                {
                    "path": rel,
                    "expected_sha256": src_hash,
                    "actual_sha256": dst_hash,
                }
            )

    for rel in sorted(target_files):
        if rel not in assets:
            extra.append(rel)

    ok = not missing and not extra and not mismatched
    return {
        "action": "verify",
        "status": "OK" if ok else "DRIFT_DETECTED",
        "source": str(source_root.resolve()),
        "target": str(target_root.resolve()),
        "checked_files": len(assets),
        "missing": missing,
        "extra": extra,
        "mismatched": mismatched,
    }


def main(argv: list[str] | None = None) -> int:
    _configure_stdio()
    parser = argparse.ArgumentParser(
        description="Sync eng-flow plugin assets and verify SHA-256 zero drift.",
        allow_abbrev=False,
    )
    parser.add_argument(
        "--install",
        action="store_true",
        help="Sync managed plugin assets to the target directory.",
    )
    parser.add_argument(
        "--verify",
        action="store_true",
        help="Verify SHA-256 parity between repository assets and target directory.",
    )
    parser.add_argument(
        "--source",
        type=Path,
        default=REPO_ROOT,
        help="Repository root containing plugin.json and asset directories.",
    )
    parser.add_argument(
        "--target",
        type=Path,
        default=None,
        help="Target plugin directory (defaults to ~/.gemini/config/plugins/eng-flow).",
    )
    parser.add_argument(
        "--json",
        action="store_true",
        help="Emit machine-readable JSON output.",
    )
    args = parser.parse_args(argv)

    if not args.install and not args.verify:
        parser.error("Specify at least one of --install or --verify.")

    target = args.target if args.target is not None else default_target_dir()
    results: dict[str, Any] = {}
    exit_code = 0

    try:
        if args.install:
            results["install"] = install_plugin(args.source, target)
        if args.verify:
            verify_res = verify_plugin(args.source, target)
            results["verify"] = verify_res
            if verify_res["status"] != "OK":
                exit_code = 1
    except (FileNotFoundError, OSError) as exc:
        if args.json:
            print(json.dumps({"status": "ERROR", "error": str(exc)}, indent=2))
        else:
            print(f"[ERROR] {exc}", file=sys.stderr)
        return 1

    if args.json:
        print(json.dumps(results, indent=2, ensure_ascii=False))
    else:
        if "install" in results:
            inst = results["install"]
            print(
                f"[INSTALL] synced {inst['total_assets']} files "
                f"(copied={inst['copied']}, unchanged={inst['unchanged']}, "
                f"removed={len(inst['removed'])}) -> {inst['target']}"
            )
        if "verify" in results:
            ver = results["verify"]
            if ver["status"] == "OK":
                print(
                    f"[VERIFY OK] {ver['checked_files']} files match SHA-256 exactly."
                )
            else:
                print(f"[VERIFY FAILED] Drift detected in {ver['target']}:")
                for p in ver["missing"]:
                    print(f"  MISSING: {p}")
                for p in ver["extra"]:
                    print(f"  EXTRA:   {p}")
                for m in ver["mismatched"]:
                    print(
                        f"  HASH MISMATCH: {m['path']} "
                        f"(expected={m['expected_sha256'][:12]}..., "
                        f"actual={m['actual_sha256'][:12]}...)"
                    )

    return exit_code


if __name__ == "__main__":
    raise SystemExit(main())
