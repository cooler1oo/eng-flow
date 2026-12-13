#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Hook Adapter seam tests for tightened Investigation (INV) rule and safe exemptions."""

import os
import sys
import uuid

import pytest

HERE = os.path.dirname(os.path.abspath(__file__))
PLUGIN = os.path.dirname(HERE)
SCRIPTS_DIR = os.path.join(PLUGIN, "scripts")
if SCRIPTS_DIR not in sys.path:
    sys.path.insert(0, SCRIPTS_DIR)
import agate  # noqa: E402


def run_hook(sub, payload, state_dir, extra_env=None):
    merged_env = {"GATE_HOME": None}
    if extra_env:
        merged_env.update(extra_env)
    out, stderr_text, rc = agate.dispatch_event(
        sub,
        payload,
        state_dir=state_dir,
        cwd=PLUGIN,
        extra_env=merged_env,
    )
    assert rc == 0, stderr_text
    return out


def test_list_dir_does_not_unlock_existing_code_or_frontend_files(tmp_path):
    state_dir = str(tmp_path / "state")
    work = tmp_path / "work"
    work.mkdir()
    code_file = work / "app.py"
    front_file = work / "index.html"
    code_file.write_text("print('hi')\n", encoding="utf-8")
    front_file.write_text("<html></html>\n", encoding="utf-8")

    sid = str(uuid.uuid4())
    # Listing the directory must NOT unlock descendant files for editing
    run_hook(
        "post",
        {
            "conversationId": sid,
            "cwd": str(work),
            "toolCall": {"name": "list_dir", "args": {"DirectoryPath": str(work)}},
        },
        state_dir,
    )

    out_code = run_hook(
        "pre",
        {
            "conversationId": sid,
            "cwd": str(work),
            "toolCall": {"name": "edit_file", "args": {"Path": str(code_file)}},
        },
        state_dir,
    )
    assert out_code.get("decision") == "deny", out_code
    assert "INV" in (out_code.get("reason") or ""), out_code

    out_front = run_hook(
        "pre",
        {
            "conversationId": sid,
            "cwd": str(work),
            "toolCall": {"name": "write_file", "args": {"Path": str(front_file)}},
        },
        state_dir,
    )
    assert out_front.get("decision") == "deny", out_front
    assert "INV" in (out_front.get("reason") or ""), out_front


def test_reading_sibling_file_does_not_unlock_unread_target(tmp_path):
    state_dir = str(tmp_path / "state")
    work = tmp_path / "work"
    work.mkdir()
    read_file = work / "a.py"
    unread_file = work / "b.py"
    read_file.write_text("a = 1\n", encoding="utf-8")
    unread_file.write_text("b = 2\n", encoding="utf-8")

    sid = str(uuid.uuid4())
    run_hook(
        "post",
        {
            "conversationId": sid,
            "cwd": str(work),
            "toolCall": {"name": "read_file", "args": {"Path": str(read_file)}},
        },
        state_dir,
    )

    out = run_hook(
        "pre",
        {
            "conversationId": sid,
            "cwd": str(work),
            "toolCall": {"name": "edit_file", "args": {"Path": str(unread_file)}},
        },
        state_dir,
    )
    assert out.get("decision") == "deny", out
    assert "INV" in (out.get("reason") or ""), out


def test_read_normalizes_case_separators_relative_and_extended_prefix(tmp_path):
    state_dir = str(tmp_path / "state")
    work = tmp_path / "WorkDir"
    sub = work / "Src"
    sub.mkdir(parents=True)
    target = sub / "App.py"
    target.write_text("x = 1\n", encoding="utf-8")

    sid = str(uuid.uuid4())
    run_hook(
        "post",
        {
            "conversationId": sid,
            "cwd": str(work),
            "toolCall": {"name": "read_file", "args": {"Path": str(target)}},
        },
        state_dir,
    )

    # Different slash style, relative path with cwd, and case variation (Windows)
    variants = [
        ("edit_file", "Path", str(target).replace("\\", "/")),
        ("edit_file", "Path", "Src/App.py"),
    ]
    if os.name == "nt":
        variants.append(("edit_file", "Path", str(target).lower()))
        variants.append(("edit_file", "Path", "\\\\?\\" + str(target)))

    for tool_name, arg_key, candidate in variants:
        out = run_hook(
            "pre",
            {
                "conversationId": sid,
                "cwd": str(work),
                "toolCall": {"name": tool_name, "args": {arg_key: candidate}},
            },
            state_dir,
        )
        assert out == {"decision": "allow"}, (
            f"Unexpected block for variant {candidate}: {out}"
        )


