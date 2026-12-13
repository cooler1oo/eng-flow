#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Hook Adapter seam tests for T4: Verification State Machine upgrade."""

from __future__ import annotations

import json
import sys
import types
import uuid
from pathlib import Path
from typing import Any

PLUGIN = Path(__file__).resolve().parent.parent
SCRIPTS_DIR = PLUGIN / "scripts"
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))
import agate  # noqa: E402


def run_hook(
    sub: str,
    payload: dict[str, Any],
    state_dir: Path,
    cwd: Path | None = None,
) -> tuple[dict[str, Any], Any]:
    out, stderr_text, rc = agate.dispatch_event(
        sub,
        payload,
        state_dir=state_dir,
        cwd=cwd or PLUGIN,
        extra_env={"GATE_HOME": None},
    )
    proc = types.SimpleNamespace(
        returncode=rc,
        stdout=json.dumps(out, ensure_ascii=False).encode("utf-8"),
        stderr=stderr_text.encode("utf-8"),
    )
    return out, proc


def _edit_code_file(sid: str, target: Path, state_dir: Path, workspace: Path) -> None:
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text("x = 1\n", encoding="utf-8")
    run_hook(
        "post",
        {
            "conversationId": sid,
            "cwd": str(workspace),
            "toolCall": {"name": "read_file", "args": {"Path": str(target)}},
        },
        state_dir,
        cwd=workspace,
    )
    run_hook(
        "post",
        {
            "conversationId": sid,
            "cwd": str(workspace),
            "toolCall": {"name": "edit_file", "args": {"Path": str(target)}},
        },
        state_dir,
        cwd=workspace,
    )


def test_masking_commands_rejected_and_valid_multisegment_accepted(
    tmp_path: Path,
) -> None:
    state_dir = tmp_path / "state"
    work = tmp_path / "work"
    work.mkdir()
    target = work / "app.py"

    # 1. Error masking with `||` must be rejected
    sid_or = str(uuid.uuid4())
    _edit_code_file(sid_or, target, state_dir, work)
    run_hook(
        "post",
        {
            "conversationId": sid_or,
            "cwd": str(work),
            "toolCall": {
                "name": "run_command",
                "args": {"CommandLine": "pytest || true"},
            },
            "output": "1 passed",
        },
        state_dir,
        cwd=work,
    )
    out, _ = run_hook(
        "stop", {"conversationId": sid_or, "cwd": str(work)}, state_dir, cwd=work
    )
    assert out.get("decision") == "continue", (
        f"pytest || true should be rejected, got {out}"
    )

    # 2. Trailing command after `;` overwriting exit code must be rejected
    sid_semi = str(uuid.uuid4())
    _edit_code_file(sid_semi, target, state_dir, work)
    run_hook(
        "post",
        {
            "conversationId": sid_semi,
            "cwd": str(work),
            "toolCall": {
                "name": "run_command",
                "args": {"CommandLine": "pytest; echo ok"},
            },
            "output": "ok",
        },
        state_dir,
        cwd=work,
    )
    out, _ = run_hook(
        "stop", {"conversationId": sid_semi, "cwd": str(work)}, state_dir, cwd=work
    )
    assert out.get("decision") == "continue", (
        f"pytest; echo ok should be rejected, got {out}"
    )

    # 3. `cd backend && pytest` must be accepted
    sid_and = str(uuid.uuid4())
    _edit_code_file(sid_and, target, state_dir, work)
    run_hook(
        "post",
        {
            "conversationId": sid_and,
            "cwd": str(work),
            "toolCall": {
                "name": "run_command",
                "args": {"CommandLine": "cd backend && pytest"},
            },
            "output": "2 passed in 0.10s",
        },
        state_dir,
        cwd=work,
    )
    out, _ = run_hook(
        "stop", {"conversationId": sid_and, "cwd": str(work)}, state_dir, cwd=work
    )
    assert out == {}, f"cd backend && pytest should pass stop gate, got {out}"

    # 4. PowerShell 5.1 `cd frontend; npm test` (test command as final segment) must be accepted
    sid_ps = str(uuid.uuid4())
    _edit_code_file(sid_ps, target, state_dir, work)
    run_hook(
        "post",
        {
            "conversationId": sid_ps,
            "cwd": str(work),
            "toolCall": {
                "name": "run_command",
                "args": {"CommandLine": "cd frontend; npm test"},
            },
            "output": "3 passed",
        },
        state_dir,
        cwd=work,
    )
    out, _ = run_hook(
        "stop", {"conversationId": sid_ps, "cwd": str(work)}, state_dir, cwd=work
    )
    assert out == {}, f"cd frontend; npm test should pass stop gate, got {out}"


