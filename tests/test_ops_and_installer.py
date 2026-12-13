#!/usr/bin/env python3
"""Tests for layer_rules.toml boundaries, install_plugin.py, and check_upstream.py."""

from __future__ import annotations

import importlib
import json
import subprocess
import sys
from pathlib import Path
from typing import Any

import pytest

REPO_ROOT = Path(__file__).resolve().parent.parent
arch: Any = importlib.import_module("tools.eng_checks.arch")
check_upstream: Any = importlib.import_module("scripts.check_upstream")
install_plugin: Any = importlib.import_module("scripts.install_plugin")


# =====================================================================
# 1. Layer Rules Boundary Tests
# =====================================================================


def test_layer_rules_enforce_unidirectional_boundaries_and_repo_passes() -> None:
    rules = arch.load_rules(REPO_ROOT / "layer_rules.toml")

    # contracts/ must not import modules, workflows, or scripts
    assert arch.check_file("contracts/helper.py", "import modules.foo\n", rules)
    assert arch.check_file(
        "contracts/helper.py", "from workflows import code_review_workflow\n", rules
    )
    assert arch.check_file(
        "contracts/helper.py", "import scripts.install_plugin\n", rules
    )

    # tools/ must not import modules, workflows, or scripts
    assert arch.check_file("tools/demo.py", "import modules.foo\n", rules)
    assert arch.check_file(
        "tools/demo.py", "from workflows import code_review_workflow\n", rules
    )
    assert arch.check_file("tools/demo.py", "import scripts.install_plugin\n", rules)

    # modules/ must not import workflows or scripts
    assert arch.check_file(
        "modules/demo/x.py", "import workflows.skill_eval_workflow\n", rules
    )
    assert arch.check_file(
        "modules/demo/x.py", "from scripts import check_upstream\n", rules
    )

    # workflows/ must not import modules or scripts
    assert arch.check_file(
        "workflows/demo.py", "import modules.execution_gate\n", rules
    )
    assert arch.check_file(
        "workflows/demo.py", "from scripts import install_plugin\n", rules
    )

    # Current repository must pass full scan with zero violations
    assert arch.scan(REPO_ROOT) == []


# =====================================================================
# 2. Zero-Drift Plugin Installer & SHA-256 Verifier Tests
# =====================================================================


def test_install_plugin_sync_verify_and_drift_detection(tmp_path: Path) -> None:
    target = tmp_path / "eng-flow-plugin"

    # Run --install via CLI
    proc_install = subprocess.run(
        [
            sys.executable,
            str(REPO_ROOT / "scripts/install_plugin.py"),
            "--install",
            "--verify",
            "--target",
            str(target),
            "--json",
        ],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        check=False,
    )
    assert proc_install.returncode == 0, proc_install.stderr
    payload = json.loads(proc_install.stdout)
    assert payload["install"]["total_assets"] > 50
    assert payload["verify"]["status"] == "OK"
    assert (target / "plugin.json").is_file()
    assert (target / "hooks.json").is_file()
    assert (target / "rules/AGENTS.md").is_file()
    assert (target / "tools/eng_checks/__init__.py").is_file()
    assert (target / "tools/doc_checks/__init__.py").is_file()
    assert (target / "contracts/schemas/benchmark.schema.json").is_file()
    assert (target / "workflows/code_review_workflow.py").is_file()
    # Nested legacy manifests, duplicated template code, and execution-gate tests must NOT pollute installed plugin root
    assert not (target / "modules/execution-gate/hooks.json").exists()
    assert not (target / "modules/execution-gate/plugin.json").exists()
    assert not (target / "modules/execution-gate/tests").exists()
    assert not (target / "modules/execution-gate/checks/template/eng_checks").exists()
    assert not (target / "modules/execution-gate/checks/template/doc_checks").exists()

    # Runtime junk directories must NOT be synced or flagged by verify
    runtime_data = target / "modules/execution-gate/data/session-state.json"
    runtime_data.parent.mkdir(parents=True, exist_ok=True)
    runtime_data.write_text('{"ok": true}\n', encoding="utf-8")
    pycache_file = target / "workflows/__pycache__/fake.cpython-311.pyc"
    pycache_file.parent.mkdir(parents=True, exist_ok=True)
    pycache_file.write_bytes(b"\x00\x01")
    assert install_plugin.verify_plugin(REPO_ROOT, target)["status"] == "OK"

    # 1. Tamper detection: modify a synced file -> --verify must fail non-zero
    tampered = target / "plugin.json"
    tampered.write_text(tampered.read_text(encoding="utf-8") + "\n", encoding="utf-8")
    proc_tamper = subprocess.run(
        [
            sys.executable,
            str(REPO_ROOT / "scripts/install_plugin.py"),
            "--verify",
            "--target",
            str(target),
            "--json",
        ],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        check=False,
    )
    assert proc_tamper.returncode != 0
    tamper_res = json.loads(proc_tamper.stdout)["verify"]
    assert tamper_res["status"] == "DRIFT_DETECTED"
    assert any(m["path"] == "plugin.json" for m in tamper_res["mismatched"])

    # 2. Missing file detection -> --verify fails
    (target / "hooks.json").unlink()
    missing_res = install_plugin.verify_plugin(REPO_ROOT, target)
    assert missing_res["status"] == "DRIFT_DETECTED"
    assert "hooks.json" in missing_res["missing"]

    # 3. Extra unexpected file detection -> --verify fails
    stray = target / "modules/stray-unmanaged.txt"
    stray.write_text("stray", encoding="utf-8")
    extra_res = install_plugin.verify_plugin(REPO_ROOT, target)
    assert extra_res["status"] == "DRIFT_DETECTED"
    assert "modules/stray-unmanaged.txt" in extra_res["extra"]

    # 4. Re-running --install repairs drift, removes stray file, and preserves runtime data
    re_install = install_plugin.install_plugin(REPO_ROOT, target)
    assert "modules/stray-unmanaged.txt" in re_install["removed"]
    assert not stray.exists()
    assert runtime_data.is_file()
    assert install_plugin.verify_plugin(REPO_ROOT, target)["status"] == "OK"


