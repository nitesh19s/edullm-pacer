"""Unit tests for task_checks module.

Tests verify:
  - citation_check: valid refs pass, out-of-range refs fail
  - timing_check: exact sum passes, wrong sum fails, heading-discount logic
  - mcq_check: 4 distinct options + valid key pass; violations fail
  - run_checks: dispatches correct checks per task
"""
from __future__ import annotations

import json

import pytest

from edullm_pacer.generation.task_checks import (
    citation_check,
    mcq_check,
    run_checks,
    timing_check,
)


# ---------------------------------------------------------------------------
# citation_check
# ---------------------------------------------------------------------------


class TestCitationCheck:
    def test_valid_citations_pass(self):
        answer = "The process [C1] involves energy transfer [C2]."
        result = citation_check(answer, num_chunks=3)
        assert result["passed"] is True
        assert result["invalid"] == []

    def test_citation_at_boundary_passes(self):
        answer = "See [C5] for details."
        result = citation_check(answer, num_chunks=5)
        assert result["passed"] is True

    def test_out_of_range_citation_fails(self):
        answer = "As shown in [C6]."
        result = citation_check(answer, num_chunks=5)
        assert result["passed"] is False
        assert "C6" in result["invalid"]

    def test_zero_index_citation_fails(self):
        answer = "See [C0] and [C1]."
        result = citation_check(answer, num_chunks=3)
        assert result["passed"] is False
        assert "C0" in result["invalid"]

    def test_no_citations_passes(self):
        answer = "The answer is 42."
        result = citation_check(answer, num_chunks=3)
        assert result["passed"] is True

    def test_multiple_invalid_all_reported(self):
        answer = "Sources [C10] and [C11] are cited."
        result = citation_check(answer, num_chunks=5)
        assert result["passed"] is False
        assert len(result["invalid"]) == 2


# ---------------------------------------------------------------------------
# timing_check
# ---------------------------------------------------------------------------


class TestTimingCheck:
    def test_exact_sum_passes(self):
        # 10 + 20 + 10 = 40 minutes
        answer = "Introduction: 10 minutes\nMain: 20 minutes\nReview: 10 minutes"
        result = timing_check(answer, target_minutes=40)
        assert result["passed"] is True

    def test_wrong_sum_fails(self):
        answer = "Part 1: 20 minutes\nPart 2: 15 minutes"
        result = timing_check(answer, target_minutes=40)
        assert result["passed"] is False

    def test_heading_discount(self):
        # Heading says "40 minutes", segments sum to 40 as well → with discount = 40 segments.
        answer = "Lesson (40 minutes)\n\nIntro: 10 minutes\nContent: 20 minutes\nWrap: 10 minutes"
        result = timing_check(answer, target_minutes=40)
        assert result["passed"] is True

    def test_min_abbreviation_accepted(self):
        answer = "Task 1: 15 min\nTask 2: 25 min"
        result = timing_check(answer, target_minutes=40)
        assert result["passed"] is True

    def test_case_insensitive(self):
        answer = "Phase A: 20 MINUTES\nPhase B: 20 MINUTES"
        result = timing_check(answer, target_minutes=40)
        assert result["passed"] is True


# ---------------------------------------------------------------------------
# mcq_check
# ---------------------------------------------------------------------------


def _mcq_json(options=None, answer_key="A", q_type="MCQ"):
    return json.dumps([{
        "type": q_type,
        "question": "What is photosynthesis?",
        "options": options or ["A. Process 1", "B. Process 2", "C. Process 3", "D. Process 4"],
        "answer_key": answer_key,
        "marks": 1,
        "source_ids": ["C1"],
    }])


class TestMCQCheck:
    def test_valid_mcq_passes(self):
        result = mcq_check(_mcq_json())
        assert result["passed"] is True
        assert result["errors"] == []

    def test_wrong_option_count_fails(self):
        result = mcq_check(_mcq_json(options=["A. x", "B. y", "C. z"]))
        assert result["passed"] is False
        assert any("4 options" in e for e in result["errors"])

    def test_duplicate_options_fail(self):
        result = mcq_check(_mcq_json(options=["A. x", "A. x", "C. z", "D. w"]))
        assert result["passed"] is False
        assert any("distinct" in e for e in result["errors"])

    def test_invalid_answer_key_fails(self):
        result = mcq_check(_mcq_json(answer_key="E"))
        assert result["passed"] is False
        assert any("answer_key" in e for e in result["errors"])

    def test_non_mcq_items_skipped(self):
        data = json.dumps([{
            "type": "SAQ",
            "question": "Explain X.",
            "model_answer": "X is ...",
            "marks": 2,
            "source_ids": ["C1"],
        }])
        result = mcq_check(data)
        assert result["passed"] is True

    def test_invalid_json_fails(self):
        result = mcq_check("not json at all")
        assert result["passed"] is False
        assert "JSON" in result["details"]

    def test_non_list_top_level_fails(self):
        result = mcq_check(json.dumps({"type": "MCQ"}))
        assert result["passed"] is False

    def test_multiple_mcq_one_bad(self):
        data = json.dumps([
            {
                "type": "MCQ",
                "question": "Q1",
                "options": ["A. a", "B. b", "C. c", "D. d"],
                "answer_key": "A",
                "marks": 1,
                "source_ids": ["C1"],
            },
            {
                "type": "MCQ",
                "question": "Q2",
                "options": ["A. a", "B. b", "C. c"],  # only 3
                "answer_key": "B",
                "marks": 1,
                "source_ids": ["C2"],
            },
        ])
        result = mcq_check(data)
        assert result["passed"] is False
        assert len(result["errors"]) == 1


# ---------------------------------------------------------------------------
# run_checks
# ---------------------------------------------------------------------------


class TestRunChecks:
    def test_teach_runs_citation_only(self):
        result = run_checks("teach", "Answer with [C1] cited.", num_chunks=3)
        assert "citation" in result
        assert "timing" not in result
        assert "mcq" not in result

    def test_lesson_plan_runs_citation_and_timing(self):
        answer = "Intro: 20 minutes\nMain: 20 minutes"
        result = run_checks("lesson_plan", answer, num_chunks=2, target_minutes=40)
        assert "citation" in result
        assert "timing" in result
        assert "mcq" not in result

    def test_questions_runs_mcq_only(self):
        result = run_checks("questions", _mcq_json(), num_chunks=5)
        assert "mcq" in result
        assert "citation" not in result
        assert "timing" not in result

    def test_feedback_runs_citation_only(self):
        result = run_checks("feedback", "Great answer [C2].", num_chunks=3)
        assert "citation" in result
        assert "mcq" not in result
        assert "timing" not in result