def test_tiered_verification_requires_real_tests_when_suite_exists(
    tmp_path: Path,
) -> None:
    state_dir = tmp_path / "state"

    # Case A: Workspace WITH a Python test suite -> static check alone is insufficient
    ws_with_tests = tmp_path / "ws_with_tests"
    (ws_with_tests / "tests").mkdir(parents=True)
    (ws_with_tests / "tests" / "test_app.py").write_text(
        "def test_ok(): assert True\n", encoding="utf-8"
    )
    app_py = ws_with_tests / "app.py"

    sid_py = str(uuid.uuid4())
    _edit_code_file(sid_py, app_py, state_dir, ws_with_tests)
    run_hook(
        "post",
        {
            "conversationId": sid_py,
            "cwd": str(ws_with_tests),
            "toolCall": {
                "name": "run_command",
                "args": {"CommandLine": "ruff check ."},
            },
            "output": "All checks passed!",
        },
        state_dir,
        cwd=ws_with_tests,
    )
    out, _ = run_hook(
        "stop",
        {"conversationId": sid_py, "cwd": str(ws_with_tests)},
        state_dir,
        cwd=ws_with_tests,
    )
    assert out.get("decision") == "continue", (
        f"static check alone must not clear gate when tests exist, got {out}"
    )

    # Running real tests clears the gate
    run_hook(
        "post",
        {
            "conversationId": sid_py,
            "cwd": str(ws_with_tests),
            "toolCall": {
                "name": "run_command",
                "args": {"CommandLine": "python -m pytest -q"},
            },
            "output": "1 passed in 0.05s",
        },
        state_dir,
        cwd=ws_with_tests,
    )
    out, _ = run_hook(
        "stop",
        {"conversationId": sid_py, "cwd": str(ws_with_tests)},
        state_dir,
        cwd=ws_with_tests,
    )
    assert out == {}, f"real test run should clear gate, got {out}"

    # Case B: Workspace WITH package.json scripts.test -> tsc --noEmit alone is insufficient
    ws_ts = tmp_path / "ws_ts"
    ws_ts.mkdir()
    (ws_ts / "package.json").write_text(
        json.dumps({"name": "demo", "scripts": {"test": "vitest run"}}),
        encoding="utf-8",
    )
    ts_file = ws_ts / "index.ts"
    sid_ts = str(uuid.uuid4())
    _edit_code_file(sid_ts, ts_file, state_dir, ws_ts)
    run_hook(
        "post",
        {
            "conversationId": sid_ts,
            "cwd": str(ws_ts),
            "toolCall": {
                "name": "run_command",
                "args": {"CommandLine": "tsc --noEmit"},
            },
            "output": "",
        },
        state_dir,
        cwd=ws_ts,
    )
    out, _ = run_hook(
        "stop", {"conversationId": sid_ts, "cwd": str(ws_ts)}, state_dir, cwd=ws_ts
    )
    assert out.get("decision") == "continue", (
        f"tsc --noEmit alone must not clear gate when scripts.test exists, got {out}"
    )

    # Case C: Lightweight workspace WITHOUT any test suite -> static check fallback passes
    ws_no_tests = tmp_path / "ws_no_tests"
    ws_no_tests.mkdir()
    script_py = ws_no_tests / "script.py"
    sid_light = str(uuid.uuid4())
    _edit_code_file(sid_light, script_py, state_dir, ws_no_tests)
    run_hook(
        "post",
        {
            "conversationId": sid_light,
            "cwd": str(ws_no_tests),
            "toolCall": {
                "name": "run_command",
                "args": {"CommandLine": "python -m py_compile script.py"},
            },
            "output": "",
        },
        state_dir,
        cwd=ws_no_tests,
    )
    out, _ = run_hook(
        "stop",
        {"conversationId": sid_light, "cwd": str(ws_no_tests)},
        state_dir,
        cwd=ws_no_tests,
    )
    assert out == {}, (
        f"static check should fall back and pass when no test suite exists, got {out}"
    )


