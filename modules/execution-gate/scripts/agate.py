#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Antigravity hook adapter for the eng-flow execution gate.

Antigravity speaks:  {"conversationId", "toolCall": {"name", "args"}, ...}
Gate core speaks:    {"session_id", "tool_name", "tool_input", ...}

Thin, non-invasive adapter calling pure decision seams (`evaluate_pre`,
`evaluate_post`, `evaluate_stop`) in gate_core. Standard library only.
Fail-open: any internal error exits 0 with no decision.
"""

from __future__ import annotations

import contextlib
import io
import json
import os
import re
import sys
from pathlib import Path
from typing import Any

HERE = os.path.dirname(os.path.abspath(__file__))
MODULE_ROOT = os.path.dirname(HERE)
PLUGIN_ROOT = os.environ.get("PLUGIN_ROOT") or MODULE_ROOT


def _resolve_gate_home() -> str:
    explicit = os.environ.get("GATE_HOME", "").strip()
    if explicit:
        return explicit
    # 兼容独立插件/测试隔离目录；整合插件 eng-flow 下 PLUGIN_ROOT 无 checks/run.py，精准回落至 MODULE_ROOT
    if os.path.isfile(os.path.join(PLUGIN_ROOT, "checks", "run.py")):
        return PLUGIN_ROOT
    return MODULE_ROOT


def _resolve_data_dir() -> str:
    explicit = (
        os.environ.get("GATE_STATE_DIR", "").strip()
        or os.environ.get("PLUGIN_DATA", "").strip()
    )
    if explicit:
        return explicit
    # 若显式传入隔离的 PLUGIN_ROOT（例如测试目录），遵循 PLUGIN_ROOT/data 约定；
    # 未传 PLUGIN_ROOT 或指向正式安装插件目录时，自动命中 Antigravity 真实持久化数据目录。
    env_plugin_root = os.environ.get("PLUGIN_ROOT", "").strip()
    installed_root = Path.home() / ".gemini" / "config" / "plugins" / "eng-flow"
    is_isolated_plugin = bool(env_plugin_root) and (
        os.path.normcase(os.path.abspath(env_plugin_root))
        != os.path.normcase(os.path.abspath(str(installed_root)))
    )
    if not is_isolated_plugin:
        host_data = Path.home() / ".gemini" / "antigravity" / "plugin_data" / "eng-flow"
        if host_data.is_dir():
            return str(host_data)
    return os.path.join(PLUGIN_ROOT, "data")


GATE_HOME = _resolve_gate_home()
DATA_DIR = _resolve_data_dir()

# gate_core reads these at module load
os.environ.setdefault("GATE_HOME", GATE_HOME)
os.environ.setdefault("GATE_STATE_DIR", DATA_DIR)
os.environ.setdefault("GATE_LOG_DIR", DATA_DIR)

if HERE not in sys.path:
    sys.path.insert(0, HERE)
import gate_core  # noqa: E402

# Antigravity tool name -> gate tool name
TOOL_MAP = {
    "run_command": "PowerShell",
    "view_file": "Read",
    "read_file": "Read",
    "view_file_outline": "Read",
    "view_code_item": "Read",
    "write_to_file": "Write",
    "write_file": "Write",
    "replace_file_content": "Edit",
    "edit_file": "Edit",
    "multi_replace_file_content": "MultiEdit",
    "grep_search": "Grep",
    "list_dir": "Glob",
    "find_by_name": "Glob",
    "mcp_agy-dart_fast_read_slices": "Read",
    "mcp_agy-dart_fast_batch_search": "Grep",
    "mcp_agy-dart_fast_apply_edits": "MultiEdit",
    "mcp_agy-dart_fast_run_checks": "PowerShell",
}

_MCP_WRITE_TOOLS = frozenset({"create_or_update_file", "push_files", "delete_file"})


def _tool(inp: dict[str, Any]) -> tuple[str, dict[str, Any]]:
    call = inp.get("toolCall") or {}
    if not isinstance(call, dict):
        return "", {}
    name = str(call.get("name") or "")
    args = call.get("args")
    return name, (args if isinstance(args, dict) else {})


def _first(args: dict[str, Any], keys: tuple[str, ...]) -> str:
    for key in keys:
        value = args.get(key)
        if value not in (None, ""):
            return str(value)
    return ""


def _is_abs_like(path: str) -> bool:
    s = str(path or "").replace("\\", "/")
    return (
        os.path.isabs(path)
        or s.startswith("/")
        or (len(s) >= 2 and s[0].isalpha() and s[1] == ":")
    )


def _tool_input(name: str, args: dict[str, Any]) -> dict[str, Any]:
    """Normalise Antigravity's PascalCase args into gate's snake_case keys."""
    out: dict[str, Any] = {}

    if name == "call_mcp_tool":
        mcp_tool = str(args.get("ToolName") or args.get("tool_name") or "")
        mcp_args = args.get("Arguments") or args.get("arguments") or {}
        if not isinstance(mcp_args, dict):
            mcp_args = {}
        if mcp_tool == "ctx_execute":
            code = _first(mcp_args, ("code", "file"))
            if code:
                out["command"] = code
        elif mcp_tool in _MCP_WRITE_TOOLS:
            p = _first(mcp_args, ("path", "file_path"))
            if p:
                out["file_path"] = p
            files = mcp_args.get("files")
            if isinstance(files, list):
                paths = [
                    str(item["path"])
                    for item in files
                    if isinstance(item, dict) and item.get("path")
                ]
                if paths:
                    out["file_path"] = paths[0]
                    out["file_paths"] = paths
        return out

    command = _first(args, ("CommandLine", "command", "Command"))
    if command:
        out["command"] = command
    elif name == "mcp_agy-dart_fast_run_checks" and isinstance(
        args.get("commands"), list
    ):
        cmds = [
            str(c.get("command") or "")
            for c in args["commands"]
            if isinstance(c, dict) and c.get("command")
        ]
        if cmds:
            out["command"] = " && ".join(cmds)

    path = _first(
        args, ("Path", "AbsolutePath", "TargetFile", "FilePath", "path", "file_path")
    )
    if path:
        out["file_path"] = path
    elif name == "mcp_agy-dart_fast_apply_edits" and isinstance(
        args.get("edits"), list
    ):
        cwd = str(args.get("cwd") or "")
        paths = []
        for item in args["edits"]:
            if isinstance(item, dict) and item.get("path"):
                p = str(item["path"])
                if cwd and not _is_abs_like(p):
                    p = os.path.join(cwd, p)
                paths.append(p)
        if paths:
            out["file_path"] = paths[0]
            out["file_paths"] = paths
        verify_cmd = str(args.get("verify") or "").strip()
        if verify_cmd:
            out["verify_command"] = verify_cmd
    elif name == "mcp_agy-dart_fast_read_slices":
        cwd = str(args.get("cwd") or "")
        paths = []
        for key in ("outlines", "lineRanges"):
            vals = args.get(key)
            if isinstance(vals, list):
                for v in vals:
                    p = re.sub(r":\d+(?:-\d+)?(?:,\d+(?:-\d+)?)*$", "", str(v).strip())
                    if p:
                        paths.append(
                            os.path.join(cwd, p) if cwd and not _is_abs_like(p) else p
                        )
        if isinstance(args.get("slices"), list):
            for s in args["slices"]:
                if isinstance(s, dict) and s.get("path"):
                    p = str(s["path"]).strip()
                    paths.append(
                        os.path.join(cwd, p) if cwd and not _is_abs_like(p) else p
                    )
        if paths:
            out["file_path"] = paths[0]
            out["file_paths"] = paths

    search_path = _first(args, ("SearchPath", "DirectoryPath", "search_path", "cwd"))
    if search_path:
        out["path"] = search_path
    query = _first(args, ("Query", "Pattern", "pattern"))
    if query:
        out["pattern"] = query
    return out


def _session(inp: dict[str, Any]) -> str:
    return str(inp.get("conversationId") or inp.get("sessionId") or "antigravity")


def _mapped_tool_name(name: str, args: dict[str, Any]) -> str:
    if name == "call_mcp_tool":
        mcp_tool = str(args.get("ToolName") or args.get("tool_name") or "")
        if mcp_tool == "ctx_execute":
            return "PowerShell"
        if mcp_tool in _MCP_WRITE_TOOLS:
            return "Write"
        return name
    if (
        name == "invoke_subagent"
        and str(args.get("TypeName") or "").lower() == "browser"
    ):
        return "BrowserVerify"
    return TOOL_MAP.get(name, name)


def _payload(inp: dict[str, Any], event: str) -> dict[str, Any]:
    name, args = _tool(inp)
    mapped = _mapped_tool_name(name, args)
    ws_paths = inp.get("workspacePaths")
    first_ws = ws_paths[0] if isinstance(ws_paths, list) and ws_paths else ""
    return {
        "session_id": _session(inp),
        "tool_name": mapped,
        "tool_input": _tool_input(name, args),
        "hook_event_name": event,
        "cwd": inp.get("cwd") or first_ws,
    }


def emit(obj: dict[str, Any]) -> None:
    data = json.dumps(obj, ensure_ascii=False).encode("utf-8")
    buffer = getattr(sys.stdout, "buffer", None)
    if buffer is None:
        sys.stdout.write(data.decode("utf-8"))
        sys.stdout.flush()
        return
    buffer.write(data)
    buffer.flush()


def _pass_decision() -> dict[str, str]:
    """Allow explicitly when the gate has no opinion.

    Antigravity's PreToolUse contract requires a ``decision`` key; an empty
    ``{}`` is treated by current builds as a pre-tool denial with an empty
    reason, which masks any later hook in the chain.
    """
    mode = os.environ.get("AGATE_PASS_DECISION", "").strip()
    if mode in ("allow", "ask", "deny", "force_ask"):
        return {"decision": mode}
    return {"decision": "allow"}


def _handle_session(inp: dict[str, Any]) -> dict[str, Any]:
    sid = _session(inp)
    try:
        gate_core.clear_session(sid)
        gate_core.cleanup()
        gate_core.heartbeat(sid)
    except Exception:  # noqa: BLE001  # fail-open
        pass
    return {}


def do_session(inp: dict[str, Any]) -> None:
    emit(_handle_session(inp))


def _handle_pre(inp: dict[str, Any]) -> dict[str, Any]:
    payload = _payload(inp, "PreToolUse")
    try:
        res = gate_core.evaluate_pre(payload)
    except Exception:  # noqa: BLE001  # fail-open
        return _pass_decision()
    if res.get("decision") == "deny":
        return {
            "decision": "deny",
            "reason": res.get("reason") or "execution gate: blocked",
        }
    return _pass_decision()


def do_pre(inp: dict[str, Any]) -> None:
    emit(_handle_pre(inp))


def _raw_response(inp: dict[str, Any]) -> Any:
    for key in (
        "toolResponse",
        "tool_response",
        "response",
        "result",
        "toolOutput",
        "output",
    ):
        val = inp.get(key)
        if val is not None:
            return val
    call = inp.get("toolCall")
    if isinstance(call, dict) and call.get("result") is not None:
        return call.get("result")
    return None


def _extract_output_text(inp: dict[str, Any]) -> str:
    resp = _raw_response(inp)
    if isinstance(resp, dict):
        parts = []
        for k in ("output", "stdout", "stderr", "text", "content", "message"):
            val = resp.get(k)
            if val:
                parts.append(str(val))
        return "\n".join(parts)
    return str(resp or "")


def _extract_failed_exit(inp: dict[str, Any]) -> int:
    """从 PostToolUse 载荷里尽量识别非 0 退出码与驼峰错误标记，防止测试跑红被当成通过。"""
    if inp.get("isError") is True or inp.get("is_error") is True:
        return 1
    top_status = str(inp.get("status") or "").upper()
    if top_status in ("ERROR", "FAILED", "CANCELLED"):
        return 1

    resp = _raw_response(inp)
    if isinstance(resp, dict):
        for k in ("exit_code", "exitCode", "code"):
            if k in resp:
                try:
                    c = int(resp[k])
                    if c != 0:
                        return c
                except (TypeError, ValueError):
                    pass
        if (
            resp.get("is_error") is True
            or resp.get("isError") is True
            or resp.get("failed") is True
            or resp.get("cancelled") is True
            or resp.get("success") is False
            or resp.get("error")
        ):
            return 1
    text = _extract_output_text(inp)
    m = re.search(r"Command exited with code\s+([1-9]\d*)", text)
    if m:
        return int(m.group(1))
    if re.search(r"(?m)^\s*##\s*\[FAIL", text) or re.search(
        r"\bChecks:\s*\d+/\d+\s+passed,\s*[1-9]\d*\s+failed\b", text, re.IGNORECASE
    ):
        return 1
    return 0


def _handle_post(inp: dict[str, Any]) -> dict[str, Any]:
    payload = _payload(inp, "PostToolUse")
    error = inp.get("error") or inp.get("toolError") or ""
    failed_code = _extract_failed_exit(inp)
    out_text = _extract_output_text(inp)[:8192]
    if error or failed_code:
        payload["hook_event_name"] = "PostToolUseFailure"
        payload["tool_response"] = {
            "error": str(error or ("exit_code=%d" % failed_code))[:400],
            "exit_code": failed_code or 1,
            "output": out_text,
        }
        ok = False
    else:
        raw_resp = _raw_response(inp)
        if isinstance(raw_resp, dict):
            resp_obj = dict(raw_resp)
            resp_obj.setdefault("exit_code", 0)
            resp_obj.setdefault("output", out_text)
            payload["tool_response"] = resp_obj
        else:
            payload["tool_response"] = {"exit_code": 0, "output": out_text}
        ok = True
    try:
        res = gate_core.evaluate_post(payload, ok)
    except Exception:  # noqa: BLE001  # fail-open
        return {}
    stderr_text = str(res.get("stderr") or "").strip()
    if stderr_text:
        sys.stderr.write(stderr_text + "\n")
        sys.stderr.flush()
    out = res.get("output")
    return dict(out) if isinstance(out, dict) and out else {}


def do_post(inp: dict[str, Any]) -> None:
    emit(_handle_post(inp))


def _find_open_circuit_sessions() -> list[str]:
    open_sids: list[str] = []
    try:
        names = os.listdir(gate_core.STATE_DIR)
    except OSError:
        return open_sids
    suffix = ".circuit_breaker"
    for name in sorted(names):
        if not name.endswith(suffix):
            continue
        sid = name[: -len(suffix)]
        cb = gate_core.load(sid, "circuit_breaker")
        if cb.get("state") == "CIRCUIT_OPEN":
            open_sids.append(sid)
    return open_sids


def _handle_reset_circuit(
    inp: dict[str, Any], extra_argv: list[str] | None = None
) -> dict[str, Any]:
    cli_sid = ""
    cli_reason = ""
    args = list(extra_argv or [])
    i = 0
    while i < len(args):
        tok = args[i]
        if tok in ("--sid", "--session-id") and i + 1 < len(args):
            cli_sid = args[i + 1]
            i += 2
        elif tok == "--reason" and i + 1 < len(args):
            cli_reason = args[i + 1]
            i += 2
        else:
            i += 1

    has_input_sid = bool(inp.get("conversationId") or inp.get("sessionId"))
    if cli_sid:
        sid = cli_sid
    elif has_input_sid:
        sid = _session(inp)
    else:
        open_sids = _find_open_circuit_sessions()
        sid = open_sids[0] if len(open_sids) == 1 else "antigravity"

    reason = cli_reason or str(inp.get("reason") or "")
    return gate_core.reset_circuit(sid, via="command", reason=reason)


def do_reset_circuit(inp: dict[str, Any], extra_argv: list[str] | None = None) -> None:
    emit(_handle_reset_circuit(inp, extra_argv))


def _handle_stop(inp: dict[str, Any]) -> dict[str, Any]:
    ws_paths = inp.get("workspacePaths")
    first_ws = ws_paths[0] if isinstance(ws_paths, list) and ws_paths else ""
    cwd = inp.get("cwd") or first_ws
    payload = {"session_id": _session(inp), "hook_event_name": "Stop", "cwd": cwd}
    try:
        res = gate_core.evaluate_stop(payload)
    except Exception:  # noqa: BLE001  # fail-open
        return {}
    if res.get("decision") == "block":
        reason = (
            str(res.get("reason") or "").strip()
            or "execution gate: verification is missing"
        )
        return {"decision": "continue", "reason": reason}
    stderr_text = str(res.get("stderr") or "").strip()
    if stderr_text:
        sys.stderr.write("[gate] " + stderr_text + "\n")
        sys.stderr.flush()
    return {}


def do_stop(inp: dict[str, Any]) -> None:
    emit(_handle_stop(inp))


def dispatch_event(
    sub: str,
    inp: dict[str, Any],
    *,
    state_dir: str | Path | None = None,
    cwd: str | Path | None = None,
    extra_env: dict[str, str | None] | None = None,
    extra_argv: list[str] | None = None,
) -> tuple[dict[str, Any], str, int]:
    """In-process hook dispatch seam for fast, isolated testing without subprocess overhead."""
    global PLUGIN_ROOT, GATE_HOME, DATA_DIR

    managed_keys = {
        "GATE_STATE_DIR",
        "GATE_LOG_DIR",
        "GATE_HOME",
        "PLUGIN_ROOT",
        "PLUGIN_DATA",
    }
    if extra_env:
        managed_keys.update(extra_env.keys())

    old_env = {k: os.environ.get(k) for k in managed_keys}
    old_agate = (PLUGIN_ROOT, GATE_HOME, DATA_DIR)
    old_core = (
        gate_core.PLUGIN_ROOT,
        gate_core.GATE_HOME,
        gate_core.STATE_DIR,
        gate_core.LOG_DIR,
    )
    old_cwd = os.getcwd()
    stderr_buf = io.StringIO()

    try:
        if state_dir is not None:
            sd = str(state_dir)
            os.environ["GATE_STATE_DIR"] = sd
            os.environ["GATE_LOG_DIR"] = sd
        if not extra_env or "GATE_HOME" not in extra_env:
            os.environ.pop("GATE_HOME", None)
        if extra_env:
            for k, v in extra_env.items():
                if v is None:
                    os.environ.pop(k, None)
                else:
                    os.environ[k] = v

        PLUGIN_ROOT = os.environ.get("PLUGIN_ROOT") or MODULE_ROOT
        GATE_HOME = _resolve_gate_home()
        DATA_DIR = _resolve_data_dir()
        os.environ.setdefault("GATE_HOME", GATE_HOME)
        os.environ.setdefault("GATE_STATE_DIR", DATA_DIR)
        os.environ.setdefault("GATE_LOG_DIR", DATA_DIR)

        gate_core.PLUGIN_ROOT = os.environ.get("PLUGIN_ROOT") or MODULE_ROOT
        gate_core.GATE_HOME = os.environ.get("GATE_HOME") or gate_core.PLUGIN_ROOT
        gate_core.STATE_DIR = os.environ.get("GATE_STATE_DIR") or DATA_DIR
        gate_core.LOG_DIR = os.environ.get("GATE_LOG_DIR") or gate_core.STATE_DIR

        if cwd is not None:
            os.chdir(str(cwd))

        with contextlib.redirect_stderr(stderr_buf):
            if sub == "session":
                out = _handle_session(inp)
            elif sub == "pre":
                out = _handle_pre(inp)
            elif sub == "post":
                out = _handle_post(inp)
            elif sub == "stop":
                out = _handle_stop(inp)
            elif sub == "reset-circuit":
                out = _handle_reset_circuit(inp, extra_argv)
            else:
                out = {}
        return out, stderr_buf.getvalue(), 0
    finally:
        os.chdir(old_cwd)
        for k, prev in old_env.items():
            if prev is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = prev
        PLUGIN_ROOT, GATE_HOME, DATA_DIR = old_agate
        (
            gate_core.PLUGIN_ROOT,
            gate_core.GATE_HOME,
            gate_core.STATE_DIR,
            gate_core.LOG_DIR,
        ) = old_core


def main(argv: list[str]) -> int:
    sub = argv[1] if len(argv) > 1 else ""
    raw = b""
    if not (sub == "reset-circuit" and len(argv) > 2):
        try:
            if not sys.stdin.isatty():
                raw = sys.stdin.buffer.read()
        except OSError:
            raw = b""
    inp: dict[str, Any] = {}
    if raw.strip():
        try:
            parsed = json.loads(raw.decode("utf-8-sig", "replace"))
            if isinstance(parsed, dict):
                inp = parsed
        except (ValueError, UnicodeDecodeError):
            inp = {}

    if sub == "session":
        do_session(inp)
    elif sub == "pre":
        do_pre(inp)
    elif sub == "post":
        do_post(inp)
    elif sub == "stop":
        do_stop(inp)
    elif sub == "reset-circuit":
        do_reset_circuit(inp, argv[2:])
    else:
        emit({})
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main(sys.argv))
    except SystemExit:
        raise
    except Exception:  # noqa: BLE001
        # fail-open: a broken gate must never block a session
        sys.exit(0)