def test_mcp_read_slices_unlocks_only_read_targets_including_windows_line_ranges(
    tmp_path,
):
    state_dir = str(tmp_path / "state")
    work = tmp_path / "work"
    src = work / "src"
    src.mkdir(parents=True)
    f_outline = src / "outline.py"
    f_range = src / "range.py"
    f_slice = src / "slice.ts"
    f_unread = src / "unread.py"
    for f in (f_outline, f_range, f_slice, f_unread):
        f.write_text("v = 1\n", encoding="utf-8")

    sid = str(uuid.uuid4())
    run_hook(
        "post",
        {
            "conversationId": sid,
            "cwd": str(work),
            "toolCall": {
                "name": "mcp_agy-dart_fast_read_slices",
                "args": {
                    "outlines": ["src/outline.py"],
                    "lineRanges": [f"{f_range}:1-5"],
                    "slices": [{"path": "src/slice.ts", "start": 1, "end": 5}],
                },
            },
        },
        state_dir,
    )

    for allowed in (f_outline, f_range, f_slice):
        out = run_hook(
            "pre",
            {
                "conversationId": sid,
                "cwd": str(work),
                "toolCall": {"name": "edit_file", "args": {"Path": str(allowed)}},
            },
            state_dir,
        )
        assert out == {"decision": "allow"}, f"Expected allow for {allowed}, got {out}"

    out_unread = run_hook(
        "pre",
        {
            "conversationId": sid,
            "cwd": str(work),
            "toolCall": {"name": "edit_file", "args": {"Path": str(f_unread)}},
        },
        state_dir,
    )
    assert out_unread.get("decision") == "deny", out_unread
    assert "INV" in (out_unread.get("reason") or ""), out_unread


def test_mcp_read_slices_supports_multi_segment_line_ranges(tmp_path):
    state_dir = str(tmp_path / "state")
    work = tmp_path / "work"
    src = work / "src"
    src.mkdir(parents=True)
    f_rel = src / "rel_multi.py"
    f_abs = src / "abs_multi.py"
    f_unread = src / "unread.py"
    for f in (f_rel, f_abs, f_unread):
        f.write_text("v = 1\n", encoding="utf-8")

    sid = str(uuid.uuid4())
    run_hook(
        "post",
        {
            "conversationId": sid,
            "cwd": str(work),
            "toolCall": {
                "name": "mcp_agy-dart_fast_read_slices",
                "args": {
                    "cwd": str(work),
                    "lineRanges": [
                        "src/rel_multi.py:1-5,9-12",
                        f"{f_abs}:1-5,10-20,30",
                    ],
                },
            },
        },
        state_dir,
    )

    for allowed in (f_rel, f_abs):
        out = run_hook(
            "pre",
            {
                "conversationId": sid,
                "cwd": str(work),
                "toolCall": {"name": "edit_file", "args": {"Path": str(allowed)}},
            },
            state_dir,
        )
        assert out == {"decision": "allow"}, f"Expected allow for {allowed}, got {out}"

    out_unread = run_hook(
        "pre",
        {
            "conversationId": sid,
            "cwd": str(work),
            "toolCall": {"name": "edit_file", "args": {"Path": str(f_unread)}},
        },
        state_dir,
    )
    assert out_unread.get("decision") == "deny", out_unread
    assert "INV" in (out_unread.get("reason") or ""), out_unread