def test_zero_tests_and_nonzero_exit_rejected_as_verification(tmp_path: Path) -> None:
    state_dir = tmp_path / "state"
    work = tmp_path / "work"
    work.mkdir()
    target = work / "app.py"

    zero_cases = [
        (
            "pytest -q",
            "collected 0 items\n\n============================ no tests ran in 0.01s ============================",
        ),
        ("pytest -k nonexistent", "no tests ran in 0.02s"),
        ("npm test", "  0 passing (12ms)\n"),
    ]
    for cmd, output in zero_cases:
        sid = str(uuid.uuid4())
        _edit_code_file(sid, target, state_dir, work)
        run_hook(
            "post",
            {
                "conversationId": sid,
                "cwd": str(work),
                "toolCall": {"name": "run_command", "args": {"CommandLine": cmd}},
                "toolResponse": {"exitCode": 0, "stdout": output},
            },
            state_dir,
            cwd=work,
        )
        out, _ = run_hook(
            "stop", {"conversationId": sid, "cwd": str(work)}, state_dir, cwd=work
        )
        assert out.get("decision") == "continue", (
            f"zero-test output {output!r} must be rejected, got {out}"
        )

    # Non-zero exitCode in toolResponse must be rejected
    sid_nz = str(uuid.uuid4())
    _edit_code_file(sid_nz, target, state_dir, work)
    run_hook(
        "post",
        {
            "conversationId": sid_nz,
            "cwd": str(work),
            "toolCall": {"name": "run_command", "args": {"CommandLine": "pytest -q"}},
            "toolResponse": {"exitCode": 2, "stdout": "ERROR collecting tests"},
        },
        state_dir,
        cwd=work,
    )
    out, _ = run_hook(
        "stop", {"conversationId": sid_nz, "cwd": str(work)}, state_dir, cwd=work
    )
    assert out.get("decision") == "continue", (
        f"non-zero exitCode must be rejected, got {out}"
    )

    # Regression: `10 passing` must NOT trigger `0 passing` false positive
    sid_ok = str(uuid.uuid4())
    _edit_code_file(sid_ok, target, state_dir, work)
    run_hook(
        "post",
        {
            "conversationId": sid_ok,
            "cwd": str(work),
            "toolCall": {"name": "run_command", "args": {"CommandLine": "npm test"}},
            "toolResponse": {"exitCode": 0, "stdout": "  10 passing (45ms)\n"},
        },
        state_dir,
        cwd=work,
    )
    out, _ = run_hook(
        "stop", {"conversationId": sid_ok, "cwd": str(work)}, state_dir, cwd=work
    )
    assert out == {}, f"10 passing must not be rejected as 0 passing, got {out}"


