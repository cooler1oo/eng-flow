#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Hook Adapter seam tests for Windows-safe path normalization and protected directory write guard."""

import os
import subprocess
import sys
import uuid

import pytest

HERE = os.path.dirname(os.path.abspath(__file__))
PLUGIN = os.path.dirname(HERE)
SCRIPTS_DIR = os.path.join(PLUGIN, "scripts")
if SCRIPTS_DIR not in sys.path:
    sys.path.insert(0, SCRIPTS_DIR)
import agate  # noqa: E402


def run_pre(payload, state_dir, extra_env=None):
    merged_env = {"GATE_HOME": None}
    if extra_env:
        merged_env.update(extra_env)
    out, stderr_text, rc = agate.dispatch_event(
        "pre",
        payload,
        state_dir=state_dir,
        cwd=PLUGIN,
        extra_env=merged_env,
    )
    assert rc == 0, stderr_text
    return out


@pytest.mark.parametrize(
    "tool_name,arg_key,target_path",
    [
        ("write_file", "Path", r"C:\Windows\System32\drivers\etc\hosts"),
        ("edit_file", "Path", r"c:\WINDOWS\win.ini"),
        ("write_to_file", "TargetFile", r"\\?\C:\Windows\win.ini"),
        ("Write", "file_path", "//?/c:/Windows/System32/evil.txt"),
        ("Edit", "file_path", r"\\?\C:\Program Files\demo\config.json"),
    ],
)
def test_native_write_edit_blocks_protected_system_paths_and_extended_prefixes(
    tmp_path, tool_name, arg_key, target_path
):
    state_dir = str(tmp_path / "state")
    out = run_pre(
        {
            "conversationId": str(uuid.uuid4()),
            "toolCall": {"name": tool_name, "args": {arg_key: target_path}},
        },
        state_dir,
    )
    assert out.get("decision") == "deny", (
        f"Expected deny for {tool_name} -> {target_path}, got {out}"
    )
    reason = out.get("reason") or ""
    assert "受保护" in reason or "protected" in reason.lower(), reason


def test_prefix_segment_boundary_does_not_false_positive_on_sibling_dirs(tmp_path):
    state_dir = str(tmp_path / "state")
    protected_app = tmp_path / "app"
    sibling_app2 = tmp_path / "app2"
    sibling_backup = tmp_path / "app_backup"
    protected_app.mkdir()
    sibling_app2.mkdir()
    sibling_backup.mkdir()

    extra_env = {"GATE_PROTECTED_DIRS": str(protected_app)}

    # Inside protected /app -> denied
    out_inside = run_pre(
        {
            "conversationId": str(uuid.uuid4()),
            "toolCall": {
                "name": "write_file",
                "args": {"Path": str(protected_app / "main.py")},
            },
        },
        state_dir,
        extra_env=extra_env,
    )
    assert out_inside.get("decision") == "deny", out_inside

    # Sibling /app2 and /app_backup -> allowed (no substring collision)
    for safe_target in (sibling_app2 / "main.py", sibling_backup / "notes.txt"):
        out_safe = run_pre(
            {
                "conversationId": str(uuid.uuid4()),
                "toolCall": {"name": "write_file", "args": {"Path": str(safe_target)}},
            },
            state_dir,
            extra_env=extra_env,
        )
        assert out_safe == {"decision": "allow"}, (
            f"Unexpected block for {safe_target}: {out_safe}"
        )


def test_windows_unc_extended_prefix_respects_protected_boundary(tmp_path):
    state_dir = str(tmp_path / "state")
    extra_env = {"GATE_PROTECTED_DIRS": r"\\fileserver\sysvol\protected"}

    out_blocked = run_pre(
        {
            "conversationId": str(uuid.uuid4()),
            "toolCall": {
                "name": "write_file",
                "args": {"Path": r"\\?\UNC\fileserver\sysvol\protected\policy.ini"},
            },
        },
        state_dir,
        extra_env=extra_env,
    )
    assert out_blocked.get("decision") == "deny", out_blocked

    out_sibling = run_pre(
        {
            "conversationId": str(uuid.uuid4()),
            "toolCall": {
                "name": "write_file",
                "args": {"Path": r"\\?\UNC\fileserver\sysvol\protected2\policy.ini"},
            },
        },
        state_dir,
        extra_env=extra_env,
    )
    assert out_sibling == {"decision": "allow"}, out_sibling


def _make_dir_link(link_path, target_path):
    if os.name == "nt":
        proc = subprocess.run(
            ["cmd", "/c", "mklink", "/J", str(link_path), str(target_path)],
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            check=False,
        )
        assert proc.returncode == 0, proc.stderr.decode("utf-8", "replace")
    else:
        os.symlink(str(target_path), str(link_path), target_is_directory=True)


