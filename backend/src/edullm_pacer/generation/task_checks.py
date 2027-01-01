"""Automatic quality checks for task outputs.

Three checks run after generation:
  citation_check  - all [Cn] references in answer exist in the context
  timing_check    - lesson plan segment durations sum to the target minutes
  mcq_check       - each MCQ has 4 distinct options and a valid answer_key

Each check returns a dict with keys "passed" (bool) and "details" (str).
"""
from __future__ import annotations

import json
import re
from typing import Any


def citation_check(answer: str, num_chunks: int) -> dict[str, Any]:
    """Verify every [Cn] citation references an actual chunk.

    Args:
        answer:     Raw answer text.
        num_chunks: Number of context chunks (C1 … C{num_chunks}).

    Returns:
        {"passed": bool, "details": str, "invalid": list[str]}
    """
    cited = set(re.findall(r"\[C(\d+)\]", answer))
    invalid = [f"C{n}" for n in sorted(cited, key=int) if int(n) < 1 or int(n) > num_chunks]
    if invalid:
        return {
            "passed": False,
            "details": f"Answer cites non-existent chunks: {invalid}",
            "invalid": invalid,
        }
    return {"passed": True, "details": f"All citations valid (num_chunks={num_chunks})", "invalid": []}


# Match "X minutes" / "X min" / "Xmin" with optional label before it
_DURATION_RE = re.compile(r"\b(\d+)\s*(?:minutes?|mins?)\b", re.IGNORECASE)


def timing_check(answer: str, target_minutes: int) -> dict[str, Any]:
    """Verify that the lesson plan durations sum to the target.

    Extracts all numbers followed by "minutes" / "min" in the answer
    and checks their sum.

    Args:
        answer:         Lesson plan text.
        target_minutes: Expected total duration.

    Returns:
        {"passed": bool, "details": str, "found_total": int}
    """
    durations = [int(m) for m in _DURATION_RE.findall(answer)]
    total = sum(durations)

    # Heuristic: the target may appear in the plan heading (e.g. "40 minutes").
    # Remove one occurrence of the target itself to avoid double-counting.
    if durations.count(target_minutes) > 0:
        # Subtract target from total once to discount the heading mention.
        adjusted = total - target_minutes
        if adjusted == target_minutes:
            return {
                "passed": True,
                "details": f"Segment durations sum to {target_minutes} minutes (after removing heading).",
                "found_total": adjusted,
            }

    if total == target_minutes:
        return {
            "passed": True,
            "details": f"Segment durations sum to {target_minutes} minutes.",
            "found_total": total,
        }

    return {
        "passed": False,
        "details": (
            f"Segment durations sum to {total} minutes but target is {target_minutes}. "
            f"Found durations: {durations}"
        ),
        "found_total": total,
    }


def mcq_check(questions_json: str) -> dict[str, Any]:
    """Validate MCQ structure in a questions-task JSON output.

    Rules:
    - Each MCQ must have exactly 4 options.
    - All 4 options must be distinct.
    - answer_key must be one of A, B, C, D.

    Args:
        questions_json: Raw JSON string from the model.

    Returns:
        {"passed": bool, "details": str, "errors": list[str]}
    """
    errors: list[str] = []

    try:
        data = json.loads(questions_json)
    except json.JSONDecodeError as exc:
        return {"passed": False, "details": f"Invalid JSON: {exc}", "errors": [str(exc)]}

    if not isinstance(data, list):
        return {
            "passed": False,
            "details": "Expected a JSON array at the top level.",
            "errors": ["Top-level structure is not a list"],
        }

    for idx, item in enumerate(data):
        if not isinstance(item, dict):
            errors.append(f"Item {idx}: not a dict")
            continue
        if item.get("type") != "MCQ":
            continue
        options = item.get("options", [])
        answer_key = item.get("answer_key", "")

        if len(options) != 4:
            errors.append(f"Item {idx}: expected 4 options, got {len(options)}")
        elif len(set(options)) != 4:
            errors.append(f"Item {idx}: options are not all distinct: {options}")

        if answer_key not in ("A", "B", "C", "D"):
            errors.append(f"Item {idx}: answer_key '{answer_key}' is not A/B/C/D")

    if errors:
        return {"passed": False, "details": "; ".join(errors), "errors": errors}
    return {"passed": True, "details": "All MCQ items valid.", "errors": []}


def run_checks(
    task: str,
    answer: str,
    num_chunks: int,
    *,
    target_minutes: int | None = None,
) -> dict[str, dict[str, Any]]:
    """Run applicable checks for a task and return a results dict.

    Args:
        task:           Task type ("teach", "lesson_plan", "questions", "feedback").
        answer:         Model output text (or JSON string for questions).
        num_chunks:     Number of context chunks used.
        target_minutes: Expected lesson duration (lesson_plan only).

    Returns:
        Dict mapping check name → result dict.
    """
    results: dict[str, dict[str, Any]] = {}

    # Citation check runs for every task except questions (JSON output has source_ids).
    if task != "questions":
        results["citation"] = citation_check(answer, num_chunks)

    if task == "lesson_plan" and target_minutes is not None:
        results["timing"] = timing_check(answer, target_minutes)

    if task == "questions":
        results["mcq"] = mcq_check(answer)

    return results