def test_edit_immediately_invalidates_prior_verification(tmp_path: Path) -> None:
    state_dir = tmp_path / "state"
    work = tmp_path / "work"
    work.mkdir()

    # 1. Code edit after passing test invalidates prior verification
    sid_code = str(uuid.uuid4())
    app_py = work / "app.py"
    _edit_code_file(sid_code, app_py, state_dir, work)
    run_hook(
        "post",
        {
            "conversationId": sid_code,
            "cwd": str(work),
            "toolCall": {"name": "run_command", "args": {"CommandLine": "pytest -q"}},
            "output": "1 passed",
        },
        state_dir,
        cwd=work,
    )
    out, _ = run_hook(
        "stop", {"conversationId": sid_code, "cwd": str(work)}, state_dir, cwd=work
    )
    assert out == {}, f"initial verified stop should pass, got {out}"

    # Subsequent edit must immediately invalidate the previous passing test
    run_hook(
        "post",
        {
            "conversationId": sid_code,
            "cwd": str(work),
            "toolCall": {"name": "edit_file", "args": {"Path": str(app_py)}},
        },
        state_dir,
        cwd=work,
    )
    out, _ = run_hook(
        "stop", {"conversationId": sid_code, "cwd": str(work)}, state_dir, cwd=work
    )
    assert out.get("decision") == "continue", (
        f"re-edit after pass must re-block Stop, got {out}"
    )

    # 2. Frontend edit after browser verification invalidates prior verification
    sid_front = str(uuid.uuid4())
    index_html = work / "index.html"
    _edit_code_file(sid_front, index_html, state_dir, work)
    run_hook(
        "post",
        {
            "conversationId": sid_front,
            "cwd": str(work),
            "toolCall": {"name": "mcp__chrome-devtools__evaluate_script", "args": {}},
        },
        state_dir,
        cwd=work,
    )
    out, _ = run_hook(
        "stop", {"conversationId": sid_front, "cwd": str(work)}, state_dir, cwd=work
    )
    assert out == {}, f"initial verified frontend stop should pass, got {out}"

    run_hook(
        "post",
        {
            "conversationId": sid_front,
            "cwd": str(work),
            "toolCall": {"name": "edit_file", "args": {"Path": str(index_html)}},
        },
        state_dir,
        cwd=work,
    )
    out, _ = run_hook(
        "stop", {"conversationId": sid_front, "cwd": str(work)}, state_dir, cwd=work
    )
    assert out.get("decision") == "continue", (
        f"frontend re-edit after pass must re-block Stop, got {out}"
    )


def test_second_stop_unverified_release_persists_audit_and_warns_stderr(
    tmp_path: Path,
) -> None:
    state_dir = tmp_path / "state"
    work = tmp_path / "work"
    work.mkdir()
    app_py = work / "app.py"
    sid = "sess-audit-" + uuid.uuid4().hex[:8]
    _edit_code_file(sid, app_py, state_dir, work)

    # First Stop blocks
    out1, _ = run_hook(
        "stop", {"conversationId": sid, "cwd": str(work)}, state_dir, cwd=work
    )
    assert out1.get("decision") == "continue", f"first Stop must block, got {out1}"

    # Second Stop releases with explicit stderr warning and persisted unverified_release audit
    out2, proc2 = run_hook(
        "stop", {"conversationId": sid, "cwd": str(work)}, state_dir, cwd=work
    )
    assert out2 == {}, f"second Stop for same reason must release, got {out2}"
    stderr_text = proc2.stderr.decode("utf-8", "replace")
    assert (
        "unverified_release" in stderr_text.lower()
        or "released without verification" in stderr_text.lower()
    ), f"stderr must emit prominent unverified release warning, got: {stderr_text!r}"

    # Verify stop-gate.log contains unverified_release audit record
    log_path = state_dir / "stop-gate.log"
    assert log_path.is_file(), "stop-gate.log must exist"
    records = [
        json.loads(line)
        for line in log_path.read_text(encoding="utf-8").splitlines()
        if line.strip()
    ]
    audit_logs = [
        r
        for r in records
        if r.get("sid") == sid
        and (
            r.get("event") == "unverified_release"
            or r.get("unverified_release") is True
        )
    ]
    assert audit_logs, (
        f"stop-gate.log must contain unverified_release record for {sid}, got {records}"
    )
    assert audit_logs[-1].get("reason") == "code"

    # Verify persisted session audit file
    audit_file = state_dir / f"{sid}.unverified_release"
    assert audit_file.is_file(), f"persisted audit file {audit_file} must exist"
    audit_data = json.loads(audit_file.read_text(encoding="utf-8"))
    assert audit_data.get("unverified_release") is True
    assert "code" in (audit_data.get("reasons") or [])


