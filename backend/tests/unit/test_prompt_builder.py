"""Unit tests for the Master Spec v1 prompt builder.

Tests verify:
  - Variable injection for all four tasks
  - Hindi language suffix appended
  - Bilingual language suffix appended
  - Missing task raises ValueError
  - Invalid style raises ValueError
  - Brace safety: literal braces in chunk text do not break the prompt
  - Context numbered as [C1], [C2], …
"""
from __future__ import annotations

import pytest

from edullm_pacer.generation.prompt_builder import (
    TASK_TYPES,
    TEACH_STYLES,
    build_task_prompt,
)


# ---------------------------------------------------------------------------
# Minimal stub chunk for testing without the full Chunk schema.
# ---------------------------------------------------------------------------


class _StubChunk:
    def __init__(self, text: str, chunk_id: str = "c1"):
        self.text = text
        self.chunk_id = chunk_id


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _chunks(n: int = 2) -> list[_StubChunk]:
    return [_StubChunk(f"This is context passage number {i}.", f"c{i}") for i in range(1, n + 1)]


# ---------------------------------------------------------------------------
# Task validation
# ---------------------------------------------------------------------------


class TestTaskValidation:
    def test_invalid_task_raises(self):
        with pytest.raises(ValueError, match="Unknown task"):
            build_task_prompt("quiz", _chunks(), "What is photosynthesis?")

    def test_all_valid_tasks_accepted(self):
        for task in TASK_TYPES:
            prompt = build_task_prompt(
                task, _chunks(), "topic",
                chapter="Ch1", subject="Science", grade="8",
                student_answer="some answer" if task == "feedback" else "",
            )
            assert isinstance(prompt, str)
            assert len(prompt) > 50

    def test_invalid_style_raises(self):
        with pytest.raises(ValueError, match="Unknown style"):
            build_task_prompt("teach", _chunks(), "question", style="lecture")

    def test_all_valid_styles_accepted(self):
        for style in TEACH_STYLES:
            prompt = build_task_prompt(
                "teach", _chunks(), "question",
                chapter="Ch1", style=style,
            )
            assert isinstance(prompt, str)


# ---------------------------------------------------------------------------
# Variable injection
# ---------------------------------------------------------------------------


class TestVariableInjection:
    def test_role_substituted_in_base(self):
        prompt = build_task_prompt(
            "teach", _chunks(), "question",
            role="a physics professor",
        )
        assert "a physics professor" in prompt

    def test_subject_substituted(self):
        prompt = build_task_prompt(
            "teach", _chunks(), "question",
            subject="Biology", chapter="Cell Division",
        )
        assert "Biology" in prompt

    def test_grade_substituted(self):
        prompt = build_task_prompt(
            "teach", _chunks(), "question",
            grade="10",
        )
        assert "10" in prompt

    def test_chapter_in_teach_prompt(self):
        prompt = build_task_prompt(
            "teach", _chunks(), "What is mitosis?",
            chapter="Cell Division",
        )
        assert "Cell Division" in prompt

    def test_minutes_in_lesson_plan(self):
        prompt = build_task_prompt(
            "lesson_plan", _chunks(), "topic",
            chapter="Ch1", minutes=50,
        )
        assert "50" in prompt

    def test_n_in_questions(self):
        prompt = build_task_prompt(
            "questions", _chunks(), "topic",
            chapter="Acids", n=7,
        )
        assert "7" in prompt

    def test_types_in_questions(self):
        prompt = build_task_prompt(
            "questions", _chunks(), "topic",
            chapter="Acids", types="SAQ",
        )
        assert "SAQ" in prompt

    def test_marks_in_feedback(self):
        prompt = build_task_prompt(
            "feedback", _chunks(), "What is osmosis?",
            marks="8", student_answer="Osmosis is movement of water.",
        )
        assert "8" in prompt

    def test_student_answer_in_feedback(self):
        answer_text = "Osmosis is the movement of water across a membrane."
        prompt = build_task_prompt(
            "feedback", _chunks(), "Define osmosis.",
            student_answer=answer_text, marks="4",
        )
        assert answer_text in prompt

    def test_style_instruction_in_teach(self):
        prompt = build_task_prompt(
            "teach", _chunks(), "question",
            style="socratic",
        )
        assert "probing" in prompt.lower() or "question" in prompt.lower()


# ---------------------------------------------------------------------------
# Context formatting
# ---------------------------------------------------------------------------


class TestContextFormatting:
    def test_chunks_numbered_c1_c2(self):
        prompt = build_task_prompt("teach", _chunks(3), "question")
        assert "[C1]" in prompt
        assert "[C2]" in prompt
        assert "[C3]" in prompt

    def test_chunk_text_included(self):
        chunks = [_StubChunk("Photosynthesis converts light into energy.")]
        prompt = build_task_prompt("teach", chunks, "question")
        assert "Photosynthesis" in prompt

    def test_empty_chunks_list_handled(self):
        prompt = build_task_prompt("teach", [], "question")
        assert isinstance(prompt, str)


# ---------------------------------------------------------------------------
# Brace safety
# ---------------------------------------------------------------------------


class TestBraceSafety:
    def test_braces_in_chunk_do_not_raise(self):
        # Math notation with braces must not cause a str.format() error.
        chunks = [_StubChunk("Let f(x) = {x | x > 0} be the set of positive reals.")]
        prompt = build_task_prompt("teach", chunks, "What is a set?")
        assert "{x | x > 0}" in prompt

    def test_braces_in_query_do_not_raise(self):
        chunks = _chunks(1)
        # Query may also contain braces (e.g. maths questions).
        prompt = build_task_prompt("teach", chunks, "If {a, b, c} = {1,2,3}, what is a?")
        assert isinstance(prompt, str)

    def test_braces_in_rubric_do_not_raise(self):
        chunks = _chunks(1)
        prompt = build_task_prompt(
            "feedback", chunks, "question",
            student_answer="answer",
            rubric="Award {marks} for each correct point.",
        )
        assert isinstance(prompt, str)


# ---------------------------------------------------------------------------
# Language modules
# ---------------------------------------------------------------------------


class TestLanguageModule:
    def test_hindi_suffix_added(self):
        prompt = build_task_prompt(
            "teach", _chunks(), "question",
            language="hi", grade="8",
        )
        assert "हिंदी" in prompt

    def test_bilingual_suffix_added(self):
        prompt = build_task_prompt(
            "teach", _chunks(), "question",
            language="bilingual", grade="9",
        )
        assert "हिंदी" in prompt

    def test_english_has_no_hindi_suffix(self):
        prompt = build_task_prompt(
            "teach", _chunks(), "question",
            language="en",
        )
        assert "हिंदी" not in prompt