def test_native_grep_search_unlocks_only_matched_files(tmp_path):
    state_dir = str(tmp_path / "state")
    work = tmp_path / "work"
    src = work / "src"
    src.mkdir(parents=True)
    hit_file = src / "hit.py"
    miss_file = src / "miss.py"
    hit_file.write_text("def needle():\n    return 1\n", encoding="utf-8")
    miss_file.write_text("def other():\n    return 2\n", encoding="utf-8")

    sid = str(uuid.uuid4())
    # Search with no matches unlocks nothing
    run_hook(
        "post",
        {
            "conversationId": sid,
            "cwd": str(work),
            "toolCall": {
                "name": "grep_search",
                "args": {"SearchPath": str(work), "Query": "nonexistent_symbol"},
            },
            "output": "No matches found",
        },
        state_dir,
    )
    out_none = run_hook(
        "pre",
        {
            "conversationId": sid,
            "cwd": str(work),
            "toolCall": {"name": "edit_file", "args": {"Path": str(hit_file)}},
        },
        state_dir,
    )
    assert out_none.get("decision") == "deny", out_none

    # Search that matches hit.py unlocks hit.py only, not miss.py
    run_hook(
        "post",
        {
            "conversationId": sid,
            "cwd": str(work),
            "toolCall": {
                "name": "grep_search",
                "args": {"SearchPath": str(work), "Query": "needle"},
            },
            "output": "src/hit.py:1:def needle():\n",
        },
        state_dir,
    )

    out_hit = run_hook(
        "pre",
        {
            "conversationId": sid,
            "cwd": str(work),
            "toolCall": {"name": "edit_file", "args": {"Path": str(hit_file)}},
        },
        state_dir,
    )
    assert out_hit == {"decision": "allow"}, out_hit

    out_miss = run_hook(
        "pre",
        {
            "conversationId": sid,
            "cwd": str(work),
            "toolCall": {"name": "edit_file", "args": {"Path": str(miss_file)}},
        },
        state_dir,
    )
    assert out_miss.get("decision") == "deny", out_miss
    assert "INV" in (out_miss.get("reason") or ""), out_miss


def test_mcp_batch_search_unlocks_only_matched_files(tmp_path):
    state_dir = str(tmp_path / "state")
    work = tmp_path / "work"
    src = work / "src"
    src.mkdir(parents=True)
    hit_ts = src / "mcp_hit.ts"
    miss_ts = src / "mcp_miss.ts"
    hit_ts.write_text("export const token = 1;\n", encoding="utf-8")
    miss_ts.write_text("export const other = 2;\n", encoding="utf-8")

    sid = str(uuid.uuid4())
    run_hook(
        "post",
        {
            "conversationId": sid,
            "cwd": str(work),
            "toolCall": {
                "name": "mcp_agy-dart_fast_batch_search",
                "args": {"cwd": str(work), "queries": [{"pattern": "token"}]},
            },
            "toolResponse": {
                "results": [
                    {
                        "query": "token",
                        "matches": [
                            {
                                "path": "src/mcp_hit.ts",
                                "line": 1,
                                "text": "export const token = 1;",
                            }
                        ],
                    },
                    {
                        "query": "empty",
                        "matches": [],
                    },
                ]
            },
        },
        state_dir,
    )

    out_hit = run_hook(
        "pre",
        {
            "conversationId": sid,
            "cwd": str(work),
            "toolCall": {"name": "edit_file", "args": {"Path": str(hit_ts)}},
        },
        state_dir,
    )
    assert out_hit == {"decision": "allow"}, out_hit

    out_miss = run_hook(
        "pre",
        {
            "conversationId": sid,
            "cwd": str(work),
            "toolCall": {"name": "edit_file", "args": {"Path": str(miss_ts)}},
        },
        state_dir,
    )
    assert out_miss.get("decision") == "deny", out_miss
    assert "INV" in (out_miss.get("reason") or ""), out_miss


