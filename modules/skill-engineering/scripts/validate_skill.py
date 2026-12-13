#!/usr/bin/env python3
"""Deterministic Skill validator for this Agent Harness.

Combines Anthropic quick_validate checks, Harness SKILL.md rules, and Tessl
Phase 4 bundle/syntax/reference/orphan validation. Supports both English and
Chinese trigger clauses in frontmatter descriptions.
"""

from __future__ import annotations

import ast
import json
import re
import subprocess
import sys
import tempfile
from pathlib import Path
import yaml

ALLOWED_PROPERTIES = {
    "name",
    "description",
    "license",
    "allowed-tools",
    "metadata",
    "compatibility",
    "disable-model-invocation",
    "user-invocable",
    "argument-hint",
}

TRIGGER_PATTERNS_EN = (
    "use when",
    "use this skill when",
    "trigger when",
    "when the user",
    "when working with",
)

TRIGGER_PATTERNS_ZH = (
    "适用于",
    "当用户",
    "当需要",
    "在需要",
    "每当",
    "用于处理",
    "触发条件",
)

TRIGGER_REGEX_ZH = re.compile(r"(?:当|在)[^，。；\n]{1,24}时")


def has_trigger_clause(description: str) -> bool:
    desc_lower = description.lower()
    if any(pat in desc_lower for pat in TRIGGER_PATTERNS_EN):
        return True
    if any(pat in description for pat in TRIGGER_PATTERNS_ZH):
        return True
    if TRIGGER_REGEX_ZH.search(description):
        return True
    return False


def extract_code_blocks(body: str) -> list[tuple[str, str]]:
    pattern = re.compile(r"```([a-zA-Z0-9_-]*)\n(.*?)```", re.DOTALL)
    return [(m.group(1).lower().strip(), m.group(2)) for m in pattern.finditer(body)]


def check_blank_lines_before_lists(body: str) -> list[int]:
    lines = body.splitlines()
    issues: list[int] = []
    in_code = False
    list_re = re.compile(r"^\s*([-*+]|\d+\.)\s+")
    for idx, line in enumerate(lines):
        if line.strip().startswith("```"):
            in_code = not in_code
            continue
        if in_code:
            continue
        if idx > 0 and list_re.match(line):
            prev = lines[idx - 1]
            if (
                prev.strip()
                and not list_re.match(prev)
                and not prev.lstrip().startswith("#")
            ):
                if not prev.startswith("  "):
                    issues.append(idx + 1)
    return issues


