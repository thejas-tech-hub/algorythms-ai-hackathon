"""Reproducible grading and report checks for the deployed interview incidents."""
from collections import Counter

import pytest

from app.data.repositories import CandidateRepository
from app.data.session_store import SessionStore
from app.models.adaptive import QuestionPlan
from app.models.common import DifficultyLevel
from app.models.interview import CandidateAnswer, InterviewSessionCreate
from app.services.answer_evidence import check_claims
from app.services.candidate_service import CandidateService
from app.services.interview_service import InterviewService


@pytest.fixture
def service():
    return InterviewService(SessionStore(), CandidateService(repository=CandidateRepository()))


SETUP = (
    "I install Python and VS Code, configure the Python extension and Pylance, "
    "then create and activate a virtual environment with python -m venv .venv. "
    "I select the interpreter because each project needs isolated dependencies. "
    "For example, I verify the Python executable path so packages go into the right environment."
)
WRONG = (
    "For my capstone project and final demo I would store every record only in a Python list. "
    "Because RAM keeps its contents after power loss, the data will survive any restart. "
    "For example, I would restart the server to recover the records. Compared with a database, "
    "this implementation removes all failure modes. Therefore I would skip testing and backups."
)


def grade(service, answer, criteria, topic="Python"):
    plan = QuestionPlan(plan_id="practice", competency_id="test",
                        target_difficulty=DifficultyLevel.FOUNDATIONAL, expected_criteria=criteria)
    return service._evaluate_answer(answer, plan, topic)


def test_reversing_meaning_changes_score(service):
    criteria = ["A list is mutable", "A tuple is immutable"]
    good = grade(service, "A list is mutable and a tuple is immutable.", criteria)
    bad = grade(service, "A list is immutable and a tuple is mutable.", criteria)
    assert good.overall_score > 50 > bad.overall_score
    assert bad.misconceptions and not good.misconceptions
    assert not any(item.demonstrated for item in bad.evidence)


@pytest.mark.parametrize("answer", [
    "RAM does not retain data after power loss.",
    "RAM stores data until power is lost.",
    "The claim that RAM retains data on power loss is false.",
    "Tuples are not mutable. Lists are mutable.",
    "A tuple is immutable, but can contain a mutable object.",
])
def test_correct_or_negated_claims_are_not_errors(answer):
    assert not check_claims(answer)


@pytest.mark.parametrize("answer", [WRONG, "Data stored only in RAM survives a reboot.",
                                    "A tuple is mutable.", "Lists are immutable."])
def test_detects_known_errors(answer):
    assert check_claims(answer)


def test_fluent_off_topic_answer_cannot_pass(service):
    answer = "For example, when I run a server I check latency because it affects quality. " * 8
    result = grade(service, answer, ["Configure Pylance", "Install Python", "Create a virtual environment"])
    assert result.evidence_score == 0
    assert result.overall_score < 25 and result.follow_up_needed


def test_copying_question_is_not_evidence(service):
    session = service.create_session(InterviewSessionCreate(candidate_id="CAND-001"))
    updated = service.submit_answer(session.session_id, CandidateAnswer(answer=session.current_question))
    assert updated.metadata["last_evaluation"]["overall_score"] == 0


def test_bad_claim_and_follow_up(service):
    session = service.create_session(InterviewSessionCreate(candidate_id="CAND-001"))
    updated = service.submit_answer(session.session_id, CandidateAnswer(answer=WRONG))
    evaluation = updated.metadata["last_evaluation"]
    assert evaluation["overall_score"] < 35 and evaluation["misconceptions"]
    assert evaluation["depth_reasoning_score"] < 40
    assert "power loss" in updated.current_question
    assert updated.current_topic == session.current_topic
    assert updated.metadata["active_question_plan"]["expected_criteria"] == session.metadata["active_question_plan"]["expected_criteria"]


def test_report_uses_answered_topics_and_disjoint_feedback(service):
    session = service.create_session(InterviewSessionCreate(candidate_id="CAND-001"))
    topics = {}
    counts = Counter()
    answers = [SETUP, "I don't know.", (
        "First I install Ollama and download a local coding model using ollama pull. "
        "I verify the model works through the Ollama CLI, then connect VS Code using Cline. "
        "For example, I run a coding task because I need to check the result. "
        "A smaller model reduces latency but may miss important details."
    ), WRONG, "I do not know."]
    for answer in answers:
        plan = session.metadata["active_question_plan"]
        topics[plan["competency_id"]] = session.current_topic
        counts[plan["competency_id"]] += 1
        session = service.submit_answer(session.session_id, CandidateAnswer(answer=answer))
        assert "Did not address" not in session.current_question
        assert "No clear evidence" not in session.current_question
        assert not set(session.metadata["last_evaluation"]["weaknesses"]).intersection(
            session.metadata["active_question_plan"]["expected_criteria"])
    summary = service.end_session(session.session_id)
    assert len(topics) >= 2
    assert summary.responses_evaluated == sum(counts.values())
    assert summary.total_questions == len(answers) + 1
    assert summary.topics_covered == list(topics.values())
    assert summary.competencies_assessed == len(topics)
    assert {cs["competency_id"]: cs["name"] for cs in summary.competency_scores} == topics
    for cs in summary.competency_scores:
        assert cs["evidence_count"] == counts[cs["competency_id"]]
    sections = summary.detailed_feedback.split("\n\n")
    strong = next((s for s in sections if s.startswith("STRONGEST")), "")
    weak = next((s for s in sections if s.startswith("AREAS")), "")
    assert strong and weak
    for title in topics.values():
        assert not (title in strong and title in weak)
    assert "Missing concept: Install Ollama and download a local coding model" not in summary.areas_for_improvement


@pytest.mark.parametrize("correction,resolved", [
    ("RAM loses data after power loss. I save records to disk before acknowledging a write.", True),
    ("A list is mutable. I can add another record.", False),
])
def test_explicit_correction_clears_warning_but_keeps_raw_evaluation(service, correction, resolved):
    session = service.create_session(InterviewSessionCreate(candidate_id="CAND-001"))
    session = service.submit_answer(session.session_id, CandidateAnswer(answer=WRONG))
    session = service.submit_answer(session.session_id, CandidateAnswer(answer=correction))
    assert session.metadata["evaluation_history"][0]["misconceptions"]
    report = service.end_session(session.session_id)
    assert ("Ordinary RAM" not in report.detailed_feedback) == resolved
    assert ("Reconsider the assumption in the answer" not in report.areas_for_improvement) == resolved


def test_refusing_steps_is_not_evidence(service):
    session = service.create_session(InterviewSessionCreate(candidate_id="CAND-001"))
    reply = ("I would never install VS Code or Python. I would not configure the Python "
             "extension and Pylance. I would not create and activate a virtual environment.")
    result = service.submit_answer(session.session_id, CandidateAnswer(answer=reply))
    assert result.metadata["last_evaluation"]["evidence_score"] == 0


def test_concise_answer_can_demonstrate_a_specific_setup_step(service):
    session = service.create_session(InterviewSessionCreate(candidate_id="CAND-001"))
    result = service.submit_answer(session.session_id, CandidateAnswer(answer="I install VS Code and Python."))
    assert [item["demonstrated"] for item in result.metadata["last_evaluation"]["evidence"]] == [
        True, False, False,
    ]
