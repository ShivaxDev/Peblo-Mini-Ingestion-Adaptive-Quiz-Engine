from __future__ import annotations

from typing import List, Optional

from sqlalchemy import select
from sqlalchemy.orm import Session

from .models import ContentChunk, DifficultyLevel, QuizQuestion, StudentProgress

_DIFFICULTY_ORDER = [DifficultyLevel.easy, DifficultyLevel.medium, DifficultyLevel.hard]


def select_questions(
    db: Session,
    *,
    topic: Optional[str] = None,
    grade: Optional[int] = None,
    subject: Optional[str] = None,
    difficulty: Optional[DifficultyLevel] = None,
    limit: int = 10,
) -> List[QuizQuestion]:
    """Return quiz questions filtered by any combination of metadata."""
    stmt = (
        select(QuizQuestion)
        .join(QuizQuestion.source_chunk)
        .order_by(QuizQuestion.id)
    )

    if topic:
        stmt = stmt.where(ContentChunk.topic == topic)
    if grade is not None:
        stmt = stmt.where(ContentChunk.grade == grade)
    if subject:
        stmt = stmt.where(ContentChunk.subject == subject)
    if difficulty is not None:
        stmt = stmt.where(QuizQuestion.difficulty == difficulty)

    stmt = stmt.limit(limit)
    return list(db.scalars(stmt).all())


def evaluate_answer(question: QuizQuestion, selected_answer: str) -> bool:
    """Case-insensitive, whitespace-normalised answer comparison."""
    return question.answer.strip().lower() == selected_answer.strip().lower()


def get_or_create_progress(
    db: Session,
    *,
    student_id: str,
    topic: str,
) -> StudentProgress:
    """Fetch existing progress row or create a new one at easy difficulty."""
    existing = db.scalars(
        select(StudentProgress).where(
            StudentProgress.student_id == student_id,
            StudentProgress.topic == topic,
        )
    ).first()
    if existing:
        return existing

    progress = StudentProgress(
        student_id=student_id,
        topic=topic,
        current_difficulty=DifficultyLevel.easy,
    )
    db.add(progress)
    db.flush()
    return progress


def adjust_difficulty(current: DifficultyLevel, *, is_correct: bool) -> DifficultyLevel:
    """
    Adaptive difficulty rule:
    - Correct answer  → move one step harder  (hard stays hard).
    - Wrong answer    → move one step easier  (easy stays easy).
    """
    idx = _DIFFICULTY_ORDER.index(current)
    if is_correct:
        return _DIFFICULTY_ORDER[min(idx + 1, len(_DIFFICULTY_ORDER) - 1)]
    return _DIFFICULTY_ORDER[max(idx - 1, 0)]