def test_mcp_run_checks_textual_failure_rejected_without_exit_code(
    tmp_path: Path,
) -> None:
    state_dir = tmp_path / "state"
    work = tmp_path / "work"
    work.mkdir()
    target = work / "app.py"

    failing_outputs = [
        "## [FAIL] pytest -q\nAssertionError: boom\n",
        "## [PASS] ruff check .\nChecks: 1/2 passed, 1 failed\n",
    ]
    for text_out in failing_outputs:
        sid = str(uuid.uuid4())
        _edit_code_file(sid, target, state_dir, work)
        run_hook(
            "post",
            {
                "conversationId": sid,
                "cwd": str(work),
                "toolCall": {
                    "name": "mcp_agy-dart_fast_run_checks",
                    "args": {"commands": [{"command": "pytest -q"}]},
                },
                "output": text_out,
            },
            state_dir,
            cwd=work,
        )
        out, _ = run_hook(
            "stop", {"conversationId": sid, "cwd": str(work)}, state_dir, cwd=work
        )
        assert out.get("decision") == "continue", (
            f"textual failure output {text_out!r} without exit_code must be rejected, got {out}"
        )

    # Positive control: all checks passed (0 failed) without exit_code must still pass
    sid_pass = str(uuid.uuid4())
    _edit_code_file(sid_pass, target, state_dir, work)
    run_hook(
        "post",
        {
            "conversationId": sid_pass,
            "cwd": str(work),
            "toolCall": {
                "name": "mcp_agy-dart_fast_run_checks",
                "args": {"commands": [{"command": "pytest -q"}]},
            },
            "output": "## [PASS] pytest -q\nChecks: 2/2 passed, 0 failed\n",
        },
        state_dir,
        cwd=work,
    )
    out_pass, _ = run_hook(
        "stop", {"conversationId": sid_pass, "cwd": str(work)}, state_dir, cwd=work
    )
    assert out_pass == {}, (
        f"passing run_checks output should clear stop gate, got {out_pass}"
    )


def test_docs_under_components_dir_not_treated_as_frontend(tmp_path: Path) -> None:
    """Editing Markdown/JSON docs under a `components/` directory must not trigger frontend verification."""
    state_dir = tmp_path / "state"
    work = tmp_path / "work"
    doc_target = work / "docs" / "harness" / "components" / "hooks-and-gates.md"
    doc_target.parent.mkdir(parents=True, exist_ok=True)
    doc_target.write_text("# Docs\n", encoding="utf-8")

    sid_doc = str(uuid.uuid4())
    run_hook(
        "post",
        {
            "conversationId": sid_doc,
            "cwd": str(work),
            "toolCall": {"name": "edit_file", "args": {"Path": str(doc_target)}},
        },
        state_dir,
        cwd=work,
    )
    out_doc, _ = run_hook(
        "stop", {"conversationId": sid_doc, "cwd": str(work)}, state_dir, cwd=work
    )
    assert out_doc == {}, (
        f"Markdown doc under components/ should not trigger frontend stop gate, got {out_doc}"
    )

    # Positive control: actual TS/JS code under components/ must still trigger frontend verification
    ts_target = work / "src" / "components" / "Button.ts"
    ts_target.parent.mkdir(parents=True, exist_ok=True)
    ts_target.write_text("export const Button = () => null;\n", encoding="utf-8")
    sid_ts = str(uuid.uuid4())
    run_hook(
        "post",
        {
            "conversationId": sid_ts,
            "cwd": str(work),
            "toolCall": {"name": "edit_file", "args": {"Path": str(ts_target)}},
        },
        state_dir,
        cwd=work,
    )
    out_ts, _ = run_hook(
        "stop", {"conversationId": sid_ts, "cwd": str(work)}, state_dir, cwd=work
    )
    assert out_ts.get("decision") == "continue" and "FRONTEND" in out_ts.get(
        "reason", ""
    ), f"TS file under components/ must still trigger frontend stop gate, got {out_ts}"
