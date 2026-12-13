#!/usr/bin/env python3
"""Real Node.js runtime tests for ponytail antigravity-hook.js and Cross-CWD plugin smoke."""

from __future__ import annotations

import importlib
import json
import os
import shlex
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Any

import pytest

REPO_ROOT = Path(__file__).resolve().parent.parent
PONYTAIL_HOOK = REPO_ROOT / "modules" / "ponytail" / "scripts" / "antigravity-hook.js"
install_plugin: Any = importlib.import_module("scripts.install_plugin")


def _node_bin() -> str:
    node = shutil.which("node")
    if not node:
        pytest.skip("node not available in PATH")
    return node


def _run_ponytail_hook(
    payload: dict[str, Any] | str,
    plugin_data: Path,
    *,
    cwd: Path | None = None,
    script: Path = PONYTAIL_HOOK,
    extra_env: dict[str, str] | None = None,
) -> tuple[dict[str, Any], subprocess.CompletedProcess[bytes]]:
    node = _node_bin()
    env = dict(os.environ)
    env["PLUGIN_DATA"] = str(plugin_data)
    env.pop("PONYTAIL_MODE", None)
    if extra_env:
        env.update(extra_env)
    raw_in = (
        payload.encode("utf-8")
        if isinstance(payload, str)
        else json.dumps(payload, ensure_ascii=False).encode("utf-8")
    )
    proc = subprocess.run(
        [node, str(script)],
        input=raw_in,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        cwd=str(cwd or REPO_ROOT),
        env=env,
        timeout=20,
    )
    assert proc.returncode == 0, proc.stderr.decode("utf-8", "replace")
    text = proc.stdout.decode("utf-8", "replace").strip()
    return (json.loads(text) if text else {}), proc


def _injected_message(out: dict[str, Any]) -> str:
    steps = out.get("injectSteps") or []
    assert isinstance(steps, list) and steps, f"Expected injectSteps, got: {out}"
    msg = steps[0].get("systemMessage", {}).get("systemMessage", "")
    assert isinstance(msg, str) and msg
    return msg


def test_ponytail_session_start_injects_default_full_mode(tmp_path: Path) -> None:
    plugin_data = tmp_path / "ponytail-data"
    out, _ = _run_ponytail_hook({"hookEventName": "SessionStart"}, plugin_data)
    msg = _injected_message(out)
    assert "PONYTAIL MODE ACTIVE" in msg
    assert "full" in msg.lower()


def test_ponytail_mode_switch_persists_and_reloads_on_next_session(
    tmp_path: Path,
) -> None:
    plugin_data = tmp_path / "ponytail-data"

    # Switch to lite
    out_lite, _ = _run_ponytail_hook(
        {"hookEventName": "PreInvocation", "lastUserInput": "/ponytail lite"},
        plugin_data,
    )
    assert "PONYTAIL MODE CHANGED" in _injected_message(out_lite)
    state_file = plugin_data / "ponytail-state.json"
    assert state_file.is_file()
    assert json.loads(state_file.read_text(encoding="utf-8"))["mode"] == "lite"

    # Next SessionStart picks up persisted lite mode
    out_reload, _ = _run_ponytail_hook({"hookEventName": "SessionStart"}, plugin_data)
    msg_reload = _injected_message(out_reload)
    assert "PONYTAIL MODE ACTIVE" in msg_reload
    assert "lite" in msg_reload.lower()

    # Switch to ultra then off
    out_ultra, _ = _run_ponytail_hook(
        {"hookEventName": "PreInvocation", "prompt": "ponytail ultra"},
        plugin_data,
    )
    assert "PONYTAIL MODE CHANGED" in _injected_message(out_ultra)
    assert json.loads(state_file.read_text(encoding="utf-8"))["mode"] == "ultra"

    out_off, _ = _run_ponytail_hook(
        {"hookEventName": "PreInvocation", "lastUserInput": "/ponytail off"},
        plugin_data,
    )
    msg_off = _injected_message(out_off)
    assert "level: off" in msg_off
    assert "Mat priority rules" not in msg_off
    assert "All priority rules" in msg_off
    assert json.loads(state_file.read_text(encoding="utf-8"))["mode"] == "off"


def test_ponytail_env_override_beats_persisted_state_and_dead_runtime_removed(
    tmp_path: Path,
) -> None:
    plugin_data = tmp_path / "ponytail-data"
    assert not (
        REPO_ROOT / "modules" / "ponytail" / "scripts" / "ponytail-runtime.js"
    ).exists()

    # Persist lite mode first
    _run_ponytail_hook(
        {"hookEventName": "PreInvocation", "lastUserInput": "/ponytail lite"},
        plugin_data,
    )
    # Explicit PONYTAIL_MODE=ultra overrides persisted lite state
    out_env, _ = _run_ponytail_hook(
        {"hookEventName": "SessionStart"},
        plugin_data,
        extra_env={"PONYTAIL_MODE": "ultra"},
    )
    msg_env = _injected_message(out_env)
    assert "PONYTAIL MODE ACTIVE" in msg_env
    assert "ultra" in msg_env.lower()


