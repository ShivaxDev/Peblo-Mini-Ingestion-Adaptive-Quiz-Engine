from __future__ import annotations

from typing import List, Optional

from pydantic import BaseModel, Field

from .models import DifficultyLevel, QuestionType


# ---------------------------------------------------------------------------
# Ingest
# ---------------------------------------------------------------------------

class ChunkOut(BaseModel):
    chunk_id: str          # e.g. "SRC_001_CH_00"
    source_id: str
    chunk_index: int
    grade: Optional[int] = None
    subject: Optional[str] = None
    topic: Optional[str] = None
    text: str

    model_config = {"from_attributes": True}


class IngestResponse(BaseModel):
    source_id: str
    title: str
    total_chunks: int
    chunks: List[ChunkOut]


# ---------------------------------------------------------------------------
# Source listing
# ---------------------------------------------------------------------------

class SourceOut(BaseModel):
    id: str
    title: str
    grade: Optional[int] = None
    subject: Optional[str] = None
    topic: Optional[str] = None
    total_chunks: int
    created_at: str


# ---------------------------------------------------------------------------
# Quiz generation
# ---------------------------------------------------------------------------

class GenerateQuizRequest(BaseModel):
    source_id: str
    max_questions_per_chunk: int = Field(default=5, ge=1, le=20)


# ---------------------------------------------------------------------------
# Quiz retrieval  (answer is intentionally hidden)
# ---------------------------------------------------------------------------

class QuizQuestionOut(BaseModel):
    """Public-facing question — correct answer is NOT included."""
    id: int
    question: str
    type: QuestionType
    options: Optional[List[str]] = None
    difficulty: DifficultyLevel
    source_chunk_id: int

    model_config = {"from_attributes": True}


class QuizListResponse(BaseModel):
    total: int
    questions: List[QuizQuestionOut]


# ---------------------------------------------------------------------------
# Answer submission
# ---------------------------------------------------------------------------

class SubmitAnswerRequest(BaseModel):
    student_id: str = Field(..., min_length=1, examples=["S001"])
    question_id: int = Field(..., examples=[12])
    selected_answer: str = Field(..., min_length=1, examples=["3"])


class SubmitAnswerResponse(BaseModel):
    is_correct: bool
    correct_answer: str
    question_id: int
    student_id: str
    previous_difficulty: DifficultyLevel
    next_difficulty: DifficultyLevel


# ---------------------------------------------------------------------------
# Student progress
# ---------------------------------------------------------------------------

class StudentProgressOut(BaseModel):
    student_id: str
    topic: str
    current_difficulty: DifficultyLevel
    updated_at: str


class StudentProgressListResponse(BaseModel):
    student_id: str
    progress: List[StudentProgressOut]

