#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Execution gate core policy engine and state machine.

Standard library only. Exposes pure decision helpers (`evaluate_pre`,
`evaluate_post`, `evaluate_stop`) alongside CLI subcommands:
session | rules | pre | post | stop | reset-circuit.
Unknown or empty subcommand exits 0 (fail-open).
"""

import base64
import hashlib
import json
import os
import posixpath
import re
import shutil
import sys
import time

HOME = os.path.expanduser("~")
HERE = os.path.dirname(os.path.abspath(__file__))
if HERE not in sys.path:
    sys.path.insert(0, HERE)
import state_store  # noqa: E402

PLUGIN_ROOT = os.environ.get("PLUGIN_ROOT") or os.path.dirname(HERE)
GATE_HOME = os.environ.get("GATE_HOME") or PLUGIN_ROOT
STATE_DIR = os.environ.get("GATE_STATE_DIR") or os.path.join(PLUGIN_ROOT, "data")
LOG_DIR = os.environ.get("GATE_LOG_DIR") or STATE_DIR

GATE_VERSION = "1.3.0"
MAX_LIST = 200
TTL_SECONDS = 7 * 24 * 3600
CLEANUP_INTERVAL = 3600
LOG_MAX_BYTES = 4 * 1024 * 1024
LOG_KEEP = 5
LOG_KEEP_DAYS = 30

ENCODINGS = ("utf-8-sig", "utf-16", "utf-16-le", "utf-16-be", "gbk", "latin-1")

REDACT_PATTERNS = (
    re.compile(r"ghp_[A-Za-z0-9_\-]+"),
    re.compile(r"sk-[A-Za-z0-9_\-]+"),
    re.compile(r"fc-[A-Za-z0-9_\-]+"),
    re.compile(r"Bearer\s+[A-Za-z0-9._\-]+", re.IGNORECASE),
)

READONLY_TOKENS = {
    "echo",
    "printf",
    "cat",
    "type",
    "more",
    "ls",
    "dir",
    "pwd",
    "head",
    "tail",
    "wc",
    "which",
    "where",
    "findstr",
    "grep",
    "rg",
    "sort",
    "uniq",
    "get-content",
    "gc",
    "get-childitem",
    "gci",
    "select-string",
    "sls",
    "test-path",
    "write-host",
    "write-output",
    "resolve-path",
    "get-item",
    "measure-object",
    "select-object",
    "format-table",
    "where-object",
}
INTERPRETERS = {"python", "python3", "pythonw", "py"}
INSTALL_PY_RE = re.compile(r"(?<![\w.])install(?:-auto|-hud)?\.py(?![\w.])")
INSTALL_CMD_RE = re.compile(r"^install[^\\/]*\.(?:cmd|bat)$")
INSTALL_TREE_MARKERS = (
    "antigravity",
    ".gemini",
    "workbuddy",
    ".workbuddy",
    "program files",
)
DEVTOOLS_PREFIXES = (
    "mcp__chrome-devtools__",
    "mcp__chrome_devtools__",
    "mcp__edge-devtools__",
)
DEVTOOLS_VERIFY_PREFIXES = tuple(
    prefix + action
    for prefix in DEVTOOLS_PREFIXES
    for action in ("evaluate_script", "take_screenshot")
)

DENY_REASON = {
    "R1": "禁止运行会改写 Antigravity/WorkBuddy 安装树的 install.py / install-auto.py / install-hud.py。项目内的同名脚本放行；先确认路径。",
    "R2": "禁止运行 Antigravity/WorkBuddy 安装树里的 install*.cmd / install*.bat。项目内的安装脚本放行；先确认路径。",
    "R3": "禁止用 taskkill / Stop-Process 结束 WorkBuddy、Antigravity 或 agy 进程。需要重启时由用户手动关闭。",
    "R4": "禁止对盘根/系统目录/家目录执行 rm -rf。",
    "R5": "禁止 del /S /Q 清盘根。",
    "R6": "禁止 format 格式化盘符。",
    "R7": "禁止 Remove-Item -Recurse -Force 指向盘根/用户目录/家目录。",
    "R7-ENC": "禁止提交无法解码的 PowerShell 编码命令：载荷不可判定即拦截。",
    "PROTECTED_PATH": "禁止向受保护的系统目录或客户端安装目录写入/修改文件。",
    "INV": "改代码前必须先调查目标文件/目录。",
    "CIRCUIT_OPEN": "同一验证命令已连续失败 2 次触发熔断（CIRCUIT_OPEN），禁止盲目继续改代码；请先实证检验底层前提。",
    "SKILL_RELEASE_GATE": "技能发布质量门禁未通过（Fail-Closed），禁止持久化发布。",
    "PROTECT_MAIN": "当前处于受保护主分支（main/master），禁止直接修改代码文件（纯文档改动豁免）。",
}


# ---------------------------------------------------------------- infrastructure
def now_iso():
    return time.strftime("%Y-%m-%dT%H:%M:%S+08:00", time.localtime())


def redact(value):
    text = "" if value is None else str(value)
    for pattern in REDACT_PATTERNS:
        text = pattern.sub("***", text)
    return text


def _rotate(logfile):
    try:
        if os.path.getsize(logfile) <= LOG_MAX_BYTES:
            return
    except OSError:
        return
    base = (
        os.path.basename(logfile)[:-4]
        if logfile.endswith(".log")
        else os.path.basename(logfile)
    )
    stamp = time.strftime("%Y%m%d-%H%M%S")
    dest = os.path.join(os.path.dirname(logfile) or ".", "%s-%s.log" % (base, stamp))
    try:
        if not os.path.exists(dest):
            shutil.copyfile(logfile, dest)
        with open(logfile, "w", encoding="utf-8"):
            pass
    except OSError:
        return
    # prune: keep newest LOG_KEEP, drop anything older than LOG_KEEP_DAYS
    try:
        copies = [
            f
            for f in os.listdir(os.path.dirname(logfile) or ".")
            if f.startswith(base + "-") and f.endswith(".log")
        ]
    except OSError:
        return
    copies.sort(
        key=lambda f: os.path.getmtime(
            os.path.join(os.path.dirname(logfile) or ".", f)
        ),
        reverse=True,
    )
    now = time.time()
    for idx, name in enumerate(copies):
        full = os.path.join(os.path.dirname(logfile) or ".", name)
        try:
            too_old = (now - os.path.getmtime(full)) > LOG_KEEP_DAYS * 24 * 3600
        except OSError:
            continue
        if idx >= LOG_KEEP or too_old:
            try:
                os.remove(full)
            except OSError:
                pass


def log(event, logname="gate.log", **fields):
    try:
        os.makedirs(LOG_DIR, exist_ok=True)
    except OSError:
        return
    path = os.path.join(LOG_DIR, logname)
    _rotate(path)
    record = {"ts": now_iso(), "event": event}
    for key, value in fields.items():
        record[key] = redact(value) if isinstance(value, str) else value
    try:
        with open(path, "a", encoding="utf-8") as handle:
            handle.write(json.dumps(record, ensure_ascii=False) + "\n")
    except OSError:
        pass


def write_json(obj, ascii_only=True):
    payload = json.dumps(obj, ensure_ascii=ascii_only)
    data = payload.encode("ascii") if ascii_only else payload.encode("utf-8")
    try:
        sys.stdout.buffer.write(data)
        sys.stdout.buffer.flush()
    except OSError as exc:  # fail-open, but never silently lose the decision
        try:
            log("emit-fail", error=repr(exc)[:200])
        except OSError:
            pass


def sanitize(sid):
    return re.sub(r"[^a-zA-Z0-9_-]", "_", str(sid))[:40]


def state_path(sid, kind):
    return os.path.join(STATE_DIR, "%s.%s" % (sanitize(sid), kind))


def default_state(kind):
    if kind == "investigated":
        return {"files": [], "roots": [], "globs": [], "at": time.time()}
    if kind == "changed":
        return {"code": [], "front": [], "files": [], "edit_seq": 0, "at": time.time()}
    if kind == "need_verify":
        return {"files": [], "at": time.time()}
    if kind == "circuit_breaker":
        return {
            "state": "CLOSED",
            "counts": {},
            "open_fingerprint": "",
            "open_cmd": "",
            "last_fingerprint": "",
            "opened_at": 0.0,
            "at": time.time(),
        }
    return {}


def load(sid, kind):
    path = state_path(sid, kind)
    return state_store.read_json(
        path,
        lambda: default_state(kind),
        on_corrupt=lambda: log("state-corrupt", sid=sid, kind=kind),
    )


def save(sid, kind, value):
    path = state_path(sid, kind)
    return state_store.atomic_write_json(path, value)


def _update_state(sid, kind, mutator):
    path = state_path(sid, kind)
    return state_store.atomic_update_json(
        path,
        lambda: default_state(kind),
        mutator,
        on_corrupt=lambda: log("state-corrupt", sid=sid, kind=kind),
    )


def cap(items, limit=MAX_LIST):
    seen = []
    for item in reversed(items):
        if item not in seen:
            seen.append(item)
    return list(reversed(seen[:limit]))


def drop_state(sid, kind):
    try:
        os.remove(state_path(sid, kind))
    except OSError:
        pass


def cleanup():
    marker = os.path.join(STATE_DIR, ".cleanup-stamp")
    try:
        if os.path.getmtime(marker) + CLEANUP_INTERVAL > time.time():
            return
    except OSError:
        pass
    removed = 0
    try:
        names = os.listdir(STATE_DIR)
    except OSError:
        names = []
    now = time.time()
    for name in names:
        if name.startswith(".cleanup"):
            continue
        full = os.path.join(STATE_DIR, name)
        try:
            if os.path.isfile(full) and now - os.path.getmtime(full) > TTL_SECONDS:
                os.remove(full)
                removed += 1
        except OSError:
            continue
    try:
        with open(marker, "w", encoding="utf-8") as handle:
            handle.write(str(int(now)))
    except OSError:
        pass
    if removed:
        log("ttl-cleanup", removed=removed)


def clear_session(sid):
    """session 启动时只清本会话前缀的旧状态。"""
    prefix = sanitize(sid) + "."
    try:
        names = os.listdir(STATE_DIR)
    except OSError:
        return
    for name in names:
        if name.startswith(prefix):
            try:
                os.remove(os.path.join(STATE_DIR, name))
            except OSError:
                pass


# ---------------------------------------------------------------- parsing
def parse_input(raw):
    if not raw or not raw.strip():
        return None
    for enc in ENCODINGS:
        try:
            text = raw.decode(enc)
        except (UnicodeDecodeError, LookupError):
            continue
        text = text.replace("\x00", "").strip().lstrip("\ufeff").strip()
        if not text:
            continue
        for candidate in (text, text.replace("\r\n", " ").replace("\n", " ")):
            try:
                value = json.loads(candidate)
                if isinstance(value, dict):
                    return value
            except ValueError:
                pass
    return None


def read_stdin():
    try:
        return sys.stdin.buffer.read()
    except OSError:
        return b""


# ---------------------------------------------------------------- command helpers
def _split_with_ops(cmd):
    """Quote-aware split returning [(segment, trailing_op), ...]."""
    items = []
    buf = []
    quote = None
    i = 0
    length = len(cmd)
    while i < length:
        ch = cmd[i]
        if quote:
            buf.append(ch)
            if ch == "\\" and quote == '"' and i + 1 < length:
                i += 1
                buf.append(cmd[i])
            elif ch == quote:
                quote = None
        else:
            if ch in ("'", '"'):
                quote = ch
                buf.append(ch)
            elif ch == "&" and i + 1 < length and cmd[i + 1] == "&":
                items.append(("".join(buf).strip(), "&&"))
                buf = []
                i += 1
            elif ch == "|" and i + 1 < length and cmd[i + 1] == "|":
                items.append(("".join(buf).strip(), "||"))
                buf = []
                i += 1
            elif ch in (";", "|", "\n"):
                items.append(("".join(buf).strip(), ch))
                buf = []
            else:
                buf.append(ch)
        i += 1
    items.append(("".join(buf).strip(), ""))
    return items


def split_segments(cmd):
    """Quote-aware split on &&, ||, ;, |, newline."""
    return [seg for seg, _op in _split_with_ops(cmd) if seg]


def _verifiable_segments(cmd):
    """Extract command segments whose exit code is not masked by `||`, `;`, or `|`."""
    items = _split_with_ops(cmd)
    if any(op == "||" for _seg, op in items):
        return []
    # Split into `;`/`\n` statements and keep only the final non-empty statement
    statements = []
    current = []
    for seg, op in items:
        if seg:
            current.append((seg, op))
        if op in (";", "\n"):
            if current:
                statements.append(current)
                current = []
    if current:
        statements.append(current)
    if not statements:
        return []
    last_stmt = statements[-1]
    # Within the last statement, exclude any segment piped into another command (`|`)
    valid = []
    skip_next = False
    for seg, op in last_stmt:
        if skip_next:
            skip_next = op == "|"
            continue
        if op == "|":
            skip_next = True
            continue
        valid.append(seg)
    return valid


def strip_env_assign(segment):
    return re.sub(r"^(?:\w+=\S+\s+)+", "", segment).strip()


TOKEN_RE = re.compile(r'"([^"]*)"|\'([^\']*)\'|([^\s"\']+)')


def tokens(segment):
    out = []
    for match in TOKEN_RE.finditer(segment):
        out.append(next(g for g in match.groups() if g is not None))
    return out


def basename(token):
    return token.replace("\\", "/").rstrip("/").split("/")[-1].strip().lower()


def is_interpreter(name):
    if name in INTERPRETERS:
        return True
    return bool(re.fullmatch(r"python[\d.]*\.exe", name))


def segment_readonly(segment):
    stripped = strip_env_assign(segment)
    toks = tokens(stripped)
    if not toks:
        return True
    first = basename(toks[0])
    return first in READONLY_TOKENS


def pure_readonly(cmd):
    segments = [s for s in split_segments(cmd) if s]
    if not segments:
        return True
    return all(segment_readonly(s) for s in segments)


DESTRUCTIVE_TARGET = {"/", "~", "$home", "%userprofile%", "$env:userprofile"}
HOME_ABS = (
    os.path.abspath(os.path.expanduser("~")).replace("\\", "/").rstrip("/").lower()
)
SYSTEM_DIRS = (
    "/etc",
    "/usr",
    "/bin",
    "/sbin",
    "/var",
    "/boot",
    "/system",
    "/library",
    "/applications",
    "/windows",
    "c:/windows",
    "c:\\windows",
)
NESTED_SHELLS = {"bash", "sh", "zsh", "dash", "pwsh", "powershell", "cmd", "wsl"}
NESTED_FLAG_RE = re.compile(r"(?:^|\s)(?:/c|-c|-lc|-cl|-command)(?=\s)", re.IGNORECASE)
NESTED_OPT_RE = re.compile(r"^-[A-Za-z][A-Za-z-]*$|^/[A-Za-z]+$")
BASE64_RE = re.compile(r"^[A-Za-z0-9+/]{16,}={0,2}$")
ENC_DECODE_FAIL = "\x00decode-fail"
MAX_LAYERS = 128


def wrapper_stem(token):
    """包装器规范化：basename → 去 `.exe` → 小写，所有识别共用（AUD-022 结构性修法）。"""
    base = basename(token)
    return base[:-4] if base.endswith(".exe") else base


def _encoded_flag(toks):
    """在已分词的参数里找 -EncodedCommand 或其前缀；仅 PowerShell 家族接受单字母 -e。"""
    base = wrapper_stem(toks[0]) if toks else ""
    is_ps = base in ("powershell", "pwsh")
    min_len = 1 if is_ps else 2
    for token in toks[1:]:
        if token.startswith("-") and not token.startswith("--"):
            name = token[1:].lower()
            if len(name) >= min_len and "encodedcommand".startswith(name):
                return token
    return None


def decode_encoded_payload(body):
    """按 UTF-16LE 优先解码 PowerShell -EncodedCommand 载荷；不可解码返回 None（AUD-016）。"""
    token = body.strip().strip("'\"").strip()
    if not BASE64_RE.match(token):
        return None
    try:
        raw = base64.b64decode(token + "=" * ((-len(token)) % 4), validate=True)
    except ValueError:
        return None
    for codec in ("utf-16-le", "utf-8", "latin-1"):
        try:
            text = raw.decode(codec)
        except (UnicodeDecodeError, LookupError):
            continue
        text = text.replace("\x00", "").strip()
        if text:
            return text
    return None


def _unwrap_outer_quote(body):
    """只剥一层整体包裹的外层引号，保留内层引号。"""
    body = body.strip()
    if body[:1] in ("'", '"'):
        quote_char = body[0]
        if len(body) >= 2 and body[-1] == quote_char:
            return body[1:-1].strip()
        return body[1:].strip()
    if body[-1:] in ("'", '"'):
        return body[:-1].strip()
    return body


def _norm_arg(arg):
    """把路径参数归一为可比较形态：去引号、统一斜杠、折叠 `.`/`..`、小写（AUD-017）。"""
    raw = arg.strip().strip("'\"").strip()
    if raw in ("/", "\\"):
        return "/"
    p = raw.replace("\\", "/")
    if "/" in p or re.match(r"^[A-Za-z]:", p):
        try:
            p = os.path.normpath(p).replace("\\", "/")
        except (OSError, ValueError):
            pass
    return p.rstrip("/").lower()


def _is_root_target(arg):
    norm = _norm_arg(arg)
    if norm.rstrip("/") == HOME_ABS:
        return True
    if norm in DESTRUCTIVE_TARGET:
        return True
    if re.fullmatch(r"[a-z]:/?", norm):
        return True
    for d in SYSTEM_DIRS:
        d_norm = d.replace("\\", "/")
        if norm == d_norm or norm.startswith(d_norm + "/"):
            return True
    return False


def nested_payload(segment, toks):
    """返回嵌套 shell 的内层命令文本；-EncodedCommand 先解码再返回（AUD-016）。"""
    if not toks:
        return None
    if wrapper_stem(toks[0]) not in NESTED_SHELLS:
        return None
    seg = segment.strip()
    enc_flag = _encoded_flag(toks)
    if enc_flag:
        flag_pos = re.search(
            r"(?:^|\s)" + re.escape(enc_flag) + r"(?=\s)", seg, re.IGNORECASE
        )
        body = seg[flag_pos.end() :] if flag_pos else seg.split(enc_flag, 1)[1]
        body = _unwrap_outer_quote(body)
        decoded = decode_encoded_payload(body)
        return decoded or ENC_DECODE_FAIL
    match = NESTED_FLAG_RE.search(seg)
    if match:
        body = seg[match.end() :].strip()
    else:
        head = seg.split(None, 1)
        body = head[1].strip() if len(head) > 1 else ""
        # 无 -c 时跳过包装器自身的选项（-l/-x/--login 等）
        while body:
            parts = body.split(None, 1)
            if not NESTED_OPT_RE.match(parts[0]):
                break
            body = parts[1].strip() if len(parts) > 1 else ""
    return _unwrap_outer_quote(body) or None


def _segment_rule(stripped, toks, bases, lower):
    """对单个已归一命令段执行 R1–R7，返回命中规则编号或空串。"""
    # R1: interpreter + install*.py (token path, then raw-text fallback)
    has_interp = any(is_interpreter(b) for b in bases)
    if not has_interp:
        has_interp = bool(
            re.search(
                r"(?:^|[\s\"'/(\\])(python|python3|pythonw|py|python[\d.]*\.exe)(?=[\s\"')\]]|$)",
                lower,
            )
        )
    if has_interp and INSTALL_PY_RE.search(lower):
        if any(marker in lower for marker in INSTALL_TREE_MARKERS):
            return "R1"

    # R2: install*.cmd / install*.bat, only inside the client installation tree
    for b in bases:
        if INSTALL_CMD_RE.match(b):
            if any(marker in lower for marker in INSTALL_TREE_MARKERS):
                return "R2"

    if ("taskkill" in bases or "stop-process" in bases) and (
        "workbuddy" in lower
        or "antigravity" in lower
        or "agy.exe" in lower
        or re.search(r"(?:^|\s)agy(?:\s|$)", lower)
    ):
        return "R3"

    # R4: rm -rf <root>（选项大小写与长短选项等价，AUD-021）
    if "rm" in bases:
        opts = [t.lower() for t in toks[1:] if t.startswith("-")]
        short = "".join(o[1:] for o in opts if not o.startswith("--"))
        joined = " ".join(opts)
        recursive = "r" in short or "--recursive" in joined
        force = "f" in short or "--force" in joined
        if recursive and force:
            args = [t for t in toks[1:] if not t.startswith("-")]
            for arg in args:
                if _is_root_target(arg):
                    return "R4"

    # R5: del /S /Q <drive>:\
    if "del" in bases and re.search(r"/s", lower) and re.search(r"/q", lower):
        if re.search(r"\b[a-z]:\\?(\s|$)", lower):
            return "R5"

    # R6: format <drive>:
    if "format" in bases and re.search(r"^format\s+[a-z]:", lower):
        return "R6"

    # R7: Remove-Item -Recurse -Force <root>（参数统一走 _norm_arg，AUD-017）
    if "remove-item" in bases or "ri" in bases or "rm" in bases:
        if re.search(r"-recurse", lower) and re.search(r"-force", lower):
            args = [t for t in toks[1:] if not t.startswith("-")]
            for arg in args:
                norm = _norm_arg(arg)
                if (
                    _is_root_target(arg)
                    or norm.startswith("$env:userprofile")
                    or norm.startswith("%userprofile%")
                ):
                    return "R7"
    return ""


def danger(cmd, _depth=0):
    """工作队列展开嵌套 shell：不设固定层数上限，用去重 + 层预算防回环（AUD-023）。"""
    queue = [cmd]
    seen = set()
    for _ in range(MAX_LAYERS):
        if not queue:
            return ""
        text = queue.pop(0)
        key = re.sub(r"\s+", " ", text.strip().lower())
        if not key or key in seen:
            continue
        seen.add(key)
        for segment in split_segments(text):
            stripped = strip_env_assign(segment)
            if not stripped:
                continue
            toks = tokens(stripped)
            rule = _segment_rule(
                stripped, toks, [basename(t) for t in toks], stripped.lower()
            )
            if rule:
                return rule
            inner = nested_payload(stripped, toks)
            if inner == ENC_DECODE_FAIL:
                return "R7-ENC"
            if inner:
                queue.append(inner)
    return "R7-ENC"


REAL_TEST_FIRST = {
    "pytest",
    "py.test",
    "vitest",
    "jest",
    "playwright",
    "mocha",
    "ava",
    "tap",
    "phpunit",
    "rspec",
    "ctest",
    "nosetests",
}
STATIC_CHECK_FIRST = {
    "py_compile",
    "tsc",
    "eslint",
    "ruff",
    "mypy",
    "flake8",
    "biome",
    "pyright",
    "pylint",
    "bandit",
}
TEST_FIRST = REAL_TEST_FIRST | STATIC_CHECK_FIRST | {"mvn", "gradle"}
REAL_TEST_SUB = {
    ("yarn", "test"),
    ("pnpm", "test"),
    ("bun", "test"),
    ("go", "test"),
    ("cargo", "test"),
    ("dotnet", "test"),
    ("mvn", "test"),
    ("gradle", "test"),
    ("npx", "vitest"),
    ("npx", "jest"),
    ("npx", "playwright"),
    ("npx", "mocha"),
}
STATIC_CHECK_SUB = {
    ("go", "build"),
    ("go", "vet"),
    ("cargo", "check"),
    ("dotnet", "build"),
    ("php", "-l"),
    ("ruby", "-c"),
    ("npx", "tsc"),
    ("npx", "eslint"),
    ("npx", "biome"),
}
TEST_SUB = REAL_TEST_SUB | STATIC_CHECK_SUB | {("uv", "run"), ("poetry", "run")}
CDP_FIRST = {"curl", "curl.exe", "invoke-webrequest", "iwr", "invoke-restmethod", "irm"}
CDP_HOSTS = ("127.0.0.1:9333", "localhost:9333")


def first_segment_tokens(cmd):
    segments = [s for s in split_segments(cmd) if s]
    if not segments:
        return []
    return tokens(strip_env_assign(segments[0]))


def _segment_verify_tier(segment):
    """Return 'test', 'static_check', or '' for a single command segment."""
    toks = tokens(strip_env_assign(segment))
    if not toks:
        return ""
    bases = [wrapper_stem(t) for t in toks]
    first = bases[0]
    if first in REAL_TEST_FIRST:
        return "test"
    if first in STATIC_CHECK_FIRST:
        return "static_check"
    if first == "npm":
        # AUD-019：只有 npm test / npm run test[:*] 才算验证；任意 npm run <script> 不算
        if len(bases) < 2:
            return ""
        if bases[1] == "test":
            return "test"
        if bases[1] == "run" and len(bases) >= 3:
            script = bases[2]
            if (
                script == "test"
                or script.startswith("test:")
                or script.startswith("test-")
            ):
                return "test"
        return ""
    if first in ("uv", "poetry") and len(bases) >= 3 and bases[1] == "run":
        return _segment_verify_tier(" ".join(toks[2:]))
    if is_interpreter(basename(toks[0])):
        if len(bases) >= 3 and bases[1] == "-m":
            if bases[2] in ("pytest", "unittest"):
                return "test"
            if bases[2] in ("py_compile", "mypy", "ruff", "flake8", "pyright"):
                return "static_check"
        for tok in toks[1:]:
            low = tok.replace("\\", "/").lower()
            if re.search(r"(?:^|/)test_[^/]*\.py$", low) or re.search(
                r"[^/]*_test\.py$", low
            ):
                return "test"
        return ""
    if first in ("pwsh", "powershell"):
        if any(
            re.search(r"test.*\.ps1$", t.replace("\\", "/").lower()) for t in toks[1:]
        ):
            return "test"
        return ""
    if first == "node":
        if "--test" in toks[1:]:
            return "test"
        if any(
            re.search(r"test.*\.(?:js|mjs|cjs|ts)$", t.replace("\\", "/").lower())
            for t in toks[1:]
        ):
            return "test"
        return ""
    if len(bases) > 1:
        pair = (first, bases[1])
        if pair in REAL_TEST_SUB:
            return "test"
        if pair in STATIC_CHECK_SUB:
            return "static_check"
    return ""


def verify_tier(cmd):
    """Classify a verification command into 'test', 'static_check', or ''."""
    best = ""
    for seg in _verifiable_segments(cmd):
        tier = _segment_verify_tier(seg)
        if tier == "test":
            return "test"
        if tier == "static_check":
            best = "static_check"
    return best


def test_cmd(cmd):
    return bool(verify_tier(cmd))


def verify_command_fingerprint(cmd):
    """Normalize a verification command into (fingerprint, normalized_cmd)."""
    norm_segs = []
    for seg in _verifiable_segments(cmd):
        if not _segment_verify_tier(seg):
            continue
        toks = tokens(strip_env_assign(seg))
        if not toks:
            continue
        norm_toks = [t.replace("\\", "/").strip().lower() for t in toks if t.strip()]
        if norm_toks:
            norm_segs.append(" ".join(norm_toks))
    if not norm_segs:
        return "", ""
    norm_cmd = " && ".join(norm_segs)
    fp = hashlib.sha256(norm_cmd.encode("utf-8")).hexdigest()[:16]
    return fp, norm_cmd


def _parse_bool_env(name):
    raw = os.environ.get(name)
    if raw is None:
        return None
    val = raw.strip().lower()
    if val in ("1", "true", "yes", "on"):
        return True
    if val in ("0", "false", "no", "off"):
        return False
    return None


def reset_circuit(sid, via="command", reason=""):
    """Reset consecutive failure counts and close circuit breaker with audit trail."""
    prev = load(sid, "circuit_breaker")
    prev_state = str(prev.get("state") or "CLOSED")
    prev_fp = str(prev.get("open_fingerprint") or prev.get("last_fingerprint") or "")
    prev_cmd = str(prev.get("open_cmd") or "")
    counts = prev.get("counts") if isinstance(prev.get("counts"), dict) else {}
    prev_failures = int(counts.get(prev_fp, 0)) if prev_fp else 0

    save(sid, "circuit_breaker", default_state("circuit_breaker"))
    entry = {
        "ts": now_iso(),
        "sid": sid,
        "via": via,
        "reason": str(reason or "")[:200],
        "prev_state": prev_state,
        "prev_fingerprint": prev_fp,
        "prev_cmd": prev_cmd[:200],
        "prev_failures": prev_failures,
    }
    audit = load(sid, "circuit_reset_audit")
    records = list(audit.get("records") or []) if isinstance(audit, dict) else []
    records.append(entry)
    save(sid, "circuit_reset_audit", {"sid": sid, "records": records[-MAX_LIST:]})
    log(
        "circuit-reset",
        sid=sid,
        via=via,
        reason=entry["reason"],
        prev_state=prev_state,
        prev_fingerprint=prev_fp,
        prev_failures=prev_failures,
    )
    return {"reset": True, "session_id": sid, "audit": entry}


def update_circuit_breaker(sid, cmd, passed):
    """Update per-fingerprint consecutive failure count; return high-priority alert on CIRCUIT_OPEN."""
    fp, norm_cmd = verify_command_fingerprint(cmd)
    if not fp:
        return None
    alert_holder: list[dict] = []

    def _mutate(cb):
        if not isinstance(cb.get("counts"), dict):
            cb["counts"] = {}
        counts = cb["counts"]
        if passed:
            counts[fp] = 0
            cb["last_fingerprint"] = fp
            if cb.get("state") == "CIRCUIT_OPEN" and cb.get("open_fingerprint") == fp:
                cb["state"] = "CLOSED"
                cb["open_fingerprint"] = ""
                cb["open_cmd"] = ""
                log("circuit-closed", sid=sid, fingerprint=fp, reason="verify_passed")
            cb["at"] = time.time()
            return cb

        count = int(counts.get(fp, 0)) + 1
        counts[fp] = count
        cb["last_fingerprint"] = fp
        cb["at"] = time.time()
        if count >= 2:
            cb["state"] = "CIRCUIT_OPEN"
            cb["open_fingerprint"] = fp
            cb["open_cmd"] = norm_cmd
            cb["opened_at"] = time.time()
            log(
                "circuit-open",
                sid=sid,
                fingerprint=fp,
                cmd=norm_cmd[:200],
                failures=count,
            )
            msg = (
                "[CIRCUIT_OPEN] 验证命令连续失败 %d 次（%s），已触发硬熔断："
                "解除前禁止继续修改代码文件。请先使用只读诊断命令实证检验底层前提，"
                "待原失败验证命令跑绿，或经确认后显式重置（GATE_CIRCUIT_RESET=1 或 agate.py reset-circuit）。"
                % (count, norm_cmd[:160])
            )
            alert_holder.append(
                {
                    "circuitState": "CIRCUIT_OPEN",
                    "rule": "CIRCUIT_OPEN",
                    "fingerprint": fp,
                    "failures": count,
                    "command": norm_cmd[:200],
                    "systemMessage": msg,
                }
            )
        return cb

    _update_state(sid, "circuit_breaker", _mutate)
    return alert_holder[0] if alert_holder else None


def circuit_blocks_edit(sid):
    """Return (cmd, failures) if circuit breaker blocks code edits; handle explicit env reset."""
    if _parse_bool_env("GATE_CIRCUIT_RESET") is True:
        reset_circuit(sid, via="env", reason="GATE_CIRCUIT_RESET")
        return None
    cb = load(sid, "circuit_breaker")
    if cb.get("state") != "CIRCUIT_OPEN":
        return None
    open_fp = str(cb.get("open_fingerprint") or "")
    if not open_fp:
        return None
    counts = cb.get("counts") if isinstance(cb.get("counts"), dict) else {}
    failures = int(counts.get(open_fp, 2))
    return (str(cb.get("open_cmd") or open_fp), failures)


SKILL_PUBLISH_SCRIPTS = {"install_plugin.py", "package_skill.py"}
_SKILL_ASSET_SKIP_DIRS = {
    "__pycache__",
    ".git",
    ".pytest_cache",
    ".mypy_cache",
    ".ruff_cache",
}
_SKILL_ASSET_SKIP_SUFFIXES = (".pyc", ".pyo")
_SKILL_ASSET_SKIP_NAMES = {".DS_Store"}


def _sha256_file_bytes(path):
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        while True:
            chunk = fh.read(65536)
            if not chunk:
                break
            h.update(chunk)
    return h.hexdigest()


def _collect_plugin_skill_hashes(root_dir):
    """Collect relative POSIX path -> SHA-256 for modules/*/skills/** under root_dir."""
    if not root_dir or not os.path.isfile(os.path.join(root_dir, "plugin.json")):
        return None
    modules_dir = os.path.join(root_dir, "modules")
    if not os.path.isdir(modules_dir):
        return None
    hashes = {}
    try:
        for mod_name in sorted(os.listdir(modules_dir)):
            skills_dir = os.path.join(modules_dir, mod_name, "skills")
            if not os.path.isdir(skills_dir):
                continue
            for dirpath, dirnames, filenames in os.walk(skills_dir):
                dirnames[:] = sorted(
                    d for d in dirnames if d not in _SKILL_ASSET_SKIP_DIRS
                )
                for fname in sorted(filenames):
                    if fname in _SKILL_ASSET_SKIP_NAMES or fname.lower().endswith(
                        _SKILL_ASSET_SKIP_SUFFIXES
                    ):
                        continue
                    fpath = os.path.join(dirpath, fname)
                    rel = os.path.relpath(fpath, root_dir).replace("\\", "/")
                    hashes[rel] = _sha256_file_bytes(fpath)
    except OSError:
        return None
    return hashes if hashes else None


def _parse_install_plugin_options(toks):
    """Strict allowlist parser for install_plugin.py CLI args; fail-closed on ambiguity."""
    script_idx = -1
    for idx, tok in enumerate(toks):
        if basename(tok) == "install_plugin.py":
            script_idx = idx
            break
    if script_idx < 0:
        return None
    opts = {"install": False, "source": None, "target": None}
    i = script_idx + 1
    while i < len(toks):
        tok = toks[i]
        low = tok.lower()
        if low == "--install":
            opts["install"] = True
            i += 1
        elif low in ("--verify", "--json"):
            i += 1
        elif low in ("--source", "--target"):
            key = low[2:]
            if opts[key] is not None or i + 1 >= len(toks):
                return None
            val = toks[i + 1]
            if not val or _has_unresolved_shell_var(val):
                return None
            opts[key] = val
            i += 2
        elif low.startswith("--source=") or low.startswith("--target="):
            key = "source" if low.startswith("--source=") else "target"
            val = tok.split("=", 1)[1]
            if opts[key] is not None or not val or _has_unresolved_shell_var(val):
                return None
            opts[key] = val
            i += 1
        else:
            # Fail-closed on unknown flags, argparse abbreviations (--s/--t), or positional args.
            return None
    return opts if opts["install"] else None


def _has_unresolved_shell_var(val):
    return any(ch in val for ch in ("$", "%", "`"))


def _extract_leading_cd_target(segment):
    """If segment is a pure `cd <dir>` / `Set-Location <dir>`, return target dir else None."""
    toks = tokens(segment)
    if len(toks) < 2 or nested_payload(segment, toks):
        return None
    head = basename(toks[0])
    if head not in ("cd", "set-location", "sl", "chdir"):
        return None
    args = [t for t in toks[1:] if not t.startswith("-")]
    if len(args) != 1:
        return None
    return args[0]


def install_plugin_has_no_skill_drift(cmd, cwd=""):
    """Return True only when cmd is a single-segment (or `cd <dir> &&`) install_plugin.py --install with 0 skill byte drift."""
    if not cmd or pure_readonly(cmd):
        return False
    segments = [strip_env_assign(s) for s in split_segments(cmd)]
    segments = [s for s in segments if s]
    effective_cwd = cwd
    if len(segments) == 2:
        cd_target = _extract_leading_cd_target(segments[0])
        if not cd_target:
            return False
        effective_cwd = _resolve_fs_path(cd_target, cwd=cwd)
        stripped = segments[1]
    elif len(segments) == 1:
        stripped = segments[0]
    else:
        return False
    toks = tokens(stripped)
    if not toks or nested_payload(stripped, toks):
        return False
    opts = _parse_install_plugin_options(toks)
    if opts is None:
        return False

    if opts["source"] is not None:
        src_dir = _resolve_fs_path(opts["source"], cwd=effective_cwd)
    else:
        src_dir = ""
        for tok in toks:
            if basename(tok) == "install_plugin.py":
                script_fs = _resolve_fs_path(tok, cwd=effective_cwd)
                if script_fs and os.path.isfile(script_fs):
                    src_dir = os.path.dirname(os.path.dirname(script_fs))
                break
        if not src_dir:
            src_dir = _resolve_fs_path(effective_cwd) if effective_cwd else os.getcwd()

    if opts["target"] is not None:
        dst_dir = _resolve_fs_path(opts["target"], cwd=effective_cwd)
    else:
        home = os.path.expanduser("~")
        if not home or home == "~":
            return False
        dst_dir = os.path.join(home, ".gemini", "config", "plugins", "eng-flow")

    src_skills = _collect_plugin_skill_hashes(src_dir)
    dst_skills = _collect_plugin_skill_hashes(dst_dir)
    return bool(src_skills and dst_skills and src_skills == dst_skills)


def is_skill_publish_command(cmd):
    """Detect skill release/persistence CLI invocations (including nested shells)."""
    if not cmd or pure_readonly(cmd):
        return False
    queue = [cmd]
    seen = set()
    for _ in range(MAX_LAYERS):
        if not queue:
            return False
        text = queue.pop(0)
        key = re.sub(r"\s+", " ", text.strip().lower())
        if not key or key in seen:
            continue
        seen.add(key)
        for segment in split_segments(text):
            stripped = strip_env_assign(segment)
            if not stripped:
                continue
            toks = tokens(stripped)
            bases = [basename(t) for t in toks]
            lower_toks = [t.lower() for t in toks]
            if "install_plugin.py" in bases and "--install" in lower_toks:
                return True
            if "package_skill.py" in bases and (
                "--publish" in lower_toks or "--install" in lower_toks
            ):
                return True
            inner = nested_payload(stripped, toks)
            if inner and inner != ENC_DECODE_FAIL:
                queue.append(inner)
    return False


def skill_publish_dirs():
    """Return normalized protected skill publication target directories."""
    candidates = []
    home = os.path.expanduser("~")
    if home and home != "~":
        candidates.append(os.path.join(home, ".gemini", "config", "skills"))
        candidates.append(os.path.join(home, ".gemini", "config", "plugins"))
    extra = os.environ.get("GATE_SKILL_PUBLISH_DIRS", "").strip()
    if extra:
        for item in extra.split(os.pathsep):
            if item.strip():
                candidates.append(item.strip())
    result = []
    seen = set()
    for raw in candidates:
        norm = normalize_guard_path(raw)
        if norm and norm != "/" and norm not in seen:
            seen.add(norm)
            result.append(norm)
    return result


def is_skill_publish_path(path, cwd=""):
    norm = normalize_guard_path(path, cwd=cwd)
    if not norm:
        return False
    home = os.path.expanduser("~")
    plugins_root = (
        normalize_guard_path(os.path.join(home, ".gemini", "config", "plugins"))
        if home and home != "~"
        else ""
    )
    eng_flow_root = (
        normalize_guard_path(
            os.path.join(home, ".gemini", "config", "plugins", "eng-flow")
        )
        if home and home != "~"
        else ""
    )
    for prefix in skill_publish_dirs():
        if not is_path_within(norm, prefix):
            continue
        if plugins_root and prefix == plugins_root:
            # 仅拦截插件中的技能资产或 eng-flow 插件自身，避免误拦其他插件的非技能配置
            low = norm.lower()
            if (
                "/skills/" in low
                or low.endswith("/skills")
                or (eng_flow_root and is_path_within(norm, eng_flow_root))
            ):
                return True
            continue
        return True
    return False


def _locate_skill_quality_report(cwd=""):
    env_path = os.environ.get("GATE_SKILL_QUALITY_REPORT", "").strip()
    if env_path:
        return _resolve_fs_path(env_path, cwd=cwd)
    base = _resolve_fs_path(cwd) if cwd else os.getcwd()
    candidates = [
        os.path.join(base, "quality_gates_report.json"),
        os.path.join(
            base, ".scratch", "skill-engineering", "quality_gates_report.json"
        ),
        os.path.join(base, "reports", "quality_gates_report.json"),
    ]
    for cand in candidates:
        if os.path.isfile(cand):
            return cand
    return candidates[0]


def validate_skill_quality_report(cwd=""):
    """Fail-Closed validation of quality_gates_report.json for skill release persistence."""
    report_path = _locate_skill_quality_report(cwd=cwd)
    if not report_path or not os.path.isfile(report_path):
        return (
            False,
            "技能发布拦截：质量门禁报告不存在（%s）。请先运行质量门禁评估并通过全部闸门。（规则 SKILL_RELEASE_GATE）"
            % (report_path or "quality_gates_report.json"),
        )
    try:
        with open(report_path, "r", encoding="utf-8") as fh:
            data = json.load(fh)
    except (OSError, ValueError) as exc:
        return (
            False,
            "技能发布拦截：质量门禁报告 JSON 非法或无法读取（%s: %s）。（规则 SKILL_RELEASE_GATE）"
            % (report_path, str(exc)[:120]),
        )
    if not isinstance(data, dict):
        return (
            False,
            "技能发布拦截：质量门禁报告 JSON 顶层必须是对象（%s）。（规则 SKILL_RELEASE_GATE）"
            % report_path,
        )

    required = (
        "policy_source",
        "status",
        "can_persist",
        "gates",
        "failed_gates",
        "blocked_reasons",
    )
    missing = [k for k in required if k not in data]
    if missing:
        return (
            False,
            "技能发布拦截：质量门禁报告缺少必填字段 %s（%s）。（规则 SKILL_RELEASE_GATE）"
            % (", ".join(missing), report_path),
        )

    if (
        not isinstance(data.get("policy_source"), str)
        or not data["policy_source"].strip()
    ):
        return (
            False,
            "技能发布拦截：质量门禁报告 policy_source 非法（%s）。（规则 SKILL_RELEASE_GATE）"
            % report_path,
        )
    gates = data.get("gates")
    raw_failed = data.get("failed_gates")
    raw_blocked = data.get("blocked_reasons")
    if (
        not isinstance(gates, dict)
        or not isinstance(raw_failed, list)
        or not isinstance(raw_blocked, list)
    ):
        return (
            False,
            "技能发布拦截：质量门禁报告 gates/failed_gates/blocked_reasons 字段类型非法（%s）。（规则 SKILL_RELEASE_GATE）"
            % report_path,
        )

    failed_gates = []
    for item in raw_failed:
        s = str(item).strip()
        if s and s not in failed_gates:
            failed_gates.append(s)
    for gname, gval in gates.items():
        if isinstance(gval, dict) and (
            gval.get("passed") is False
            or str(gval.get("status") or "").upper() in ("FAIL", "BLOCKED")
        ):
            gkey = str(gname).strip()
            if gkey and gkey not in failed_gates:
                failed_gates.append(gkey)
    blocked_reasons = [str(x).strip() for x in raw_blocked if str(x).strip()]

    status = data.get("status")
    can_persist = data.get("can_persist")
    if status != "PASS" or can_persist is not True or failed_gates or blocked_reasons:
        parts = [
            "status=%r" % (status,),
            "can_persist=%r" % (can_persist,),
        ]
        if failed_gates:
            parts.append("failed_gates=[%s]" % ", ".join(failed_gates))
        if blocked_reasons:
            parts.append("blocked_reasons=[%s]" % ", ".join(blocked_reasons))
        return (
            False,
            "技能发布拦截：质量门禁未通过（%s；报告：%s）。（规则 SKILL_RELEASE_GATE）"
            % ("; ".join(parts), report_path),
        )
    return True, ""


def is_main_protection_enabled(cwd="", target_path=""):
    """Check whether optional main/master branch code protection is enabled."""
    env_flag = _parse_bool_env("GATE_PROTECT_MAIN")
    if env_flag is not None:
        return env_flag
    start = ""
    if target_path:
        parent = os.path.dirname(target_path)
        start = parent if os.path.exists(parent) else cwd
    else:
        start = cwd
    git_root = _find_git_root(start)
    if not git_root:
        return False
    cfg_path = os.path.join(git_root, ".gate-config.json")
    if not os.path.isfile(cfg_path):
        return False
    try:
        with open(cfg_path, "r", encoding="utf-8") as fh:
            cfg = json.load(fh)
        return isinstance(cfg, dict) and cfg.get("protect_main") is True
    except (OSError, ValueError):
        log("gate-config-corrupt", path=cfg_path)
        return False


def current_git_branch(start):
    """Read current git branch name from .git/HEAD without spawning git subprocesses."""
    git_root = _find_git_root(start)
    if not git_root:
        return ""
    dot_git = os.path.join(git_root, ".git")
    head_file = ""
    if os.path.isdir(dot_git):
        head_file = os.path.join(dot_git, "HEAD")
    elif os.path.isfile(dot_git):
        try:
            with open(dot_git, "r", encoding="utf-8", errors="ignore") as fh:
                first_line = fh.readline().strip()
            m = re.match(r"^gitdir:\s*(.+)$", first_line, re.IGNORECASE)
            if m:
                gitdir = m.group(1).strip()
                if not os.path.isabs(gitdir):
                    gitdir = os.path.normpath(os.path.join(git_root, gitdir))
                head_file = os.path.join(gitdir, "HEAD")
        except OSError:
            return ""
    if not head_file or not os.path.isfile(head_file):
        return ""
    try:
        with open(head_file, "r", encoding="utf-8", errors="ignore") as fh:
            line = fh.readline().strip()
    except OSError:
        return ""
    if line.lower().startswith("ref:"):
        ref = line.split(":", 1)[1].strip()
        if ref.startswith("refs/heads/"):
            return ref[len("refs/heads/") :]
    return ""


_TEST_DIR_NAMES = {"tests", "test", "__tests__", "spec"}
_TEST_FILE_RE = re.compile(
    r"^(?:test_.*\.py|.*_test\.(?:py|go)|.*\.(?:test|spec)\.(?:[cm]?js|jsx|[cm]?ts|tsx))$",
    re.IGNORECASE,
)
_TEST_CONFIG_RE = re.compile(
    r"^(?:pytest\.ini|(?:vitest|jest|playwright)\.config\.[A-Za-z0-9]+)$",
    re.IGNORECASE,
)
_SKIP_SCAN_DIRS = {
    ".git",
    "node_modules",
    ".venv",
    "venv",
    "__pycache__",
    "dist",
    "build",
    ".pytest_cache",
}


def _dir_has_tests(root):
    try:
        entries = list(os.scandir(root))
    except OSError:
        return False
    for entry in entries:
        name = entry.name
        low = name.lower()
        try:
            is_dir = entry.is_dir(follow_symlinks=False)
        except OSError:
            continue
        if is_dir:
            if low in _TEST_DIR_NAMES:
                try:
                    if any(os.scandir(entry.path)):
                        return True
                except OSError:
                    pass
            continue
        if _TEST_FILE_RE.match(name) or _TEST_CONFIG_RE.match(name):
            return True
        if low == "package.json":
            try:
                with open(entry.path, "r", encoding="utf-8") as fh:
                    pkg = json.load(fh)
                script = str((pkg.get("scripts") or {}).get("test") or "").strip()
                if script and "no test specified" not in script.lower():
                    return True
            except (OSError, ValueError, TypeError, AttributeError):
                pass
        elif low == "pyproject.toml":
            try:
                with open(entry.path, "r", encoding="utf-8", errors="ignore") as fh:
                    if "[tool.pytest" in fh.read(32768):
                        return True
            except OSError:
                pass
    return False


def workspace_has_tests(cwd, changed_files=None):
    """Detect whether the active workspace has a real test suite (root + 1st-level subdirs)."""
    roots = []
    if cwd and os.path.isdir(str(cwd)):
        roots.append(os.path.abspath(str(cwd)))
    elif changed_files:
        for f in changed_files:
            parent = os.path.dirname(os.path.abspath(str(f)))
            if os.path.isdir(parent) and parent not in roots:
                roots.append(parent)
    for root in roots:
        if _dir_has_tests(root):
            return True
        try:
            for entry in os.scandir(root):
                if entry.name.lower() in _SKIP_SCAN_DIRS:
                    continue
                try:
                    if entry.is_dir(follow_symlinks=False) and _dir_has_tests(
                        entry.path
                    ):
                        return True
                except OSError:
                    continue
        except OSError:
            continue
    return False


def cdp_request(cmd):
    toks = first_segment_tokens(cmd)
    if not toks:
        return False
    first = basename(toks[0])
    if first not in CDP_FIRST:
        return False
    joined = " ".join(toks).lower()
    return any(host in joined for host in CDP_HOSTS)


FRONT_EXT = (
    ".html",
    ".htm",
    ".css",
    ".scss",
    ".less",
    ".sass",
    ".jsx",
    ".tsx",
    ".vue",
    ".svelte",
    ".astro",
)
FRONT_DIRS = ("/ui/", "/renderer/", "/frontend/", "/public/", "/components/", "/pages/")
CODE_EXT = (
    ".js",
    ".mjs",
    ".cjs",
    ".jsx",
    ".ts",
    ".mts",
    ".cts",
    ".tsx",
    ".vue",
    ".py",
    ".go",
    ".rs",
    ".java",
    ".c",
    ".cpp",
    ".h",
    ".cs",
    ".rb",
    ".php",
    ".swift",
    ".kt",
)
INV_EXEMPT_FILENAMES = {
    "package-lock.json",
    "npm-shrinkwrap.json",
    "pnpm-lock.yaml",
    "yarn.lock",
    "poetry.lock",
    "uv.lock",
    "cargo.lock",
    "go.sum",
    "pipfile.lock",
    "composer.lock",
    "gemfile.lock",
    "bun.lock",
    "bun.lockb",
    "flake.lock",
    "packages.lock.json",
}
INV_EXEMPT_SUFFIXES = (".lock", ".snap")


WIN_DRIVE_RE = re.compile(r"^[A-Za-z]:")


def _strip_win_extended_prefix(path):
    """剥离 Windows 扩展路径前缀（\\?\\UNC\\、\\?\\ 及正斜杠变体）。"""
    text = str(path or "").strip()
    if not text:
        return ""
    slash = text.replace("\\", "/")
    low = slash.lower()
    if low.startswith("//?/unc/"):
        return "\\\\" + text[8:] if os.name == "nt" else "//" + slash[8:]
    if low.startswith("//?/"):
        return text[4:]
    return text


def normalize_guard_path(path, cwd=""):
    """统一路径归一化管线：realpath → 剥离扩展前缀 → normcase → / 分隔符。"""
    cleaned = _strip_win_extended_prefix(path)
    if not cleaned:
        return ""
    slash = cleaned.replace("\\", "/")
    is_win_drive = bool(WIN_DRIVE_RE.match(slash))
    is_unc = slash.startswith("//")
    is_abs = is_win_drive or is_unc or slash.startswith("/") or os.path.isabs(cleaned)

    if cwd and not is_abs:
        cleaned = os.path.join(_strip_win_extended_prefix(cwd), cleaned)
        slash = cleaned.replace("\\", "/")
        is_win_drive = bool(WIN_DRIVE_RE.match(slash))
        is_unc = slash.startswith("//")

    if os.name == "nt":
        try:
            resolved = os.path.realpath(cleaned)
        except OSError:
            resolved = os.path.abspath(cleaned)
        resolved = _strip_win_extended_prefix(resolved)
        norm = os.path.normcase(resolved).replace("\\", "/")
    else:
        if is_win_drive or is_unc:
            if is_unc:
                rest = posixpath.normpath("/" + slash.lstrip("/")).lstrip("/")
                norm = ("//" + rest).lower()
            else:
                drive = slash[:2].lower()
                rest = slash[2:] or "/"
                norm = (
                    drive
                    + posixpath.normpath(
                        rest if rest.startswith("/") else "/" + rest
                    ).lower()
                )
        else:
            try:
                resolved = os.path.realpath(cleaned)
            except OSError:
                resolved = os.path.abspath(cleaned)
            resolved = _strip_win_extended_prefix(resolved)
            norm = os.path.normcase(resolved).replace("\\", "/")

    if norm != "/":
        norm = norm.rstrip("/")
    return norm


def is_path_within(path_norm, prefix_norm):
    """按完整路径段前缀匹配，防止 /app 误匹配 /app2。"""
    if not path_norm or not prefix_norm:
        return False
    if prefix_norm == "/":
        return path_norm.startswith("/")
    p = path_norm.rstrip("/")
    pre = prefix_norm.rstrip("/")
    return p == pre or p.startswith(pre + "/")


def protected_dirs():
    """返回归一化后的受保护目录列表（系统目录、客户端安装目录及可选环境变量扩展）。"""
    candidates = [
        "/etc",
        "/usr",
        "/bin",
        "/sbin",
        "/var",
        "/boot",
        "/system",
        "/library",
        "/applications",
        "C:/Windows",
        "C:/Program Files",
        "C:/Program Files (x86)",
    ]
    for env_key in ("SystemRoot", "WINDIR", "ProgramFiles", "ProgramFiles(x86)"):
        val = os.environ.get(env_key, "").strip()
        if val:
            candidates.append(val)

    local_appdata = os.environ.get("LOCALAPPDATA", "").strip()
    if local_appdata:
        candidates.append(os.path.join(local_appdata, "Programs", "Antigravity"))
        candidates.append(os.path.join(local_appdata, "Programs", "WorkBuddy"))

    home = os.path.expanduser("~")
    if home and home != "~":
        candidates.append(os.path.join(home, ".workbuddy"))
        candidates.append(
            os.path.join(home, "AppData", "Local", "Programs", "Antigravity")
        )
        candidates.append(
            os.path.join(home, "AppData", "Local", "Programs", "WorkBuddy")
        )

    extra = os.environ.get("GATE_PROTECTED_DIRS", "").strip()
    if extra:
        for item in extra.split(os.pathsep):
            if item.strip():
                candidates.append(item.strip())

    result = []
    seen = set()
    for raw in candidates:
        norm = normalize_guard_path(raw)
        if norm and norm != "/" and norm not in seen:
            seen.add(norm)
            result.append(norm)
    return result


def find_protected_dir(path, cwd=""):
    """检查目标路径是否落入受保护目录，返回 (normalized_path, matched_prefix)。"""
    norm = normalize_guard_path(path, cwd=cwd)
    if not norm:
        return "", ""
    for prefix in protected_dirs():
        if is_path_within(norm, prefix):
            return norm, prefix
    return norm, ""


def _resolve_fs_path(path, cwd=""):
    """将目标路径结合 cwd 解析为可用于文件系统存在性检查的绝对路径。"""
    cleaned = _strip_win_extended_prefix(path)
    if not cleaned:
        return ""
    slash = cleaned.replace("\\", "/")
    is_abs = (
        bool(WIN_DRIVE_RE.match(slash))
        or slash.startswith("//")
        or slash.startswith("/")
        or os.path.isabs(cleaned)
    )
    if cwd and not is_abs:
        cleaned = os.path.join(_strip_win_extended_prefix(cwd), cleaned)
    return os.path.abspath(cleaned)


def normpath(path):
    return os.path.abspath(path).replace("\\", "/")


def is_in_workspace(path, cwd=""):
    """Return True if path belongs to the active workspace (excludes brain artifacts and out-of-workspace files)."""
    norm = normalize_guard_path(path, cwd=cwd)
    if not norm:
        return False
    low = norm.lower()
    if "/.gemini/antigravity/brain/" in low or low.endswith(
        "/.gemini/antigravity/brain"
    ):
        return False
    if cwd:
        ws_root = _find_git_root(cwd) or _resolve_fs_path(cwd)
        ws_norm = normalize_guard_path(ws_root)
        if ws_norm:
            return is_path_within(norm, ws_norm)
    return True


def is_front(path):
    low = normpath(path).lower()
    if low.endswith(FRONT_EXT):
        return True
    if low.endswith(CODE_EXT):
        for d in FRONT_DIRS:
            if d in low:
                return True
    return False


def is_code(path):
    low = normpath(path).lower()
    return low.endswith(CODE_EXT) and not is_front(path)


def is_inv_exempt_artifact(path):
    """常见锁文件与快照文件免于 INV 拦截。"""
    name = basename(str(path or ""))
    if not name:
        return False
    return name in INV_EXEMPT_FILENAMES or name.endswith(INV_EXEMPT_SUFFIXES)


# ---------------------------------------------------------------- exit / response
def exit_code(resp):
    if not isinstance(resp, dict):
        return None
    for key in ("exit_code", "exitCode", "code"):
        if key in resp:
            try:
                return int(resp[key])
            except (TypeError, ValueError):
                return None
    return None


def response_is_error(resp):
    if isinstance(resp, dict):
        if resp.get("is_error") is True or resp.get("error"):
            return True
        code = exit_code(resp)
        return code is not None and code != 0
    return False


ZERO_TESTS_RE = re.compile(
    r"(?:\bcollected\s+0\s+items\b|\bno\s+tests\s+ran\b|\b0\s+passing\b|\bran\s+0\s+tests\b)",
    re.IGNORECASE,
)


def response_output_text(resp):
    if isinstance(resp, dict):
        parts = [
            str(resp[k])
            for k in ("output", "stdout", "stderr", "text", "content")
            if resp.get(k)
        ]
        return "\n".join(parts)
    return str(resp or "")


def response_has_zero_tests(resp):
    text = response_output_text(resp)
    return bool(text and ZERO_TESTS_RE.search(text))


def tool_result_ok(tool, resp):
    if response_is_error(resp):
        return False
    if tool in ("Bash", "PowerShell"):
        return exit_code(resp) == 0
    return True


# ---------------------------------------------------------------- state mutators
GREP_LINE_RE = re.compile(
    r"^\s*([A-Za-z]:[\\/][^\r\n:*?\"<>|]+|[^\s:*?\"<>|][^\r\n:*?\"<>|]*?\.[A-Za-z0-9_]+):\d+(?::\d+)?:"
)
GREP_HEADING_RE = re.compile(
    r"^\s*(?:##\s+|File:\s+)?([A-Za-z]:[\\/][^\r\n:*?\"<>|]+|[^\s:*?\"<>|][^\r\n:*?\"<>|]*?\.[A-Za-z0-9_]+)(?:\s*\(\d+\s+match(?:es)?\))?\s*$",
    re.IGNORECASE,
)
NO_MATCH_RE = re.compile(
    r"\b(?:no matches(?:\s+found)?|0\s+match(?:es)?)\b", re.IGNORECASE
)


def _extract_paths_from_text(text, base_dirs):
    out: list[str] = []
    if not text:
        return out
    for line in text.splitlines():
        m = GREP_LINE_RE.match(line)
        if m:
            out.append(m.group(1).strip())
            continue
        if NO_MATCH_RE.search(line):
            continue
        hm = GREP_HEADING_RE.match(line)
        if hm:
            cand = hm.group(1).strip()
            for base in base_dirs:
                fs = _resolve_fs_path(cand, cwd=base)
                if fs and os.path.isfile(fs):
                    out.append(cand)
                    break
    return out


def _collect_search_candidates(obj, base_dirs, out):
    if obj is None:
        return
    if isinstance(obj, str):
        stripped = obj.strip()
        if stripped.startswith(("{", "[")):
            try:
                parsed = json.loads(stripped)
            except ValueError:
                parsed = None
            if parsed is not None:
                _collect_search_candidates(parsed, base_dirs, out)
                return
        out.extend(_extract_paths_from_text(obj, base_dirs))
        return
    if isinstance(obj, list):
        for item in obj:
            _collect_search_candidates(item, base_dirs, out)
        return
    if not isinstance(obj, dict):
        return

    # Skip container objects that explicitly report zero matches
    for list_key in ("matches", "hits", "items"):
        if (
            list_key in obj
            and isinstance(obj[list_key], list)
            and len(obj[list_key]) == 0
        ):
            return
    for count_key in ("count", "total", "matchCount", "match_count"):
        if count_key in obj and obj[count_key] == 0:
            return

    for key in ("file", "file_path", "filePath", "AbsolutePath", "path"):
        val = obj.get(key)
        if isinstance(val, str) and val.strip():
            out.append(val.strip())

    files = obj.get("files")
    if isinstance(files, list):
        for val in files:
            if isinstance(val, str) and val.strip():
                out.append(val.strip())

    for key in (
        "results",
        "matches",
        "hits",
        "items",
        "content",
        "data",
        "output",
        "stdout",
        "text",
    ):
        if key in obj:
            _collect_search_candidates(obj[key], base_dirs, out)


def extract_search_matched_files(resp, search_root="", cwd=""):
    """从搜索工具的 PostToolUse 响应中提取命中的文件路径（不解锁未命中文件）。"""
    base_dirs = []
    if search_root:
        root_fs = _resolve_fs_path(search_root, cwd=cwd)
        if os.path.isdir(root_fs):
            base_dirs.append(root_fs)
    if cwd:
        cwd_fs = _resolve_fs_path(cwd)
        if cwd_fs and cwd_fs not in base_dirs:
            base_dirs.append(cwd_fs)
    if not base_dirs:
        base_dirs.append("")

    raw_candidates: list[str] = []
    _collect_search_candidates(resp, base_dirs, raw_candidates)

    matched = []
    seen = set()
    for cand in raw_candidates:
        resolved_fs = ""
        resolved_norm = ""
        for base in base_dirs:
            fs = _resolve_fs_path(cand, cwd=base)
            if fs and os.path.isfile(fs):
                resolved_fs = fs
                resolved_norm = normalize_guard_path(fs)
                break
        if not resolved_norm:
            # Fallback for non-existent synthetic paths in unit payloads, still excluding known dirs
            fs = _resolve_fs_path(cand, cwd=base_dirs[0])
            if fs and os.path.isdir(fs):
                continue
            resolved_norm = normalize_guard_path(cand, cwd=base_dirs[0])
        if resolved_norm and resolved_norm not in seen:
            seen.add(resolved_norm)
            matched.append(resolved_fs or resolved_norm)

    # Single-file search fallback when search_root itself is an existing file and response did not report 0 matches
    if not matched and search_root:
        root_fs = _resolve_fs_path(search_root, cwd=cwd)
        if root_fs and os.path.isfile(root_fs):
            text_blob = ""
            if isinstance(resp, dict):
                text_blob = str(
                    resp.get("output") or resp.get("stdout") or resp.get("text") or ""
                )
                empty_matches = any(
                    isinstance(resp.get(k), list) and len(resp[k]) == 0
                    for k in ("matches", "hits", "results")
                )
            else:
                text_blob = str(resp or "")
                empty_matches = False
            if not empty_matches and not NO_MATCH_RE.search(text_blob):
                matched.append(root_fs)

    return matched


def add_investigated_file(sid, path, cwd=""):
    if not path:
        return
    norm = normalize_guard_path(path, cwd=cwd)
    if not norm:
        return

    def _mutate(inv):
        files = cap(list(inv.get("files", [])) + [norm])
        inv.update({"files": files, "at": time.time()})
        return inv

    _update_state(sid, "investigated", _mutate)


def target_investigated(path, inv, cwd=""):
    target_norm = normalize_guard_path(path, cwd=cwd)
    if not target_norm:
        return False
    for item in inv.get("files", []):
        if normalize_guard_path(item, cwd=cwd) == target_norm:
            return True
    return False


def clear_verification(sid):
    for kind in ("verified", "ran-check", "gate-processed"):
        drop_state(sid, kind)


def finish_edit(sid, path, cwd=""):
    if not path:
        return
    full = _resolve_fs_path(path, cwd=cwd)
    norm_key = normalize_guard_path(path, cwd=cwd)

    def _pop_pending(pending):
        if isinstance(pending, dict):
            pending.pop(norm_key, None)
            pending.pop(full, None)
        return pending

    _update_state(sid, "pending_edits", _pop_pending)
    if not (is_code(full) or is_front(full)):
        return
    if not is_in_workspace(full, cwd=cwd):
        return

    def _mutate_changed(changed):
        changed["files"] = cap(list(changed.get("files", [])) + [full])
        if is_front(full):
            changed["front"] = cap(list(changed.get("front", [])) + [full])
        else:
            changed["code"] = cap(list(changed.get("code", [])) + [full])
        changed["edit_seq"] = int(changed.get("edit_seq") or 0) + 1
        changed["at"] = time.time()
        return changed

    _update_state(sid, "changed", _mutate_changed)
    if is_front(full):

        def _mutate_nv(nv):
            nv["files"] = cap(list(nv.get("files", [])) + [full])
            nv["at"] = time.time()
            return nv

        _update_state(sid, "need_verify", _mutate_nv)
    clear_verification(sid)


def _extract_tool_paths(ti):
    raw_paths = ti.get("file_paths") if isinstance(ti.get("file_paths"), list) else []
    if raw_paths:
        return [str(p) for p in raw_paths if p]
    single = ti.get("file_path") or ti.get("path")
    return [str(single)] if single else []


def drop_pending(sid, tool, ti, cwd=""):
    if tool not in ("Edit", "Write", "MultiEdit"):
        return
    raw_paths = _extract_tool_paths(ti)
    if not raw_paths:
        return

    def _mutate(pending):
        if not isinstance(pending, dict):
            return pending
        for path in raw_paths:
            for key in (
                normalize_guard_path(path, cwd=cwd),
                _resolve_fs_path(path, cwd=cwd),
            ):
                pending.pop(key, None)
        return pending

    _update_state(sid, "pending_edits", _mutate)


def failure_affects_verification(tool, ti, sid, cwd=""):
    if tool in ("Bash", "PowerShell"):
        cmd = str(ti.get("command") or "")
        return test_cmd(cmd) or cdp_request(cmd)
    if tool.startswith(DEVTOOLS_VERIFY_PREFIXES):
        return True
    if tool in ("Edit", "Write", "MultiEdit"):
        raw_paths = _extract_tool_paths(ti)
        pending = load(sid, "pending_edits")
        for path in raw_paths:
            if (
                normalize_guard_path(path, cwd=cwd) in pending
                or _resolve_fs_path(path, cwd=cwd) in pending
            ):
                return True
    return False


# ---------------------------------------------------------------- subcommands
def heartbeat(sid):
    try:
        sha = ""
        try:
            with open(os.path.abspath(__file__), "rb") as handle:
                sha = hashlib.sha256(handle.read()).hexdigest()
        except OSError:
            sha = ""
        path = os.path.join(STATE_DIR, "gate-alive")
        ok = state_store.atomic_write_json(
            path,
            {
                "ts": now_iso(),
                "sid": sid,
                "gate_sha256": sha,
                "version": GATE_VERSION,
            },
        )
        if not ok:
            log("heartbeat-fail", sid=sid)
    except OSError:
        log("heartbeat-fail", sid=sid)


def _deny_result(reason, sid="", tool="", rule=""):
    log("pre", decision="deny", rule=rule, tool=tool, sid=sid, reason=reason[:200])
    return {"decision": "deny", "reason": reason, "rule": rule}


def deny(reason, sid="", tool="", rule=""):
    _deny_result(reason, sid=sid, tool=tool, rule=rule)
    write_json(
        {
            "hookSpecificOutput": {
                "hookEventName": "PreToolUse",
                "permissionDecision": "deny",
                "permissionDecisionReason": reason,
            }
        }
    )
    sys.exit(0)


def evaluate_pre(inp):
    """Pure decision seam for PreToolUse; returns {'decision', 'reason', 'rule'} without sys.exit."""
    tool = inp.get("tool_name") or inp.get("tool") or ""
    ti = inp.get("tool_input") if isinstance(inp.get("tool_input"), dict) else inp
    sid = inp.get("session_id") or inp.get("session") or "nosession"
    cmd = str(ti.get("command") or "")
    verify_cmd = str(ti.get("verify_command") or "")

    cleanup()

    if tool in ("Bash", "PowerShell") and cmd and not pure_readonly(cmd):
        rule = danger(cmd)
        if rule:
            return _deny_result(
                DENY_REASON.get(rule, "rejected") + "（规则 %s）" % rule,
                sid=sid,
                tool=tool,
                rule=rule,
            )
        if is_skill_publish_command(cmd) and not install_plugin_has_no_skill_drift(
            cmd, cwd=str(inp.get("cwd") or "")
        ):
            ok_rel, rel_reason = validate_skill_quality_report(
                cwd=str(inp.get("cwd") or "")
            )
            if not ok_rel:
                return _deny_result(
                    rel_reason, sid=sid, tool=tool, rule="SKILL_RELEASE_GATE"
                )

    if verify_cmd and not pure_readonly(verify_cmd):
        v_rule = danger(verify_cmd)
        if v_rule:
            return _deny_result(
                DENY_REASON.get(v_rule, "rejected") + "（规则 %s）" % v_rule,
                sid=sid,
                tool=tool,
                rule=v_rule,
            )

    if tool in ("Edit", "Write", "MultiEdit"):
        cwd = str(inp.get("cwd") or "")
        raw_paths = _extract_tool_paths(ti)
        for target in raw_paths:
            norm_target, matched_dir = find_protected_dir(target, cwd=cwd)
            if matched_dir:
                return _deny_result(
                    "禁止向受保护目录写入或修改文件：%s（受保护前缀：%s，规则 PROTECTED_PATH）"
                    % (norm_target, matched_dir),
                    sid=sid,
                    tool=tool,
                    rule="PROTECTED_PATH",
                )
            if is_skill_publish_path(target, cwd=cwd):
                ok_rel, rel_reason = validate_skill_quality_report(cwd=cwd)
                if not ok_rel:
                    return _deny_result(
                        rel_reason, sid=sid, tool=tool, rule="SKILL_RELEASE_GATE"
                    )

        has_code_target = False
        for target in raw_paths:
            fs_path = _resolve_fs_path(target, cwd=cwd)
            if (is_code(fs_path) or is_front(fs_path)) and is_in_workspace(
                fs_path, cwd=cwd
            ):
                has_code_target = True
                if is_main_protection_enabled(cwd=cwd, target_path=fs_path):
                    parent = os.path.dirname(fs_path)
                    branch = current_git_branch(
                        parent if os.path.exists(parent) else cwd
                    )
                    if branch in ("main", "master"):
                        return _deny_result(
                            "当前处于受保护分支 %s，禁止直接修改代码文件：%s。请切换至特性分支后再修改（纯文档改动豁免）。（规则 PROTECT_MAIN）"
                            % (branch, normalize_guard_path(target, cwd=cwd) or target),
                            sid=sid,
                            tool=tool,
                            rule="PROTECT_MAIN",
                        )

        if has_code_target:
            cb_block = circuit_blocks_edit(sid)
            if cb_block is not None:
                open_cmd, failures = cb_block
                return _deny_result(
                    "验证命令「%s」已连续失败 %d 次触发熔断（CIRCUIT_OPEN），禁止继续修改代码文件。"
                    "请先使用只读诊断命令实证检验底层前提，待原失败验证命令跑绿，或经确认后显式重置（GATE_CIRCUIT_RESET=1 或 agate.py reset-circuit）。（规则 CIRCUIT_OPEN）"
                    % (open_cmd[:160], failures),
                    sid=sid,
                    tool=tool,
                    rule="CIRCUIT_OPEN",
                )

        inv = load(sid, "investigated")
        to_mark_pending = []
        for target in raw_paths:
            fs_path = _resolve_fs_path(target, cwd=cwd)
            if (is_code(fs_path) or is_front(fs_path)) and is_in_workspace(
                fs_path, cwd=cwd
            ):
                norm_target = normalize_guard_path(target, cwd=cwd)
                is_new_file = tool in ("Write", "MultiEdit") and not os.path.exists(
                    fs_path
                )
                is_exempt = is_new_file or is_inv_exempt_artifact(fs_path)
                if not is_exempt and not target_investigated(target, inv, cwd=cwd):
                    return _deny_result(
                        "改代码前必须先调查目标文件：%s。请先阅读目标文件或经搜索命中后再修改。（规则 INV）"
                        % (norm_target or target),
                        sid=sid,
                        tool=tool,
                        rule="INV",
                    )
                to_mark_pending.append(norm_target or fs_path)
        if to_mark_pending:

            def _add_pending(pending):
                if not isinstance(pending, dict):
                    pending = {}
                now_ts = time.time()
                for key in to_mark_pending:
                    pending[key] = now_ts
                return pending

            _update_state(sid, "pending_edits", _add_pending)

    if tool in ("Bash", "PowerShell") and test_cmd(cmd):
        save(sid, "pending_verify", {"cmd": cmd[:200], "tool": tool, "at": time.time()})

    log("pre", decision="allow", tool=tool, sid=sid)
    return {"decision": "allow", "reason": "", "rule": ""}


def cmd_pre(inp):
    res = evaluate_pre(inp)
    if res.get("decision") == "deny":
        write_json(
            {
                "hookSpecificOutput": {
                    "hookEventName": "PreToolUse",
                    "permissionDecision": "deny",
                    "permissionDecisionReason": res.get("reason") or "rejected",
                }
            }
        )
    sys.exit(0)


def _record_verify_command_result(sid, tool, cmd, resp, passed):
    """Record verify_command / shell verification outcomes into circuit_breaker and ran-check."""
    if not passed:
        if cmd and verify_tier(cmd):
            return update_circuit_breaker(sid, cmd, passed=False)
        return None
    tier = verify_tier(cmd)
    if not tier or exit_code(resp) != 0:
        return None
    if tier == "test" and response_has_zero_tests(resp):
        log("post-zero-tests", tool=tool, sid=sid, cmd=cmd[:200])
        return None
    update_circuit_breaker(sid, cmd, passed=True)
    edit_seq = int(load(sid, "changed").get("edit_seq") or 0)
    prev = load(sid, "ran-check")
    prev_fresh = int(prev.get("verify_seq", edit_seq + 1)) > edit_seq
    if not (
        prev.get("ok") and prev_fresh and prev.get("tier") == "test" and tier != "test"
    ):
        save(
            sid,
            "ran-check",
            {
                "ok": True,
                "tier": tier,
                "cmd": cmd[:200],
                "exit_code": 0,
                "verify_seq": edit_seq + 1,
                "at": time.time(),
            },
        )
    return None


def evaluate_post(inp, ok):
    """Pure decision seam for PostToolUse; returns {'output': dict, 'stderr': str}."""
    tool = inp.get("tool_name") or inp.get("tool") or ""
    ti = inp.get("tool_input") if isinstance(inp.get("tool_input"), dict) else inp
    resp = inp.get("tool_response") or {}
    sid = inp.get("session_id") or inp.get("session") or "nosession"
    event = str(inp.get("hook_event_name") or "")
    if event == "PostToolUseFailure":
        ok = False
    if not tool:
        log("post-unknown", sid=sid)
        return {"output": {}, "stderr": ""}
    cwd = str(inp.get("cwd") or "")
    verify_cmd = str(ti.get("verify_command") or "")
    if not ok or not tool_result_ok(tool, resp):
        log(
            "post-fail",
            decision="failure",
            tool=tool,
            sid=sid,
            exit_code=exit_code(resp),
        )
        affects = failure_affects_verification(tool, ti, sid, cwd=cwd)
        drop_pending(sid, tool, ti, cwd=cwd)
        if affects:
            clear_verification(sid)
        fail_cmd = (
            str(ti.get("command") or "")
            if tool in ("Bash", "PowerShell")
            else verify_cmd
        )
        alert = _record_verify_command_result(sid, tool, fail_cmd, resp, passed=False)
        if alert:
            return {"output": alert, "stderr": alert["systemMessage"] + "\n"}
        return {"output": {}, "stderr": ""}
    log("post", decision="success", tool=tool, sid=sid, exit_code=exit_code(resp))
    if tool == "Read":
        for p in _extract_tool_paths(ti):
            add_investigated_file(sid, p, cwd=cwd)
    elif tool == "Grep":
        search_root = str(ti.get("path") or ti.get("root") or "")
        for matched in extract_search_matched_files(
            resp, search_root=search_root, cwd=cwd
        ):
            add_investigated_file(sid, matched, cwd=cwd)
    elif tool in ("Edit", "Write", "MultiEdit"):
        for p in _extract_tool_paths(ti):
            finish_edit(sid, p, cwd=cwd)
        if verify_cmd:
            _record_verify_command_result(sid, tool, verify_cmd, resp, passed=True)
    elif tool == "BrowserVerify" or tool.startswith(DEVTOOLS_VERIFY_PREFIXES):
        edit_seq = int(load(sid, "changed").get("edit_seq") or 0)
        save(
            sid,
            "verified",
            {
                "ok": True,
                "via": "browser" if tool == "BrowserVerify" else "mcp",
                "tool": tool,
                "verify_seq": edit_seq + 1,
                "at": time.time(),
            },
        )
    elif tool in ("Bash", "PowerShell"):
        cmd = str(ti.get("command") or "")
        edit_seq = int(load(sid, "changed").get("edit_seq") or 0)
        if cdp_request(cmd):
            save(
                sid,
                "verified",
                {
                    "ok": True,
                    "via": "cdp",
                    "tool": tool,
                    "verify_seq": edit_seq + 1,
                    "at": time.time(),
                },
            )
        _record_verify_command_result(sid, tool, cmd, resp, passed=True)
        toks = first_segment_tokens(cmd)
        if toks:
            first = basename(toks[0])
            if first in ("get-content", "gc", "type", "select-string", "sls", "rg"):
                args = [t for t in toks[1:] if not t.startswith("-")]
                for arg in args:
                    if os.path.isabs(arg) or re.match(r"^[A-Za-z]:[\\/]", arg):
                        add_investigated_file(sid, arg)
                        break
    return {"output": {}, "stderr": ""}


def cmd_post(inp, ok):
    res = evaluate_post(inp, ok)
    stderr_text = res.get("stderr") or ""
    if stderr_text:
        sys.stderr.write(stderr_text)
        sys.stderr.flush()
    out = res.get("output") or {}
    if out:
        write_json(out, ascii_only=False)


def _find_git_root(start):
    """从活动目录向上查找 .git 根目录（兼容普通 .git 目录与 git worktree .git 文件）。"""
    cur = os.path.realpath(os.path.abspath(str(start or os.getcwd())))
    if os.path.isfile(cur):
        cur = os.path.dirname(cur)
    while True:
        if os.path.exists(os.path.join(cur, ".git")):
            return os.path.normcase(cur)
        parent = os.path.dirname(cur)
        if parent == cur:
            return ""
        cur = parent


def evaluate_stop(inp):
    """Pure decision seam for Stop; returns {'decision': 'pass'|'block', 'reason': str, 'stderr': str}."""
    sid = inp.get("session_id") or inp.get("session") or "nosession"
    cwd = str(inp.get("cwd") or "").strip()
    blocked = []
    released = []
    stderr_parts: list[str] = []

    pending = load(sid, "pending_edits")
    if isinstance(pending, dict) and pending:
        pending_paths = [p for p in pending.keys() if is_in_workspace(p, cwd=cwd)]
        save(sid, "pending_edits", {})
        if pending_paths:

            def _apply_pending_changed(changed):
                for path in pending_paths:
                    changed["files"] = cap(list(changed.get("files", [])) + [path])
                    if is_front(path):
                        changed["front"] = cap(list(changed.get("front", [])) + [path])
                    elif is_code(path):
                        changed["code"] = cap(list(changed.get("code", [])) + [path])
                changed["edit_seq"] = int(changed.get("edit_seq") or 0) + 1
                changed["at"] = time.time()
                return changed

            _update_state(sid, "changed", _apply_pending_changed)
            front_pending = [p for p in pending_paths if is_front(p)]
            if front_pending:

                def _apply_pending_nv(need_verify):
                    need_verify["files"] = cap(
                        list(need_verify.get("files", [])) + front_pending
                    )
                    need_verify["at"] = time.time()
                    return need_verify

                _update_state(sid, "need_verify", _apply_pending_nv)
            # pending 表示“改过但收尾事件未到”，旧验证证据不可复用（AUD-018）
            clear_verification(sid)

    changed = load(sid, "changed")
    need_verify = load(sid, "need_verify")
    verified = load(sid, "verified")
    ran_check = load(sid, "ran-check")
    processed = load(sid, "gate-processed")
    edit_seq = int(changed.get("edit_seq") or 0)

    reasons = []
    front_files = need_verify.get("files", []) or []
    front_verified = (
        bool(verified.get("ok"))
        and int(verified.get("verify_seq", edit_seq + 1)) > edit_seq
    )
    if front_files and not front_verified:
        reasons.append(("frontend", len(front_files)))
    code_changes = changed.get("code", []) or []
    has_tests = workspace_has_tests(inp.get("cwd"), code_changes)
    ran_tier = ran_check.get("tier") or ("test" if ran_check.get("ok") else "")
    ran_fresh = int(ran_check.get("verify_seq", edit_seq + 1)) > edit_seq
    code_verified = (
        bool(ran_check.get("ok"))
        and ran_fresh
        and (ran_tier == "test" or not has_tests)
    )
    if code_changes and not code_verified:
        reasons.append(("code", len(code_changes)))

    details = []
    for reason, count in reasons:
        if reason == "frontend":
            details.append(
                "前端已改但未验证：%d 个文件。请用 Chrome DevTools MCP：list_pages → evaluate_script / take_screenshot。"
                % count
            )
        elif (
            has_tests
            and ran_check.get("ok")
            and ran_fresh
            and ran_tier == "static_check"
        ):
            details.append(
                "代码已改 %d 次：工作区存在测试套件，仅运行静态检查不足以通过，请运行真实测试（pytest / npm test / vitest 等）。"
                % count
            )
        else:
            details.append(
                "代码已改 %d 次但未跑验证命令。请运行 npm test / pytest / py_compile，或实际跑一次。"
                % count
            )

        done = isinstance(processed, dict) and processed.get(reason)
        if not done:
            if not isinstance(processed, dict):
                processed = {}
            processed[reason] = {"reason": reason, "at": time.time()}
            save(sid, "gate-processed", processed)
            blocked.append((reason, count))
        else:
            released.append((reason, count))
            log(
                "unverified_release",
                logname="stop-gate.log",
                decision="release",
                unverified_release=True,
                reason=reason,
                sid=sid,
                note="release reason=gate-processed",
            )

    if details:
        try:
            os.makedirs(STATE_DIR, exist_ok=True)
            with open(
                os.path.join(STATE_DIR, "last-block.txt"), "w", encoding="utf-8"
            ) as handle:
                handle.write(now_iso() + "\n" + "\n".join(details) + "\n")
        except OSError:
            pass

    if blocked:
        lines = ["[STOP GATE] Cannot finish yet: verification is missing."]
        for reason, count in blocked:
            if reason == "frontend":
                lines.append(
                    "  - FRONTEND EDITED BUT NOT VERIFIED: %d file(s). Use Chrome DevTools MCP: "
                    "list_pages → evaluate_script / take_screenshot." % count
                )
            elif (
                has_tests
                and ran_check.get("ok")
                and ran_fresh
                and ran_tier == "static_check"
            ):
                lines.append(
                    "  - CODE CHANGED %d time(s): STATIC CHECK ONLY IS INSUFFICIENT when a test suite exists. "
                    "Run real tests (pytest / npm test / vitest)." % count
                )
            else:
                lines.append(
                    "  - CODE CHANGED %d time(s) BUT NO VERIFICATION COMMAND RAN. "
                    "Run npm test / pytest / py_compile / actually run it." % count
                )
        lines.append("Chinese detail: %s" % os.path.join(STATE_DIR, "last-block.txt"))
        lines.append("(Stop gate blocks each reason only once.)")
        msg = "\n".join(lines)
        log(
            "stop",
            logname="stop-gate.log",
            decision="block",
            sid=sid,
            reasons=",".join(r for r, _ in blocked),
        )
        return {"decision": "block", "reason": msg, "stderr": msg + "\n"}

    if released:
        rel_reasons = [r for r, _count in released]
        save(
            sid,
            "unverified_release",
            {
                "unverified_release": True,
                "sid": sid,
                "reasons": rel_reasons,
                "ts": now_iso(),
                "at": time.time(),
            },
        )
        # 二次释放后清理已释放项，避免后续无新改动的每轮对话重复刷 unverified_release 日志
        if "code" in rel_reasons or "frontend" in rel_reasons:

            def _clear_released(ch):
                if "code" in rel_reasons:
                    ch["code"] = []
                if "frontend" in rel_reasons:
                    ch["front"] = []
                ch["at"] = time.time()
                return ch

            _update_state(sid, "changed", _clear_released)
        if "frontend" in rel_reasons:

            def _clear_nv(nv):
                nv["files"] = []
                nv["at"] = time.time()
                return nv

            _update_state(sid, "need_verify", _clear_nv)
        for reason, _count in released:
            stderr_parts.append(
                "[STOP GATE][UNVERIFIED_RELEASE] RELEASED WITHOUT VERIFICATION: %s (second Stop). "
                "Audit recorded in stop-gate.log.\n" % reason
            )

    try:
        import json as _json
        import subprocess as _sp

        _runner = os.environ.get("GATE_CHECKS_RUNNER") or os.path.join(
            GATE_HOME, "checks", "run.py"
        )
        _signed_path = os.environ.get("GATE_ADOPTED_FILE") or os.path.join(
            GATE_HOME, "adopted.json"
        )
        _raw_cwd = cwd or os.getcwd()
        _git_root = _find_git_root(_raw_cwd)
        if os.path.isfile(_runner) and _git_root:
            _r = _sp.run(
                [sys.executable, _runner, "--status", "--target", _git_root],
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=5,
            )
            _signed = {}
            try:
                with open(_signed_path, encoding="utf-8") as _fh:
                    _loaded = _json.load(_fh)
                if isinstance(_loaded, dict):
                    _signed = _loaded
            except (OSError, ValueError):
                _signed = {}
            _is_signed = bool(_signed.get(_git_root))
            if _r.returncode == 1 and _is_signed:
                try:
                    os.makedirs(STATE_DIR, exist_ok=True)
                    with open(
                        os.path.join(STATE_DIR, "last-block.txt"), "w", encoding="utf-8"
                    ) as _h:
                        _h.write(now_iso() + "\n" + (_r.stdout or "") + "\n")
                except OSError:
                    pass
                msg = (
                    "[STOP GATE] rules incomplete in this repo "
                    "(run.py --install). Detail in last-block.txt"
                )
                return {
                    "decision": "block",
                    "reason": msg,
                    "stderr": "".join(stderr_parts) + msg + "\n",
                }
            _hint_key = "_hinted_" + _git_root
            if _r.returncode == 1 and not _is_signed and not _signed.get(_hint_key):
                _signed[_hint_key] = time.time()
                try:
                    with open(_signed_path, "w", encoding="utf-8") as _fh:
                        _json.dump(_signed, _fh, ensure_ascii=False)
                except OSError:
                    pass
                stderr_parts.append(
                    "[STOP GATE] rules not installed here (one-time hint): "
                    'python "%s" --install\n' % _runner
                )
    except Exception:  # noqa: BLE001  # fail-open hint
        pass

    log("stop", logname="stop-gate.log", decision="pass", sid=sid)
    return {"decision": "pass", "reason": "", "stderr": "".join(stderr_parts)}


def cmd_stop(inp):
    res = evaluate_stop(inp)
    stderr_text = res.get("stderr") or ""
    if stderr_text:
        sys.stderr.write(stderr_text)
        sys.stderr.flush()
    if res.get("decision") == "block":
        sys.exit(2)
    sys.exit(0)


# ---------------------------------------------------------------- main
def main(argv):
    sub = argv[1] if len(argv) > 1 else ""
    if not sub:
        return 0
    raw = read_stdin()
    inp = parse_input(raw)
    if inp is None:
        head = raw[:160].decode("utf-8", "replace")
        if sub in ("pre", "post"):
            if sub == "pre":
                log("bad-json", decision="allow", raw_len=len(raw), head=head)
            else:
                log("bad-json", raw_len=len(raw), head=head)
        elif sub == "stop":
            log(
                "bad-json-stop",
                logname="stop-gate.log",
                decision="pass",
                raw_len=len(raw),
                head=head,
            )
        return 0
    if sub == "pre":
        cmd_pre(inp)
    elif sub == "post":
        cmd_post(inp, True)
    elif sub == "stop":
        try:
            cmd_stop(inp)
        except SystemExit:
            raise
        except Exception:  # noqa: BLE001  # fail-open stop gate
            log("stop-error", logname="stop-gate.log", decision="pass")
    elif sub == "reset-circuit":
        sid = inp.get("session_id") or inp.get("session") or "nosession"
        reason = str(inp.get("reason") or "")
        write_json(reset_circuit(sid, via="command", reason=reason), ascii_only=False)
    else:
        return 0
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main(sys.argv))
    except SystemExit:
        raise
    except Exception:  # noqa: BLE001
        # fail-open: a broken gate must never block the session
        sys.exit(0)