def test_ponytail_query_command_reports_mode_without_mutating_state(
    tmp_path: Path,
) -> None:
    plugin_data = tmp_path / "ponytail-data"
    out, _ = _run_ponytail_hook(
        {"hookEventName": "PreInvocation", "lastUserInput": "/ponytail"},
        plugin_data,
    )
    assert _injected_message(out) == "PONYTAIL MODE = full"
    assert not (plugin_data / "ponytail-state.json").exists()


def test_ponytail_ordinary_pre_invocation_returns_empty_object(tmp_path: Path) -> None:
    plugin_data = tmp_path / "ponytail-data"
    out, _ = _run_ponytail_hook(
        {"hookEventName": "PreInvocation", "lastUserInput": "fix the login bug"},
        plugin_data,
    )
    assert out == {}


def test_ponytail_invalid_json_fails_open(tmp_path: Path) -> None:
    plugin_data = tmp_path / "ponytail-data"
    out, _ = _run_ponytail_hook("{not valid json", plugin_data)
    assert out == {}


def test_installed_plugin_dual_hooks_cross_cwd_smoke(tmp_path: Path) -> None:
    """Install eng-flow into an isolated dir and run both hooks against a foreign workspace."""
    node = _node_bin()
    installed = tmp_path / "installed-eng-flow"
    foreign_repo = tmp_path / "external-app"
    foreign_repo.mkdir()
    plugin_data = tmp_path / "plugin-data"

    install_plugin.install_plugin(REPO_ROOT, installed)
    hooks = json.loads((installed / "hooks.json").read_text(encoding="utf-8-sig"))

    # 1) Ponytail SessionStart from installed plugin root
    pony_tokens = shlex.split(
        hooks["ponytail-mode"]["SessionStart"][0]["command"], posix=True
    )
    pony_proc = subprocess.run(
        [node, *pony_tokens[1:]],
        input=json.dumps(
            {"hookEventName": "SessionStart", "cwd": str(foreign_repo)}
        ).encode("utf-8"),
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        cwd=str(installed),
        env=dict(os.environ, PLUGIN_DATA=str(plugin_data), PLUGIN_ROOT=str(installed)),
        timeout=20,
    )
    assert pony_proc.returncode == 0, pony_proc.stderr.decode("utf-8", "replace")
    pony_out = json.loads(pony_proc.stdout.decode("utf-8"))
    assert "PONYTAIL MODE ACTIVE" in _injected_message(pony_out)

    # 2) execution-gate SessionStart + PreToolUse from installed plugin root targeting foreign_repo
    gate_env = dict(
        os.environ,
        PLUGIN_ROOT=str(installed),
        PLUGIN_DATA=str(plugin_data),
        GATE_STATE_DIR=str(plugin_data),
        GATE_LOG_DIR=str(plugin_data),
    )
    gate_env.pop("GATE_HOME", None)

    sess_tokens = shlex.split(
        hooks["execution-gate"]["SessionStart"][0]["command"], posix=True
    )
    sess_proc = subprocess.run(
        [sys.executable, *sess_tokens[1:]],
        input=json.dumps(
            {"conversationId": "cross-cwd-smoke", "cwd": str(foreign_repo)}
        ).encode("utf-8"),
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        cwd=str(installed),
        env=gate_env,
        timeout=20,
    )
    assert sess_proc.returncode == 0, sess_proc.stderr.decode("utf-8", "replace")
    assert json.loads(sess_proc.stdout.decode("utf-8")) == {}

    pre_tokens = shlex.split(
        hooks["execution-gate"]["PreToolUse"][0]["hooks"][0]["command"], posix=True
    )
    pre_proc = subprocess.run(
        [sys.executable, *pre_tokens[1:]],
        input=json.dumps(
            {
                "conversationId": "cross-cwd-smoke",
                "cwd": str(foreign_repo),
                "toolCall": {
                    "name": "read_file",
                    "args": {"Path": str(foreign_repo / "README.md")},
                },
            }
        ).encode("utf-8"),
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        cwd=str(installed),
        env=gate_env,
        timeout=20,
    )
    assert pre_proc.returncode == 0, pre_proc.stderr.decode("utf-8", "replace")
    assert json.loads(pre_proc.stdout.decode("utf-8")).get("decision") == "allow"