def test_install_plugin_default_target_is_under_user_home() -> None:
    expected = Path.home() / ".gemini" / "config" / "plugins" / "eng-flow"
    assert install_plugin.default_target_dir() == expected


# =====================================================================
# 3. Upstream Manifest & Read-Only Inspector Tests
# =====================================================================


def test_check_upstream_offline_validates_repo_manifest() -> None:
    proc = subprocess.run(
        [
            sys.executable,
            str(REPO_ROOT / "scripts/check_upstream.py"),
            "--offline",
            "--json",
        ],
        capture_output=True,
        text=True,
        check=False,
    )
    assert proc.returncode == 0, proc.stderr
    report = json.loads(proc.stdout)
    assert report["status"] == "OK"
    assert report["mode"] == "offline"
    ids = {item["id"] for item in report["upstreams"]}
    assert {"mattpocock-skills", "ponytail"}.issubset(ids)
    assert all(item["status"] == "VALID_OFFLINE" for item in report["upstreams"])


def test_check_upstream_rejects_absolute_paths_and_missing_mappings(
    tmp_path: Path,
) -> None:
    bad_manifest = tmp_path / "bad-upstream.json"
    bad_manifest.write_text(
        json.dumps(
            {
                "schema_version": "1.0.0",
                "upstreams": [
                    {
                        "id": "bad-entry",
                        "repo_url": "file:///local/repo",
                        "default_branch": "main",
                        "synced_commit": "not-a-sha",
                        "sync_note": "Copied from C:\\Users\\someone\\repo",
                        "local_mappings": ["/abs/path", "nonexistent/dir"],
                    }
                ],
            }
        ),
        encoding="utf-8",
    )
    report = check_upstream.check_upstreams(
        bad_manifest, offline=True, repo_root=REPO_ROOT
    )
    assert report["status"] == "INVALID"
    assert len(report["errors"]) >= 4


def test_check_upstream_online_mode_is_read_only_and_classifies_statuses(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    local_dir = tmp_path / "modules/demo"
    local_dir.mkdir(parents=True)
    sentinel = local_dir / "keep.txt"
    sentinel.write_text("unchanged", encoding="utf-8")

    manifest = tmp_path / "upstream-manifest.json"
    manifest.write_text(
        json.dumps(
            {
                "schema_version": "1.0.0",
                "upstreams": [
                    {
                        "id": "synced-repo",
                        "repo_url": "https://github.com/example/a.git",
                        "default_branch": "main",
                        "synced_commit": "abcdef1",
                        "sync_note": "Pinned commit.",
                        "local_mappings": ["modules/demo"],
                    },
                    {
                        "id": "stale-repo",
                        "repo_url": "https://github.com/example/b.git",
                        "default_branch": "main",
                        "synced_commit": "1111111",
                        "sync_note": "Older commit.",
                        "local_mappings": ["modules/demo"],
                    },
                    {
                        "id": "unpinned-repo",
                        "repo_url": "https://github.com/example/c.git",
                        "default_branch": "main",
                        "synced_commit": None,
                        "sync_note": "Unpinned baseline.",
                        "local_mappings": ["modules/demo"],
                    },
                ],
            }
        ),
        encoding="utf-8",
    )

    fake_heads: dict[str, tuple[str | None, str | None]] = {
        "https://github.com/example/a.git": ("abcdef1234567890", None),
        "https://github.com/example/b.git": ("2222222333333333", None),
        "https://github.com/example/c.git": ("3333333444444444", None),
    }

    def fake_query(
        repo_url: str, branch: str, timeout_sec: int = 15
    ) -> tuple[str | None, str | None]:
        _ = (branch, timeout_sec)
        return fake_heads[repo_url]

    monkeypatch.setattr(check_upstream, "query_remote_head", fake_query)
    report: dict[str, Any] = check_upstream.check_upstreams(
        manifest, offline=False, repo_root=tmp_path
    )
    assert report["status"] == "OK"
    by_id = {item["id"]: item["status"] for item in report["upstreams"]}
    assert by_id == {
        "synced-repo": "UP_TO_DATE",
        "stale-repo": "UPDATE_AVAILABLE",
        "unpinned-repo": "UNPINNED",
    }
    assert sentinel.read_text(encoding="utf-8") == "unchanged"
