#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Structural and portability validation for root eng-flow hooks.json and plugin.json."""

from __future__ import annotations

import json
import os
import re
import shlex
import subprocess
import sys
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parents[3]
LEGACY_GATE_DIR = REPO_ROOT / "modules" / "execution-gate"
HOOKS_FILE = REPO_ROOT / "hooks.json"
MANIFEST_FILE = REPO_ROOT / "plugin.json"

ALLOWED_EVENTS = {
    "SessionStart",
    "PreToolUse",
    "PostToolUse",
    "PreInvocation",
    "PostInvocation",
    "Stop",
}
FLAT_EVENTS = {"SessionStart", "PreInvocation", "PostInvocation", "Stop"}
GROUPED_EVENTS = {"PreToolUse", "PostToolUse"}

# Detect hardcoded machine-specific absolute paths (Windows drive letters, Unix home dirs, plugin install paths).
ABSOLUTE_PATH_PATTERNS = (
    re.compile(r"(?:^|[\s\"'])[A-Za-z]:[\\/]"),
    re.compile(r"(?:^|[\s\"'])/(?:Users|home|opt|usr|var|etc)/"),
    re.compile(r"\.gemini[\\/]config[\\/]plugins[\\/]"),
)


def _iter_handlers(hook_bundle: dict[str, Any]) -> list[tuple[str, dict[str, Any]]]:
    handlers: list[tuple[str, dict[str, Any]]] = []
    for event, entries in hook_bundle.items():
        if event in FLAT_EVENTS:
            for item in entries:
                handlers.append((event, item))
        elif event in GROUPED_EVENTS:
            for group in entries:
                for item in group.get("hooks", []):
                    handlers.append((event, item))
    return handlers


def test_hooks_structure_and_lifecycle_events() -> None:
    data = json.loads(HOOKS_FILE.read_text(encoding="utf-8-sig"))
    assert "SessionStart" not in data and "hooks" not in data
    assert set(data.keys()) == {"execution-gate", "ponytail-mode"}

    gate_hook = data["execution-gate"]
    assert set(gate_hook) <= ALLOWED_EVENTS
    assert {"SessionStart", "PreToolUse", "PostToolUse", "Stop"} <= set(gate_hook)
    assert "UserPromptSubmit" not in gate_hook

    ponytail_hook = data["ponytail-mode"]
    assert set(ponytail_hook) <= ALLOWED_EVENTS
    assert {"SessionStart", "PreInvocation"} <= set(ponytail_hook)
    assert "UserPromptSubmit" not in ponytail_hook

    for bundle in (gate_hook, ponytail_hook):
        for event in FLAT_EVENTS & set(bundle):
            assert isinstance(bundle[event], list) and bundle[event]
            for handler in bundle[event]:
                assert isinstance(handler, dict)
                assert isinstance(handler.get("command"), str)

        for event in GROUPED_EVENTS & set(bundle):
            assert isinstance(bundle[event], list) and bundle[event]
            for group in bundle[event]:
                assert isinstance(group, dict)
                assert "matcher" in group
                assert isinstance(group.get("hooks"), list) and group["hooks"]
                for handler in group["hooks"]:
                    assert isinstance(handler, dict)
                    assert isinstance(handler.get("command"), str)


def test_hooks_commands_are_portable_and_scripts_exist() -> None:
    data = json.loads(HOOKS_FILE.read_text(encoding="utf-8-sig"))

    expected_runtime = {
        "execution-gate": ({"python", "python3"}, "agate.py"),
        "ponytail-mode": ({"node"}, "antigravity-hook.js"),
    }

    for group_name, (allowed_bins, expected_script_name) in expected_runtime.items():
        handlers = _iter_handlers(data[group_name])
        assert handlers, f"No handlers in {group_name}"
        for event, handler in handlers:
            cmd = handler["command"]
            for pattern in ABSOLUTE_PATH_PATTERNS:
                assert not pattern.search(cmd), (
                    f"{group_name}.{event} command contains hardcoded absolute path: {cmd}"
                )
            assert "AGENTS.md" not in cmd

            tokens = shlex.split(cmd, posix=True)
            assert len(tokens) >= 2, f"{group_name}.{event} command too short: {cmd}"
            assert tokens[0] in allowed_bins, (
                f"{group_name}.{event} must use portable executable in {allowed_bins}, got: {tokens[0]}"
            )
            script_rel = tokens[1]
            assert not Path(script_rel).is_absolute(), (
                f"{group_name}.{event} script path must be relative to plugin root: {script_rel}"
            )
            assert "\\" not in script_rel, (
                f"{group_name}.{event} script path must use POSIX separators: {script_rel}"
            )
            script_path = (REPO_ROOT / script_rel).resolve()
            assert script_path.is_file(), (
                f"{group_name}.{event} referenced script does not exist: {script_path}"
            )
            assert script_path.name == expected_script_name


def test_plugin_manifest_and_rules_dir() -> None:
    manifest = json.loads(MANIFEST_FILE.read_text(encoding="utf-8-sig"))
    assert manifest.get("name") == "eng-flow"
    assert manifest.get("version")
    assert manifest.get("license") == "MIT"
    assert manifest.get("hooks") == "./hooks.json"

    skills = manifest.get("skills")
    assert isinstance(skills, list) and skills
    for rel in skills:
        assert (REPO_ROOT / rel).is_dir(), f"Missing skills dir in plugin.json: {rel}"

    rules_file = REPO_ROOT / "rules" / "AGENTS.md"
    assert rules_file.is_file() and rules_file.read_text(encoding="utf-8").strip()

    # Legacy nested manifests must remain deleted so root plugin.json/hooks.json stay the single truth.
    assert not (LEGACY_GATE_DIR / "hooks.json").exists()
    assert not (LEGACY_GATE_DIR / "plugin.json").exists()


def test_hooks_session_command_executes_from_plugin_root(tmp_path: Path) -> None:
    data = json.loads(HOOKS_FILE.read_text(encoding="utf-8-sig"))
    cmd = data["execution-gate"]["SessionStart"][0]["command"]
    tokens = shlex.split(cmd, posix=True)
    # Use the active interpreter for CI portability while keeping the exact script & args from hooks.json.
    env = dict(os.environ, GATE_STATE_DIR=str(tmp_path), GATE_LOG_DIR=str(tmp_path))
    proc = subprocess.run(
        [sys.executable, *tokens[1:]],
        input=b'{"conversationId":"hooks-smoke"}',
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        cwd=str(REPO_ROOT),
        env=env,
        timeout=30,
    )
    assert proc.returncode == 0, proc.stderr.decode("utf-8", "replace")
    assert json.loads(proc.stdout.decode("utf-8")) == {}


def test_related_tests_covers_plugin_core_paths() -> None:
    sys.path.insert(0, str(REPO_ROOT / "scripts"))
    import related_tests

    assert {"hooks.json", "plugin.json"} <= related_tests.RUN_ALL_FILES
    assert any(
        "modules/execution-gate/scripts/agate.py".startswith(p)
        for p in related_tests.RUN_ALL_PREFIXES
    )
    assert any(
        "modules/execution-gate/checks/run.py".startswith(p)
        for p in related_tests.RUN_ALL_PREFIXES
    )