def validate_skill_dir(skill_dir: Path) -> dict:
    errors: list[str] = []
    warnings: list[str] = []
    checks: dict[str, bool] = {}

    skill_dir = skill_dir.resolve()
    skill_md = skill_dir / "SKILL.md"
    if not skill_md.exists():
        return {
            "valid": False,
            "validation_score": 0.0,
            "errors": ["SKILL.md not found"],
            "warnings": [],
            "checks": {"skill_md_exists": False},
        }

    checks["skill_md_exists"] = True
    content = skill_md.read_text(encoding="utf-8")

    if not content.startswith("---\n"):
        errors.append("Missing opening YAML frontmatter delimiter '---'")
        return {
            "valid": False,
            "validation_score": 0.0,
            "errors": errors,
            "warnings": warnings,
            "checks": checks,
        }

    match = re.match(r"^---\n(.*?)\n---\n?(.*)", content, re.DOTALL)
    if not match:
        errors.append("Invalid YAML frontmatter format (missing closing '---')")
        return {
            "valid": False,
            "validation_score": 0.0,
            "errors": errors,
            "warnings": warnings,
            "checks": checks,
        }

    fm_text, body = match.group(1), match.group(2)
    try:
        fm = yaml.safe_load(fm_text)
        if not isinstance(fm, dict):
            errors.append("YAML frontmatter must be a mapping/dictionary")
            fm = {}
    except yaml.YAMLError as exc:
        errors.append(f"Invalid YAML in frontmatter: {exc}")
        fm = {}

    checks["valid_yaml"] = len(errors) == 0

    unexpected = set(fm.keys()) - ALLOWED_PROPERTIES
    if unexpected:
        errors.append(f"Unexpected frontmatter key(s): {', '.join(sorted(unexpected))}")

    # Validate name
    name = fm.get("name")
    if not isinstance(name, str) or not name.strip():
        errors.append("Missing or non-string 'name' in frontmatter")
        checks["valid_name"] = False
    else:
        name = name.strip()
        name_ok = True
        if not re.match(r"^[a-z0-9-]+$", name):
            errors.append(
                f"Name '{name}' must use lowercase a-z, 0-9, and hyphens only"
            )
            name_ok = False
        if name.startswith("-") or name.endswith("-") or "--" in name:
            errors.append(f"Name '{name}' cannot start/end with '-' or contain '--'")
            name_ok = False
        if len(name) > 64:
            errors.append(f"Name '{name}' exceeds 64 characters ({len(name)})")
            name_ok = False
        if skill_dir.name != name:
            warnings.append(
                f"Directory name '{skill_dir.name}' does not match frontmatter name '{name}'"
            )
        checks["valid_name"] = name_ok

    # Validate description
    desc = fm.get("description")
    if not isinstance(desc, str) or not desc.strip():
        errors.append("Missing or non-string 'description' in frontmatter")
        checks["valid_description"] = False
    else:
        desc_s = desc.strip()
        desc_ok = True
        if "<" in desc_s or ">" in desc_s:
            errors.append("Description cannot contain angle brackets (< or >)")
            desc_ok = False
        if len(desc_s) > 1024:
            errors.append(f"Description exceeds 1024 characters ({len(desc_s)})")
            desc_ok = False
        model_invocation_disabled = fm.get("disable-model-invocation", False) is True
        has_trigger = has_trigger_clause(desc_s)
        checks["has_trigger_clause"] = has_trigger or model_invocation_disabled
        if not has_trigger and not model_invocation_disabled:
            warnings.append(
                "Model-invoked skill description lacks an explicit trigger clause (e.g. 'Use when...' or '适用于...')"
            )
        checks["valid_description"] = desc_ok

    for boolean_key in ("disable-model-invocation", "user-invocable"):
        if boolean_key in fm and not isinstance(fm[boolean_key], bool):
            errors.append(f"Frontmatter '{boolean_key}' must be a boolean")

    # Body checks
    body_lines = body.splitlines()
    checks["body_non_empty"] = bool(body.strip())
    if not body.strip():
        errors.append("SKILL.md body is empty")

    checks["body_under_500_lines"] = len(body_lines) <= 500
    if len(body_lines) > 500:
        warnings.append(
            f"SKILL.md body is {len(body_lines)} lines (recommended <= 500)"
        )

    # Harness formatting rules: no em-dashes / en-dashes, blank line before lists
    has_dashes = ("\u2014" in content) or ("\u2013" in content)
    checks["no_em_en_dashes"] = not has_dashes
    if has_dashes:
        warnings.append("SKILL.md contains em-dash or en-dash (use hyphens or periods)")

    list_line_issues = check_blank_lines_before_lists(body)
    checks["blank_line_before_lists"] = len(list_line_issues) == 0
    if list_line_issues:
        warnings.append(
            f"Missing blank line before list around body lines: {list_line_issues[:5]}"
        )

    # Reference link & orphan checks
    rel_links = set()
    for m in re.finditer(r"\[[^\]]+\]\(([^)]+)\)", body):
        target = m.group(1).strip().split("#")[0]
        if not target or target.startswith(("http://", "https://", "mailto:")):
            continue
        # Ignore explicit template placeholders such as [title](link) or [x](<path>).
        if (target.startswith("<") and target.endswith(">")) or re.fullmatch(
            r"(?:link|url|path|file|ticket|issue|id|example)", target, re.I
        ):
            continue
        rel_links.add(target)
        resolved = (skill_dir / target).resolve()
        if not resolved.is_relative_to(skill_dir):
            errors.append(f"Reference escapes skill directory: '{target}'")
        elif not resolved.exists():
            errors.append(f"Broken relative reference in SKILL.md: '{target}'")

    for m in re.finditer(r"`((?:references|scripts|assets)/[A-Za-z0-9_./-]+)`", body):
        target = m.group(1)
        rel_links.add(target)
        resolved = (skill_dir / target).resolve()
        if not resolved.is_relative_to(skill_dir):
            errors.append(f"Backtick reference escapes skill directory: '{target}'")
        elif not resolved.exists():
            errors.append(f"Broken backtick file reference in SKILL.md: '{target}'")

    checks["references_exist"] = not any("Broken" in e for e in errors)

    # Portable bundles must not contain symlinks that can escape the skill root.
    for f in sorted(skill_dir.rglob("*")):
        if f.is_symlink():
            errors.append(
                f"Symlink is not allowed in portable skill bundles: '{f.relative_to(skill_dir)}'"
            )

    # Check orphaned bundle files
    orphans: list[str] = []
    for f in sorted(skill_dir.rglob("*")):
        if f.is_file() and f.name != "SKILL.md" and "__pycache__" not in f.parts:
            rel = f.relative_to(skill_dir).as_posix()
            if rel not in rel_links and rel not in body:
                orphans.append(rel)
    checks["no_orphaned_files"] = len(orphans) == 0
    if orphans:
        warnings.append(f"Unreferenced bundle file(s): {', '.join(orphans)}")

    # Syntax-check Python and JS code blocks and bundled scripts
    syntax_ok = True
    for lang, code in extract_code_blocks(body):
        if lang in ("python", "py"):
            try:
                ast.parse(code)
            except SyntaxError as exc:
                if "# pseudocode" not in code.lower():
                    errors.append(f"Python syntax error in SKILL.md code block: {exc}")
                    syntax_ok = False
        elif lang in ("javascript", "js"):
            tmp_path: Path | None = None
            try:
                with tempfile.NamedTemporaryFile(
                    "w", suffix=".js", encoding="utf-8", delete=False
                ) as tmp:
                    tmp.write(code)
                    tmp_path = Path(tmp.name)
                proc = subprocess.run(
                    ["node", "--check", str(tmp_path)],
                    capture_output=True,
                    text=True,
                    encoding="utf-8",
                    errors="replace",
                )
                if proc.returncode != 0:
                    errors.append(
                        f"JS syntax error in SKILL.md code block: {proc.stderr.strip()}"
                    )
                    syntax_ok = False
            except FileNotFoundError:
                warnings.append(
                    "Skipped JS syntax check in SKILL.md: `node` not found on PATH"
                )
            finally:
                if tmp_path is not None and tmp_path.exists():
                    try:
                        tmp_path.unlink()
                    except OSError:
                        pass

    scripts_dir = skill_dir / "scripts"
    if scripts_dir.is_dir():
        for py_file in sorted(scripts_dir.glob("*.py")):
            try:
                ast.parse(py_file.read_text(encoding="utf-8"))
            except SyntaxError as exc:
                errors.append(f"Python syntax error in {py_file.name}: {exc}")
                syntax_ok = False

    checks["code_syntax_valid"] = syntax_ok

    total_checks = max(len(checks), 1)
    passed_checks = sum(1 for v in checks.values() if v)
    score = round(passed_checks / total_checks, 4)
    if errors:
        score = min(score, 0.5)

    return {
        "skill_dir": str(skill_dir),
        "skill_name": name if isinstance(name, str) else None,
        "body_lines": len(body_lines),
        "valid": len(errors) == 0,
        "validation_score": score,
        "errors": errors,
        "warnings": warnings,
        "checks": checks,
    }


def _configure_stdio() -> None:
    for stream in (sys.stdout, sys.stderr):
        reconfigure = getattr(stream, "reconfigure", None)
        if callable(reconfigure):
            reconfigure(encoding="utf-8", errors="replace")


def main() -> int:
    _configure_stdio()
    if len(sys.argv) < 2:
        print("Usage: python3 validate_skill.py <skill_directory> [--json]")
        return 1

    skill_dir = Path(sys.argv[1]).resolve()
    as_json = "--json" in sys.argv[2:]
    result = validate_skill_dir(skill_dir)

    if as_json:
        print(json.dumps(result, indent=2, ensure_ascii=False))
    else:
        status = "PASS" if result["valid"] else "FAIL"
        print(
            f"[{status}] {result.get('skill_name') or skill_dir.name} "
            f"(validation_score={result['validation_score'] * 100:.1f}%, lines={result.get('body_lines', 0)})"
        )
        for err in result["errors"]:
            print(f"  ERROR: {err}")
        for warn in result["warnings"]:
            print(f"  WARN:  {warn}")

    return 0 if result["valid"] else 1


if __name__ == "__main__":
    sys.exit(main())
