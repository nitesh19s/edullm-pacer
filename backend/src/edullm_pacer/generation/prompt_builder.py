"""EduLLM Master Spec v1 prompt builder.

Loads modular prompt files from prompts/v1/ and assembles a single prompt
string ready for generator.generate().

Design constraints:
- Context is inserted via plain string replacement (not str.format) so that
  brace characters in NCERT text (e.g. maths notation) cannot cause errors.
- All other variables are also inserted by plain replacement, longest key
  first, to avoid partial-match issues.
- Frozen at v1; any wording change must go in prompts/v2/.
"""
from __future__ import annotations

from pathlib import Path
from typing import Any

_PROMPTS_DIR = Path(__file__).parents[4] / "prompts" / "v1"
VERSION = "v1"

TASK_TYPES: frozenset[str] = frozenset({"teach", "lesson_plan", "questions", "feedback"})
TEACH_STYLES: frozenset[str] = frozenset({"direct", "socratic", "story"})

_STYLE_INSTRUCTIONS: dict[str, str] = {
    "direct": (
        "Answer the question directly and clearly, using precise language "
        "appropriate for the student's level. Present information in a logical order."
    ),
    "socratic": (
        "Guide the student toward the answer using a sequence of probing questions. "
        "Let them reason through each step rather than giving the answer immediately. "
        "Acknowledge correct reasoning before moving on."
    ),
    "story": (
        "Open with a short, relatable story or analogy drawn from everyday Indian life "
        "to introduce the concept. Then connect it formally to the topic and explain clearly."
    ),
}


def _load(name: str) -> str:
    path = _PROMPTS_DIR / name
    if not path.exists():
        raise FileNotFoundError(f"Prompt file not found: {path}")
    return path.read_text(encoding="utf-8")


def _fill(template: str, variables: dict[str, str]) -> str:
    """Replace {key} placeholders with values using plain string replacement.

    Processes keys longest-first to prevent partial-name collisions.
    Does not use str.format() — safe for content with literal braces.
    """
    result = template
    for key in sorted(variables, key=len, reverse=True):
        value = variables[key]
        result = result.replace("{" + key + "}", value)
    return result


def _build_context(chunks: list[Any]) -> str:
    """Format retrieved chunks as numbered [C1]…[Cn] passages."""
    parts = []
    for i, chunk in enumerate(chunks, start=1):
        text = chunk.text.strip() if hasattr(chunk, "text") else str(chunk).strip()
        parts.append(f"[C{i}]\n{text}")
    return "\n\n".join(parts)


def build_task_prompt(
    task: str,
    chunks: list[Any],
    query: str,
    *,
    chapter: str = "",
    subject: str = "",
    grade: str = "",
    role: str = "an experienced teacher",
    language: str = "en",
    # teach
    style: str = "direct",
    # lesson_plan
    minutes: int = 40,
    size: str = "30",
    resources: str = "textbook, blackboard",
    # questions
    n: int = 5,
    types: str = "MCQ",
    difficulty: str = "medium",
    # feedback
    student_answer: str = "",
    marks: str = "5",
    rubric: str = "",
) -> str:
    """Assemble the full task prompt from modular prompt files.

    Args:
        task:           One of "teach", "lesson_plan", "questions", "feedback".
        chunks:         Retrieved Chunk objects (must have .text attribute).
        query:          Student question or topic.
        chapter:        Chapter / topic name for context.
        subject:        Subject name (e.g. "Science").
        grade:          Grade level (e.g. "8").
        role:           Teacher persona description.
        language:       "en", "hi", or "bilingual".
        style:          Teaching style for "teach" task.
        minutes:        Total lesson duration for "lesson_plan" task.
        size:           Class size for "lesson_plan" task.
        resources:      Available resources for "lesson_plan" task.
        n:              Number of questions for "questions" task.
        types:          Comma-separated question types (MCQ/SAQ/LAQ).
        difficulty:     Difficulty level for "questions" task.
        student_answer: Student's response for "feedback" task.
        marks:          Maximum marks for "feedback" task.
        rubric:         Marking rubric for "feedback" task.

    Returns:
        A single assembled prompt string.
    """
    if task not in TASK_TYPES:
        raise ValueError(f"Unknown task '{task}'. Must be one of {sorted(TASK_TYPES)}")
    if task == "teach" and style not in TEACH_STYLES:
        raise ValueError(f"Unknown style '{style}'. Must be one of {sorted(TEACH_STYLES)}")

    context_str = _build_context(chunks)

    # Build variable map for base template (insert context via plain replacement).
    base_vars: dict[str, str] = {
        "role": role or "an experienced teacher",
        "subject": subject or "the subject",
        "grade": grade or "the student's grade",
        "context": context_str,
    }

    # Build variable map for task template.
    task_vars: dict[str, str] = {
        "query": query,
        "chapter": chapter,
        "subject": subject or "the subject",
        "grade": grade or "the student's grade",
    }
    if task == "teach":
        task_vars["style"] = style
        task_vars["style_instruction"] = _STYLE_INSTRUCTIONS[style]
    elif task == "lesson_plan":
        task_vars["minutes"] = str(minutes)
        task_vars["size"] = str(size)
        task_vars["resources"] = resources
    elif task == "questions":
        task_vars["n"] = str(n)
        task_vars["types"] = types
        task_vars["difficulty"] = difficulty
    elif task == "feedback":
        task_vars["student_answer"] = student_answer
        task_vars["marks"] = str(marks)
        task_vars["rubric"] = rubric or "Award marks for accuracy, completeness, and clarity."

    base_body = _fill(_load("base.txt"), base_vars)
    task_body = _fill(_load(f"{task}.txt"), task_vars)

    parts = [base_body.rstrip(), "", task_body.strip()]

    if language in ("hi", "bilingual"):
        hindi_vars = {"grade": grade or ""}
        hindi_body = _fill(_load("hindi.txt"), hindi_vars)
        parts += ["", hindi_body.strip()]

    return "\n".join(parts)