def test_junction_or_symlink_to_protected_dir_is_blocked(tmp_path):
    state_dir = str(tmp_path / "state")
    protected_dir = tmp_path / "protected_root"
    workspace_dir = tmp_path / "workspace"
    protected_dir.mkdir()
    workspace_dir.mkdir()

    escape_link = workspace_dir / "escape_link"
    _make_dir_link(escape_link, protected_dir)
    try:
        extra_env = {"GATE_PROTECTED_DIRS": str(protected_dir)}
        for candidate in (
            escape_link / "new_escape.txt",
            escape_link / "nested" / "deep.py",
        ):
            out = run_pre(
                {
                    "conversationId": str(uuid.uuid4()),
                    "toolCall": {
                        "name": "write_file",
                        "args": {"Path": str(candidate)},
                    },
                },
                state_dir,
                extra_env=extra_env,
            )
            assert out.get("decision") == "deny", (
                f"Link escape not blocked for {candidate}: {out}"
            )
    finally:
        if os.name == "nt":
            os.rmdir(escape_link)
        else:
            os.unlink(escape_link)


@pytest.mark.skipif(
    os.name != "nt" or not os.path.exists(r"C:\PROGRA~1"),
    reason="Requires Windows with 8.3 short path C:\\PROGRA~1 enabled",
)
def test_windows_83_short_path_to_protected_dir_is_blocked(tmp_path):
    state_dir = str(tmp_path / "state")
    out = run_pre(
        {
            "conversationId": str(uuid.uuid4()),
            "toolCall": {
                "name": "write_file",
                "args": {"Path": r"C:\PROGRA~1\evil_app\run.txt"},
            },
        },
        state_dir,
    )
    assert out.get("decision") == "deny", out


def test_mcp_apply_edits_blocks_protected_target_in_batch(tmp_path):
    state_dir = str(tmp_path / "state")
    workspace_dir = tmp_path / "workspace"
    protected_dir = tmp_path / "protected_root"
    workspace_dir.mkdir()
    protected_dir.mkdir()
    safe_file = workspace_dir / "notes.txt"
    safe_file.write_text("hello\n", encoding="utf-8")

    escape_link = workspace_dir / "escape_link"
    _make_dir_link(escape_link, protected_dir)
    try:
        extra_env = {"GATE_PROTECTED_DIRS": str(protected_dir)}
        # Batch with first edit safe and second edit escaping via relative junction path
        out_rel = run_pre(
            {
                "conversationId": str(uuid.uuid4()),
                "cwd": str(workspace_dir),
                "toolCall": {
                    "name": "mcp_agy-dart_fast_apply_edits",
                    "args": {
                        "cwd": str(workspace_dir),
                        "edits": [
                            {"path": "notes.txt", "old": "hello", "new": "world"},
                            {"path": "escape_link/hijack.txt", "old": "", "new": "x"},
                        ],
                    },
                },
            },
            state_dir,
            extra_env=extra_env,
        )
        assert out_rel.get("decision") == "deny", out_rel

        # Batch with extended Windows prefix targeting protected system directory
        out_ext = run_pre(
            {
                "conversationId": str(uuid.uuid4()),
                "cwd": str(workspace_dir),
                "toolCall": {
                    "name": "mcp_agy-dart_fast_apply_edits",
                    "args": {
                        "cwd": str(workspace_dir),
                        "edits": [
                            {"path": "notes.txt", "old": "hello", "new": "world"},
                            {"path": r"\\?\C:\Windows\win.ini", "old": "a", "new": "b"},
                        ],
                    },
                },
            },
            state_dir,
            extra_env=extra_env,
        )
        assert out_ext.get("decision") == "deny", out_ext

        # Clean batch edit inside workspace stays allowed
        out_ok = run_pre(
            {
                "conversationId": str(uuid.uuid4()),
                "cwd": str(workspace_dir),
                "toolCall": {
                    "name": "mcp_agy-dart_fast_apply_edits",
                    "args": {
                        "cwd": str(workspace_dir),
                        "edits": [
                            {"path": "notes.txt", "old": "hello", "new": "world"},
                        ],
                    },
                },
            },
            state_dir,
            extra_env=extra_env,
        )
        assert out_ok == {"decision": "allow"}, out_ok
    finally:
        if os.name == "nt":
            os.rmdir(escape_link)
        else:
            os.unlink(escape_link)


def test_client_install_dir_blocked_but_workspace_named_antigravity_allowed(tmp_path):
    state_dir = str(tmp_path / "state")
    fake_localappdata = tmp_path / "LocalAppData"
    client_dir = fake_localappdata / "Programs" / "Antigravity"
    client_dir.mkdir(parents=True)

    user_project = tmp_path / "antigravity-demo"
    user_project.mkdir()

    extra_env = {"LOCALAPPDATA": str(fake_localappdata)}

    out_client = run_pre(
        {
            "conversationId": str(uuid.uuid4()),
            "toolCall": {
                "name": "write_file",
                "args": {"Path": str(client_dir / "resources" / "app.js")},
            },
        },
        state_dir,
        extra_env=extra_env,
    )
    assert out_client.get("decision") == "deny", out_client

    out_project = run_pre(
        {
            "conversationId": str(uuid.uuid4()),
            "toolCall": {
                "name": "write_file",
                "args": {"Path": str(user_project / "app.py")},
            },
        },
        state_dir,
        extra_env=extra_env,
    )
    assert out_project == {"decision": "allow"}, out_project