def test_mcp_batch_search_mixed_hit_and_zero_matches_keeps_hit(tmp_path):
    state_dir = str(tmp_path / "state")
    work = tmp_path / "work"
    src = work / "src"
    src.mkdir(parents=True)
    hit_ts = src / "mixed_hit.ts"
    miss_ts = src / "mixed_miss.ts"
    hit_ts.write_text("export const token = 1;\n", encoding="utf-8")
    miss_ts.write_text("export const other = 2;\n", encoding="utf-8")

    sid = str(uuid.uuid4())
    run_hook(
        "post",
        {
            "conversationId": sid,
            "cwd": str(work),
            "toolCall": {
                "name": "mcp_agy-dart_fast_batch_search",
                "args": {
                    "cwd": str(work),
                    "queries": [{"pattern": "token"}, {"pattern": "nope"}],
                },
            },
            "output": (
                "## query 1: token\n"
                "src/mixed_hit.ts:1:export const token = 1;\n"
                "\n"
                "## src/mixed_miss.ts (0 matches)\n"
                "No matches found\n"
            ),
        },
        state_dir,
    )

    out_hit = run_hook(
        "pre",
        {
            "conversationId": sid,
            "cwd": str(work),
            "toolCall": {"name": "edit_file", "args": {"Path": str(hit_ts)}},
        },
        state_dir,
    )
    assert out_hit == {"decision": "allow"}, out_hit

    out_miss = run_hook(
        "pre",
        {
            "conversationId": sid,
            "cwd": str(work),
            "toolCall": {"name": "edit_file", "args": {"Path": str(miss_ts)}},
        },
        state_dir,
    )
    assert out_miss.get("decision") == "deny", out_miss
    assert "INV" in (out_miss.get("reason") or ""), out_miss


def test_new_code_and_frontend_files_exempt_from_inv_but_still_require_verification(
    tmp_path,
):
    state_dir = str(tmp_path / "state")
    work = tmp_path / "work"
    work.mkdir()

    # Native write_file creating new code file -> allowed by INV, tracked for verification
    sid_code = str(uuid.uuid4())
    new_py = work / "new_mod.py"
    out_pre_py = run_hook(
        "pre",
        {
            "conversationId": sid_code,
            "cwd": str(work),
            "toolCall": {"name": "write_file", "args": {"Path": str(new_py)}},
        },
        state_dir,
    )
    assert out_pre_py == {"decision": "allow"}, out_pre_py
    run_hook(
        "post",
        {
            "conversationId": sid_code,
            "cwd": str(work),
            "toolCall": {"name": "write_file", "args": {"Path": str(new_py)}},
        },
        state_dir,
    )
    out_stop_py = run_hook(
        "stop", {"conversationId": sid_code, "cwd": str(work)}, state_dir
    )
    assert out_stop_py.get("decision") == "continue", out_stop_py

    # Native write_to_file creating new frontend file -> allowed by INV, tracked for frontend verification
    sid_front = str(uuid.uuid4())
    new_tsx = work / "NewPage.tsx"
    out_pre_tsx = run_hook(
        "pre",
        {
            "conversationId": sid_front,
            "cwd": str(work),
            "toolCall": {"name": "write_to_file", "args": {"TargetFile": str(new_tsx)}},
        },
        state_dir,
    )
    assert out_pre_tsx == {"decision": "allow"}, out_pre_tsx
    run_hook(
        "post",
        {
            "conversationId": sid_front,
            "cwd": str(work),
            "toolCall": {"name": "write_to_file", "args": {"TargetFile": str(new_tsx)}},
        },
        state_dir,
    )
    out_stop_tsx = run_hook(
        "stop", {"conversationId": sid_front, "cwd": str(work)}, state_dir
    )
    assert out_stop_tsx.get("decision") == "continue", out_stop_tsx
    assert "FRONTEND" in (out_stop_tsx.get("reason") or ""), out_stop_tsx

    # MCP apply_edits creating new code file -> allowed by INV, tracked for verification
    sid_mcp = str(uuid.uuid4())
    out_pre_mcp = run_hook(
        "pre",
        {
            "conversationId": sid_mcp,
            "cwd": str(work),
            "toolCall": {
                "name": "mcp_agy-dart_fast_apply_edits",
                "args": {
                    "cwd": str(work),
                    "edits": [
                        {"path": "created_via_mcp.py", "old": "", "new": "x = 1\n"}
                    ],
                },
            },
        },
        state_dir,
    )
    assert out_pre_mcp == {"decision": "allow"}, out_pre_mcp
    run_hook(
        "post",
        {
            "conversationId": sid_mcp,
            "cwd": str(work),
            "toolCall": {
                "name": "mcp_agy-dart_fast_apply_edits",
                "args": {
                    "cwd": str(work),
                    "edits": [
                        {"path": "created_via_mcp.py", "old": "", "new": "x = 1\n"}
                    ],
                },
            },
        },
        state_dir,
    )
    out_stop_mcp = run_hook(
        "stop", {"conversationId": sid_mcp, "cwd": str(work)}, state_dir
    )
    assert out_stop_mcp.get("decision") == "continue", out_stop_mcp


