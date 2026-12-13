#!/usr/bin/env python3
"""Unit tests for scripts/related_tests.py Monorepo selection and Windows POSIX normalization."""

from __future__ import annotations

import importlib
from pathlib import Path
from typing import Any

import pytest

related_tests: Any = importlib.import_module("scripts.related_tests")


@pytest.mark.parametrize(
    ("changed_path", "expected_test"),
    [
        ("scripts/install_plugin.py", "tests/test_ops_and_installer.py"),
        ("scripts/docs_governance.py", "tests/test_docs_governance.py"),
        ("tools/eng_checks/arch.py", "tests/test_ops_and_installer.py"),
        ("tools/eng_checks/arch.py", "modules/execution-gate/tests/test_checks.py"),
        ("tools/doc_checks/reuse.py", "modules/execution-gate/tests/test_checks.py"),
        (
            "modules/skill-engineering/scripts/validate_skill.py",
            "tests/test_eng_flow_contracts.py",
        ),
        (
            "modules/skill-engineering/scripts/validate_skill.py",
            "tests/test_workflows.py",
        ),
        ("contracts/external-dependencies.json", "tests/test_eng_flow_contracts.py"),
        ("layer_rules.toml", "tests/test_ops_and_installer.py"),
        ("workflows/code_review_workflow.py", "tests/test_workflows.py"),
        (
            "modules/ponytail/scripts/antigravity-hook.js",
            "tests/test_ponytail_hook.py",
        ),
        (
            "modules/ponytail/scripts/antigravity-hook.js",
            "tests/test_eng_flow_contracts.py",
        ),
        ("docs/harness/architecture.md", "tests/test_docs_governance.py"),
    ],
)
def test_select_tests_covers_monorepo_paths(
    changed_path: str, expected_test: str
) -> None:
    targets, mode = related_tests.select_tests([changed_path])
    assert mode == "related"
    assert expected_test in targets, f"{changed_path} -> {targets}"


def test_select_tests_skips_unrelated_markdown() -> None:
    targets, mode = related_tests.select_tests(["README.md"])
    assert mode == "related"
    assert targets == []


@pytest.mark.parametrize(
    "changed_path",
    [
        "pyproject.toml",
        "modules/execution-gate/scripts/gate_core.py",
    ],
)
def test_select_tests_triggers_run_all_for_global_configs_and_gate(
    changed_path: str,
) -> None:
    targets, mode = related_tests.select_tests([changed_path])
    assert mode == "run_all"
    assert "tests/test_ops_and_installer.py" in targets
    assert "modules/execution-gate/tests/test_checks.py" in targets
    assert "modules/execution-gate/tests/test_e2e_multilang.py" not in targets


def test_select_tests_handles_windows_backslashes_and_posix_normalization() -> None:
    targets_win, mode_win = related_tests.select_tests([r"scripts\install_plugin.py"])
    targets_posix, mode_posix = related_tests.select_tests(
        ["scripts/install_plugin.py"]
    )
    assert mode_win == mode_posix == "related"
    assert targets_win == targets_posix
    assert "tests/test_ops_and_installer.py" in targets_win
    # Ensure module_names generates namespace-package dotted path for scripts/
    names = related_tests.module_names(
        Path(related_tests.ROOT) / "scripts" / "install_plugin.py"
    )
    assert "scripts.install_plugin" in names
