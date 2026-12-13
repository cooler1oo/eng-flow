#!/usr/bin/env python3
"""Deterministic Tessl-rubric Review scorer.

Combines deterministic validation_score (weight 0.2) with independent judge
dimension scores for description (weight 0.4) and content (weight 0.4) using
local adaptations of Tessl default-skill-review rubrics, producing an exact
0-100 score and local project policy gate verdict (threshold >= 85).
"""

from __future__ import annotations

import json
import sys
from pathlib import Path


def compute_judge(rubric: dict, judge_scores: dict) -> dict:
    scale_min = rubric["scale"]["min"]
    scale_max = rubric["scale"]["max"]
    dims = rubric["dimensions"]

    weighted = 0.0
    breakdown = {}
    for d in dims:
        did = d["id"]
        if did not in judge_scores:
            raise ValueError(f"Missing dimension '{did}' in judge scores")
        entry = judge_scores[did]
        score = float(entry["score"] if isinstance(entry, dict) else entry)
        if not (scale_min <= score <= scale_max):
            raise ValueError(
                f"Score {score} for '{did}' outside [{scale_min}, {scale_max}]"
            )
        weighted += score * d["weight"]
        breakdown[did] = {
            "score": score,
            "weight": d["weight"],
            "reasoning": entry.get("reasoning", "") if isinstance(entry, dict) else "",
        }

    normalized = (weighted - scale_min) / (scale_max - scale_min)
    return {
        "scale": {"min": scale_min, "max": scale_max},
        "weightedScore": round(weighted, 4),
        "normalizedScore": round(normalized, 4),
        "score_100": round(normalized * 100, 1),
        "dimensions": breakdown,
    }


def _configure_stdio() -> None:
    for stream in (sys.stdout, sys.stderr):
        reconfigure = getattr(stream, "reconfigure", None)
        if callable(reconfigure):
            reconfigure(encoding="utf-8", errors="replace")


def main() -> int:
    _configure_stdio()
    if len(sys.argv) < 3:
        print(
            "Usage: python3 score_review.py <validation.json> <judge_eval.json> "
            "[--rubrics-dir <dir>] [--threshold 85]"
        )
        return 1

    val_path = Path(sys.argv[1])
    judge_path = Path(sys.argv[2])

    rubrics_dir = (
        Path(__file__).resolve().parent.parent
        / "skills"
        / "skill-optimizer"
        / "references"
    )
    threshold = 85.0
    args = sys.argv[3:]
    for i, arg in enumerate(args):
        if arg == "--rubrics-dir" and i + 1 < len(args):
            rubrics_dir = Path(args[i + 1])
        elif arg == "--threshold" and i + 1 < len(args):
            threshold = float(args[i + 1])

    config = json.loads((rubrics_dir / "config.json").read_text(encoding="utf-8"))
    desc_rubric = json.loads(
        (rubrics_dir / "rubrics" / "description.json").read_text(encoding="utf-8")
    )
    content_rubric = json.loads(
        (rubrics_dir / "rubrics" / "content.json").read_text(encoding="utf-8")
    )

    val_data = json.loads(val_path.read_text(encoding="utf-8"))
    judge_data = json.loads(judge_path.read_text(encoding="utf-8"))

    desc_res = compute_judge(desc_rubric, judge_data["description"]["scores"])
    content_res = compute_judge(content_rubric, judge_data["content"]["scores"])

    val_weight = config["validation_weight"]
    desc_weight = config["judges"]["description"]["weight"]
    content_weight = config["judges"]["content"]["weight"]

    val_norm = float(val_data["validation_score"])
    overall_norm = (
        val_norm * val_weight
        + desc_res["normalizedScore"] * desc_weight
        + content_res["normalizedScore"] * content_weight
    )
    overall_100 = round(overall_norm * 100, 1)
    critical_errors = len(val_data.get("errors", []))
    gate_pass = (overall_100 >= threshold) and (critical_errors == 0)

    out = {
        "skill_name": val_data.get("skill_name"),
        "overall_score": overall_100,
        "threshold": threshold,
        "critical_errors": critical_errors,
        "gate_pass": gate_pass,
        "components": {
            "validation": {
                "weight": val_weight,
                "normalizedScore": round(val_norm, 4),
                "score_100": round(val_norm * 100, 1),
                "errors": val_data.get("errors", []),
                "warnings": val_data.get("warnings", []),
            },
            "description": {
                "weight": desc_weight,
                **desc_res,
                "suggestions": judge_data["description"].get("suggestions", []),
            },
            "content": {
                "weight": content_weight,
                **content_res,
                "suggestions": judge_data["content"].get("suggestions", []),
            },
        },
    }
    print(json.dumps(out, indent=2, ensure_ascii=False))
    return 0 if gate_pass else 2


if __name__ == "__main__":
    sys.exit(main())