@pytest.mark.parametrize(
    "rel_path",
    [
        "frontend/package-lock.json",
        "frontend/pnpm-lock.yaml",
        "frontend/yarn.lock",
        "frontend/poetry.lock",
        "frontend/uv.lock",
        "frontend/Cargo.lock",
        "frontend/go.sum",
        "components/__snapshots__/Button.test.tsx.snap",
    ],
)
def test_existing_lock_and_snapshot_files_are_exempt_from_inv(tmp_path, rel_path):
    state_dir = str(tmp_path / "state")
    work = tmp_path / "work"
    target = work / rel_path
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text("existing artifact\n", encoding="utf-8")

    out = run_hook(
        "pre",
        {
            "conversationId": str(uuid.uuid4()),
            "cwd": str(work),
            "toolCall": {"name": "edit_file", "args": {"Path": str(target)}},
        },
        state_dir,
    )
    assert out == {"decision": "allow"}, (
        f"Expected INV exemption for {rel_path}, got {out}"
    )


def test_mcp_apply_edits_enforces_inv_across_all_batch_targets(tmp_path):
    state_dir = str(tmp_path / "state")
    work = tmp_path / "work"
    src = work / "src"
    src.mkdir(parents=True)
    one = src / "one.py"
    two = src / "two.py"
    one.write_text("a = 1\n", encoding="utf-8")
    two.write_text("b = 2\n", encoding="utf-8")

    sid = str(uuid.uuid4())
    # Read only one.py via native read_file
    run_hook(
        "post",
        {
            "conversationId": sid,
            "cwd": str(work),
            "toolCall": {"name": "read_file", "args": {"Path": str(one)}},
        },
        state_dir,
    )

    batch_call = {
        "conversationId": sid,
        "cwd": str(work),
        "toolCall": {
            "name": "mcp_agy-dart_fast_apply_edits",
            "args": {
                "edits": [
                    {"path": "src/one.py", "old": "a = 1", "new": "a = 10"},
                    {"path": "src/two.py", "old": "b = 2", "new": "b = 20"},
                ]
            },
        },
    }

    # two.py is uninvestigated -> batch denied by INV
    out_denied = run_hook("pre", batch_call, state_dir)
    assert out_denied.get("decision") == "deny", out_denied
    assert "INV" in (out_denied.get("reason") or ""), out_denied

    # Search hits two.py via MCP batch_search -> now both are investigated
    run_hook(
        "post",
        {
            "conversationId": sid,
            "cwd": str(work),
            "toolCall": {
                "name": "mcp_agy-dart_fast_batch_search",
                "args": {"cwd": str(work), "queries": [{"pattern": "b = 2"}]},
            },
            "toolResponse": {"matches": [{"path": "src/two.py", "line": 1}]},
        },
        state_dir,
    )

    out_allowed = run_hook("pre", batch_call, state_dir)
    assert out_allowed == {"decision": "allow"}, out_allowed

    run_hook("post", batch_call, state_dir)
    out_stop = run_hook("stop", {"conversationId": sid, "cwd": str(work)}, state_dir)
    assert out_stop.get("decision") == "continue", out_stop
