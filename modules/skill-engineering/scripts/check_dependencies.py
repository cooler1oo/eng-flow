#!/usr/bin/env python3
"""Check external skill dependencies declared in contracts/external-dependencies.json.

Produces deterministic per-dependency status:
  - AVAILABLE
  - MISSING_REQUIRED
  - MISSING_OPTIONAL
  - NOT_CHECKED

Blocks features whose required external skills are missing rather than failing
silently at runtime.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any


def check_dependencies(
    manifest_path: Path,
    installed_skills: set[str] | None = None,
    feature_filter: str | None = None,
) -> dict[str, Any]:
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    deps = manifest.get("external_dependencies", [])
    results = []
    blocked_features = []

    for dep in deps:
        name = dep["name"]
        required_for_feature = bool(dep.get("required_for_feature", False))
        feature = dep.get("applicable_feature", "")
        if feature_filter and feature_filter.lower() not in feature.lower():
            continue

        if installed_skills is None:
            status = "NOT_CHECKED"
        elif name in installed_skills:
            status = "AVAILABLE"
        elif required_for_feature:
            status = "MISSING_REQUIRED"
            blocked_features.append(
                {
                    "feature": feature,
                    "missing_skill": name,
                    "called_by": dep.get("called_by", []),
                    "actionable_remediation": dep.get("missing_strategy", ""),
                }
            )
        else:
            status = "MISSING_OPTIONAL"

        results.append(
            {
                "name": name,
                "called_by": dep.get("called_by", []),
                "required_for_feature": required_for_feature,
                "applicable_feature": feature,
                "status": status,
                "missing_strategy": dep.get("missing_strategy", ""),
                "safe_alternative": dep.get("safe_alternative"),
            }
        )

    if installed_skills is None:
        overall = "NOT_CHECKED"
    elif blocked_features:
        overall = "BLOCKED_FEATURES_PRESENT"
    else:
        overall = "READY"

    return {
        "manifest": str(manifest_path),
        "overall_status": overall,
        "dependencies": results,
        "blocked_features": blocked_features,
    }


def _load_installed_from_dir(skills_dir: Path) -> set[str]:
    names: set[str] = set()
    for skill_md in skills_dir.rglob("SKILL.md"):
        for line in skill_md.read_text(encoding="utf-8").splitlines()[:25]:
            if line.startswith("name:"):
                val = line.split(":", 1)[1].strip().strip('"').strip("'")
                if val:
                    names.add(val)
                break
    return names


def _configure_stdio() -> None:
    for stream in (sys.stdout, sys.stderr):
        reconfigure = getattr(stream, "reconfigure", None)
        if callable(reconfigure):
            reconfigure(encoding="utf-8", errors="replace")


def main() -> int:
    _configure_stdio()
    parser = argparse.ArgumentParser(
        description="Verify external skill dependencies before deployment or feature execution."
    )
    parser.add_argument(
        "manifest", type=Path, help="Path to contracts/external-dependencies.json"
    )
    parser.add_argument(
        "--installed",
        default=None,
        help="Comma-separated list of installed external skill names (empty string means none installed)",
    )
    parser.add_argument(
        "--skills-dir",
        type=Path,
        default=None,
        help="Optional directory to scan for installed SKILL.md names",
    )
    parser.add_argument(
        "--feature",
        default=None,
        help="Optional feature name substring to check",
    )
    args = parser.parse_args()

    if not args.manifest.is_file():
        print(f"Manifest not found: {args.manifest}", file=sys.stderr)
        return 1

    installed: set[str] | None = None
    if args.installed is not None or args.skills_dir is not None:
        installed = set()
        if args.installed:
            installed.update(s.strip() for s in args.installed.split(",") if s.strip())
        if args.skills_dir and args.skills_dir.is_dir():
            installed.update(_load_installed_from_dir(args.skills_dir))

    report = check_dependencies(
        args.manifest, installed_skills=installed, feature_filter=args.feature
    )
    print(json.dumps(report, indent=2, ensure_ascii=False))
    if report["overall_status"] == "BLOCKED_FEATURES_PRESENT":
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
