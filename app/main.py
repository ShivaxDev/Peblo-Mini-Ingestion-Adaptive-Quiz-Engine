from __future__ import annotations

import logging
import os
import tempfile
from contextlib import asynccontextmanager
from typing import Generator, List, Optional

from dotenv import load_dotenv
from fastapi import Depends, FastAPI, File, Form, HTTPException, UploadFile
from fastapi.openapi.docs import get_swagger_ui_html
from fastapi.openapi.utils import get_openapi
from fastapi.responses import HTMLResponse, JSONResponse, RedirectResponse
from fastapi.middleware.cors import CORSMiddleware
from sqlalchemy import select
from sqlalchemy.orm import Session

from .db import get_session, init_db
from .ingestion import extract_and_chunk_pdf
from .llm import LLMClient
from .models import (
    ContentChunk,
    DifficultyLevel,
    QuizQuestion,
    SourceDocument,
    StudentAnswer,
)
from .quiz_service import (
    adjust_difficulty,
    evaluate_answer,
    get_or_create_progress,
    select_questions,
)
from .models import StudentProgress
from .schemas import (
    ChunkOut,
    GenerateQuizRequest,
    IngestResponse,
    QuizListResponse,
    QuizQuestionOut,
    SourceOut,
    StudentProgressListResponse,
    StudentProgressOut,
    SubmitAnswerRequest,
    SubmitAnswerResponse,
)

load_dotenv()

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s  %(levelname)-8s  %(name)s  %(message)s",
)
logger = logging.getLogger(__name__)


# ---------------------------------------------------------------------------
# App factory
# ---------------------------------------------------------------------------

@asynccontextmanager
async def lifespan(app: FastAPI):
    """Run init_db on startup; nothing special on shutdown."""
    logger.info("Starting up – initialising database…")
    init_db()
    yield
    logger.info("Shutting down.")


app = FastAPI(
    title="Peblo Quiz Engine",
    version="1.0.0",
    description="""## 🎓 Peblo AI — Mini Content Ingestion + Adaptive Quiz Engine

A backend system that ingests educational PDFs, generates quiz questions using an LLM,
and serves adaptive quizzes based on each student's performance.

---

### 🚀 Quick Start Flow
1. **`POST /ingest`** — Upload a PDF with grade/subject/topic metadata
2. **`POST /generate-quiz`** — Generate MCQ / True-False / Fill-in-the-blank questions via LLM
3. **`GET /quiz`** — Retrieve questions (pass `student_id` for adaptive difficulty)
4. **`POST /submit-answer`** — Submit answer; difficulty auto-adjusts
5. **`GET /student/{id}/progress`** — View per-topic difficulty progression

---

### 📚 PDF Sources Included
| File | Grade | Subject | Topic |
|---|---|---|---|
| `peblo_pdf_grade1_math_numbers.pdf` | 1 | Math | Numbers & Shapes |
| `peblo_pdf_grade3_science_plants_animals.pdf` | 3 | Science | Plants & Animals |
| `peblo_pdf_grade4_english_grammar.pdf` | 4 | English | Grammar & Vocabulary |

---

### 🔁 Adaptive Difficulty Logic
- ✅ Correct answer → difficulty increases (easy → medium → hard)
- ❌ Wrong answer → difficulty decreases (hard → medium → easy)
""",
    lifespan=lifespan,
    docs_url=None,
    redoc_url=None,
    openapi_url="/openapi.json",
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


# ---------------------------------------------------------------------------
# Dependency
# ---------------------------------------------------------------------------

def get_db() -> Generator[Session, None, None]:
    with get_session() as session:
        yield session


# ---------------------------------------------------------------------------
# Health
# ---------------------------------------------------------------------------

@app.get("/", include_in_schema=False)
def root() -> RedirectResponse:
    return RedirectResponse(url="/docs")


@app.get("/docs", include_in_schema=False)
async def custom_swagger_ui() -> HTMLResponse:
    return HTMLResponse("""
<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="UTF-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1.0" />
  <title>Peblo Quiz Engine — API Docs</title>
  <link rel="stylesheet" href="https://cdnjs.cloudflare.com/ajax/libs/swagger-ui/5.17.14/swagger-ui.min.css" />
  <style>
    * { box-sizing: border-box; margin: 0; padding: 0; }

    body {
      font-family: 'Segoe UI', system-ui, sans-serif;
      background: #f0f4ff;
      min-height: 100vh;
    }

    /* ── Top navbar ── */
    .navbar {
      background: linear-gradient(135deg, #1e3a8a 0%, #3b82f6 100%);
      color: white;
      padding: 0 32px;
      height: 64px;
      display: flex;
      align-items: center;
      justify-content: space-between;
      box-shadow: 0 2px 12px rgba(30,58,138,0.3);
      position: sticky;
      top: 0;
      z-index: 1000;
    }
    .navbar-brand {
      display: flex;
      align-items: center;
      gap: 12px;
    }
    .navbar-logo {
      width: 36px;
      height: 36px;
      background: white;
      border-radius: 8px;
      display: flex;
      align-items: center;
      justify-content: center;
      font-size: 20px;
    }
    .navbar-title { font-size: 20px; font-weight: 700; letter-spacing: -0.3px; }
    .navbar-subtitle { font-size: 13px; opacity: 0.75; margin-top: 1px; }
    .navbar-badge {
      background: rgba(255,255,255,0.2);
      border: 1px solid rgba(255,255,255,0.35);
      border-radius: 20px;
      padding: 4px 14px;
      font-size: 12px;
      font-weight: 600;
      letter-spacing: 0.5px;
    }

    /* ── Stats bar ── */
    .stats-bar {
      background: white;
      border-bottom: 1px solid #e2e8f0;
      padding: 14px 32px;
      display: flex;
      gap: 32px;
      flex-wrap: wrap;
    }
    .stat {
      display: flex;
      align-items: center;
      gap: 8px;
      font-size: 13px;
      color: #475569;
    }
    .stat-dot {
      width: 8px; height: 8px;
      border-radius: 50%;
    }
    .stat-dot.green  { background: #22c55e; }
    .stat-dot.blue   { background: #3b82f6; }
    .stat-dot.purple { background: #a855f7; }
    .stat-dot.orange { background: #f97316; }
    .stat strong { color: #1e293b; }

    /* ── Flow guide ── */
    .flow-section {
      margin: 24px 32px 0;
      background: white;
      border-radius: 12px;
      border: 1px solid #e2e8f0;
      overflow: hidden;
    }
    .flow-header {
      background: linear-gradient(135deg, #1e3a8a, #3b82f6);
      color: white;
      padding: 14px 20px;
      font-size: 14px;
      font-weight: 600;
    }
    .flow-steps {
      display: flex;
      padding: 20px;
      gap: 4px;
      overflow-x: auto;
      align-items: center;
    }
    .flow-step {
      flex: 1;
      min-width: 140px;
      background: #f8faff;
      border: 1px solid #dbeafe;
      border-radius: 10px;
      padding: 14px;
      text-align: center;
    }
    .flow-step-num {
      width: 28px; height: 28px;
      background: #3b82f6;
      color: white;
      border-radius: 50%;
      font-size: 13px;
      font-weight: 700;
      display: flex;
      align-items: center;
      justify-content: center;
      margin: 0 auto 8px;
    }
    .flow-step-method {
      font-size: 10px;
      font-weight: 700;
      letter-spacing: 0.5px;
      padding: 2px 6px;
      border-radius: 4px;
      display: inline-block;
      margin-bottom: 4px;
    }
    .method-post { background: #fef3c7; color: #92400e; }
    .method-get  { background: #dcfce7; color: #166534; }
    .flow-step-endpoint { font-size: 12px; font-weight: 600; color: #1e293b; }
    .flow-step-desc { font-size: 11px; color: #64748b; margin-top: 4px; }
    .flow-arrow { font-size: 18px; color: #94a3b8; flex-shrink: 0; padding: 0 2px; }

    /* ── Swagger wrapper ── */
    .swagger-wrapper {
      margin: 24px 32px 40px;
      background: white;
      border-radius: 12px;
      border: 1px solid #e2e8f0;
      overflow: hidden;
      box-shadow: 0 1px 6px rgba(0,0,0,0.06);
    }
    .swagger-wrapper-header {
      background: #f8faff;
      border-bottom: 1px solid #e2e8f0;
      padding: 14px 20px;
      font-size: 14px;
      font-weight: 600;
      color: #1e293b;
      display: flex;
      align-items: center;
      gap: 8px;
    }

    /* ── Override Swagger UI styles ── */
    #swagger-ui .swagger-ui .info { display: none; }  /* hide duplicate title */
    #swagger-ui .swagger-ui .scheme-container { background: #f8faff; padding: 12px 20px; box-shadow: none; border-bottom: 1px solid #e2e8f0; }
    #swagger-ui .swagger-ui .opblock-tag {
      font-size: 15px !important;
      font-weight: 700 !important;
      color: #1e3a8a !important;
      border-bottom: 2px solid #dbeafe !important;
      padding: 10px 0 !important;
    }
    #swagger-ui .swagger-ui .opblock.opblock-post .opblock-summary { border-color: #f59e0b; background: #fffbeb; }
    #swagger-ui .swagger-ui .opblock.opblock-get  .opblock-summary { border-color: #22c55e; background: #f0fdf4; }
    #swagger-ui .swagger-ui .opblock.opblock-post { border-color: #f59e0b; }
    #swagger-ui .swagger-ui .opblock.opblock-get  { border-color: #22c55e; }
    #swagger-ui .swagger-ui .btn.execute { background: #3b82f6 !important; border-color: #3b82f6 !important; }
    #swagger-ui .swagger-ui .btn.authorize { border-color: #3b82f6 !important; color: #3b82f6 !important; }
    #swagger-ui .swagger-ui section.models { background: #f8faff; }
    #swagger-ui { padding: 0 20px 20px; }
  </style>
</head>
<body>

<!-- Navbar -->
<nav class="navbar">
  <div class="navbar-brand">
    <div class="navbar-logo">🎓</div>
    <div>
      <div class="navbar-title">Peblo Quiz Engine</div>
      <div class="navbar-subtitle">Mini Content Ingestion + Adaptive Quiz Engine</div>
    </div>
  </div>
  <div class="navbar-badge">v1.0.0 · REST API</div>
</nav>

<!-- Stats bar -->
<div class="stats-bar">
  <div class="stat"><div class="stat-dot green"></div><strong>Server Running</strong> — 127.0.0.1:8000</div>
  <div class="stat"><div class="stat-dot blue"></div><strong>3 PDFs</strong> — Grade 1 Math · Grade 3 Science · Grade 4 English</div>
  <div class="stat"><div class="stat-dot purple"></div><strong>LLM</strong> — OpenAI gpt-4o-mini</div>
  <div class="stat"><div class="stat-dot orange"></div><strong>DB</strong> — SQLite · 5 tables</div>
</div>

<!-- Flow guide -->
<div class="flow-section">
  <div class="flow-header">🚀 End-to-End Flow — Follow these steps in order</div>
  <div class="flow-steps">
    <div class="flow-step">
      <div class="flow-step-num">1</div>
      <div class="flow-step-method method-post">POST</div>
      <div class="flow-step-endpoint">/ingest</div>
      <div class="flow-step-desc">Upload PDF + metadata</div>
    </div>
    <div class="flow-arrow">→</div>
    <div class="flow-step">
      <div class="flow-step-num">2</div>
      <div class="flow-step-method method-post">POST</div>
      <div class="flow-step-endpoint">/generate-quiz</div>
      <div class="flow-step-desc">LLM generates questions</div>
    </div>
    <div class="flow-arrow">→</div>
    <div class="flow-step">
      <div class="flow-step-num">3</div>
      <div class="flow-step-method method-get">GET</div>
      <div class="flow-step-endpoint">/quiz</div>
      <div class="flow-step-desc">Fetch quiz (adaptive)</div>
    </div>
    <div class="flow-arrow">→</div>
    <div class="flow-step">
      <div class="flow-step-num">4</div>
      <div class="flow-step-method method-post">POST</div>
      <div class="flow-step-endpoint">/submit-answer</div>
      <div class="flow-step-desc">Submit &amp; get feedback</div>
    </div>
    <div class="flow-arrow">→</div>
    <div class="flow-step">
      <div class="flow-step-num">5</div>
      <div class="flow-step-method method-get">GET</div>
      <div class="flow-step-endpoint">/student/{id}/progress</div>
      <div class="flow-step-desc">View difficulty progress</div>
    </div>
  </div>
</div>

<!-- Swagger UI -->
<div class="swagger-wrapper">
  <div class="swagger-wrapper-header">📋 API Reference — Click any endpoint to expand and try it</div>
  <div id="swagger-ui"></div>
</div>

<script src="https://cdnjs.cloudflare.com/ajax/libs/swagger-ui/5.17.14/swagger-ui-bundle.min.js"></script>
<script>
  SwaggerUIBundle({
    url: '/openapi.json',
    dom_id: '#swagger-ui',
    presets: [SwaggerUIBundle.presets.apis, SwaggerUIBundle.SwaggerUIStandalonePreset],
    layout: 'BaseLayout',
    deepLinking: true,
    displayRequestDuration: true,
    defaultModelsExpandDepth: -1,
    defaultModelExpandDepth: 2,
    docExpansion: 'list',
    filter: true,
    tryItOutEnabled: false,
  });
</script>
</body>
</html>
""")


@app.get("/health", tags=["Meta"])
def health() -> dict:
    """Liveness probe."""
    return {"status": "ok"}


# ---------------------------------------------------------------------------
# Ingest
# ---------------------------------------------------------------------------

@app.post("/ingest", response_model=IngestResponse, tags=["Ingest"])
async def ingest_pdf(
    file: UploadFile = File(..., description="PDF file to ingest"),
    source_id: str = Form(..., description="Unique identifier for this document"),
    title: str = Form(..., description="Human-readable document title"),
    grade: Optional[int] = Form(None, description="School grade level"),
    subject: Optional[str] = Form(None, description="Subject area (e.g. Math, English)"),
    topic: Optional[str] = Form(None, description="Topic within the subject"),
    db: Session = Depends(get_db),
) -> IngestResponse:
    """Ingest a PDF: extract text, chunk it, and persist SourceDocument + ContentChunks."""
    if not file.filename or not file.filename.lower().endswith(".pdf"):
        raise HTTPException(status_code=400, detail="Only PDF files are accepted.")

    # Write upload to a temp file so pypdf can seek through it.
    suffix = os.path.splitext(file.filename)[1]
    with tempfile.NamedTemporaryFile(delete=False, suffix=suffix) as tmp:
        tmp.write(await file.read())
        tmp_path = tmp.name

    try:
        _cleaned_text, chunks_text = extract_and_chunk_pdf(tmp_path)
    except Exception as exc:
        logger.exception("PDF extraction failed for source_id=%s", source_id)
        raise HTTPException(status_code=422, detail=f"Could not process PDF: {exc}") from exc
    finally:
        _silent_remove(tmp_path)

    if not chunks_text:
        raise HTTPException(status_code=422, detail="PDF contained no extractable text.")

    # Upsert SourceDocument (re-ingest replaces metadata + chunks).
    existing = db.scalar(select(SourceDocument).where(SourceDocument.id == source_id))
    if existing:
        # Delete old chunks so we start fresh.
        for old_chunk in existing.chunks:
            db.delete(old_chunk)
        db.flush()
        existing.title = title
        existing.grade = grade
        existing.subject = subject
        existing.topic = topic
        source = existing
    else:
        source = SourceDocument(
            id=source_id, title=title, grade=grade, subject=subject, topic=topic
        )
        db.add(source)
        db.flush()

    created_chunks: List[ContentChunk] = []
    for idx, text in enumerate(chunks_text):
        chunk = ContentChunk(
            source_id=source.id,
            chunk_index=idx,
            text=text,
            grade=grade,
            subject=subject,
            topic=topic,
        )
        db.add(chunk)
        created_chunks.append(chunk)

    db.flush()
    logger.info("Ingested source_id=%s → %d chunks", source_id, len(created_chunks))

    return IngestResponse(
        source_id=source.id,
        title=source.title,
        total_chunks=len(created_chunks),
        chunks=[
            ChunkOut(
                chunk_id=f"{source.id}_CH_{c.chunk_index:02d}",
                source_id=c.source_id,
                chunk_index=c.chunk_index,
                grade=c.grade,
                subject=c.subject,
                topic=c.topic,
                text=c.text,
            )
            for c in created_chunks
        ],
    )


# ---------------------------------------------------------------------------
# Quiz generation
# ---------------------------------------------------------------------------

@app.post("/generate-quiz", response_model=QuizListResponse, tags=["Quiz"])
def generate_quiz(
    payload: GenerateQuizRequest,
    db: Session = Depends(get_db),
) -> QuizListResponse:
    """Generate quiz questions for a previously ingested source document via the LLM."""
    source = db.scalar(select(SourceDocument).where(SourceDocument.id == payload.source_id))
    if not source:
        raise HTTPException(status_code=404, detail=f"Source '{payload.source_id}' not found.")

    chunks = db.scalars(
        select(ContentChunk)
        .where(ContentChunk.source_id == source.id)
        .order_by(ContentChunk.chunk_index.asc())
    ).all()
    if not chunks:
        raise HTTPException(
            status_code=400, detail="No content chunks found for this source. Re-ingest first."
        )

    try:
        client = LLMClient()
    except RuntimeError as exc:
        raise HTTPException(status_code=500, detail=str(exc)) from exc

    created: List[QuizQuestion] = []
    for chunk in chunks:
        try:
            questions_data = client.generate_questions_for_chunk(
                chunk_text=chunk.text,
                source_chunk_id=chunk.id,
                max_questions=payload.max_questions_per_chunk,
            )
        except Exception as exc:
            logger.warning("LLM failed for chunk id=%d: %s", chunk.id, exc)
            continue

        for q_data in questions_data:
            if not q_data.get("question_text") or not q_data.get("answer"):
                continue
            question = QuizQuestion(
                source_chunk_id=chunk.id,
                question_text=q_data["question_text"],
                question_type=q_data["question_type"],
                options=q_data.get("options"),
                answer=q_data["answer"],
                difficulty=q_data["difficulty"],
            )
            db.add(question)
            created.append(question)

    db.flush()
    logger.info("Generated %d questions for source_id=%s", len(created), payload.source_id)

    return QuizListResponse(
        total=len(created),
        questions=[
            QuizQuestionOut(
                id=q.id,
                question=q.question_text,
                type=q.question_type,
                options=q.options,
                difficulty=q.difficulty,
                source_chunk_id=q.source_chunk_id,
            )
            for q in created
        ],
    )


# ---------------------------------------------------------------------------
# Quiz retrieval
# ---------------------------------------------------------------------------

@app.get("/quiz", response_model=QuizListResponse, tags=["Quiz"])
def get_quiz(
    topic: Optional[str] = None,
    grade: Optional[int] = None,
    subject: Optional[str] = None,
    difficulty: Optional[DifficultyLevel] = None,
    limit: int = 10,
    student_id: Optional[str] = None,
    db: Session = Depends(get_db),
) -> QuizListResponse:
    """
    Retrieve quiz questions filtered by topic / grade / subject / difficulty.
    When *student_id* + *topic* are both provided, the student's adaptive
    difficulty level overrides the *difficulty* query parameter.
    """
    effective_difficulty = difficulty
    if student_id and topic:
        progress = get_or_create_progress(db, student_id=student_id, topic=topic)
        effective_difficulty = progress.current_difficulty

    questions = select_questions(
        db,
        topic=topic,
        grade=grade,
        subject=subject,
        difficulty=effective_difficulty,
        limit=limit,
    )

    return QuizListResponse(
        total=len(questions),
        questions=[
            QuizQuestionOut(
                id=q.id,
                question=q.question_text,
                type=q.question_type,
                options=q.options,
                difficulty=q.difficulty,
                source_chunk_id=q.source_chunk_id,
            )
            for q in questions
        ],
    )


# ---------------------------------------------------------------------------
# Answer submission
# ---------------------------------------------------------------------------

@app.post("/submit-answer", response_model=SubmitAnswerResponse, tags=["Quiz"])
def submit_answer(
    payload: SubmitAnswerRequest,
    db: Session = Depends(get_db),
) -> SubmitAnswerResponse:
    """
    Submit a student's answer: evaluate correctness, persist it, and update
    the student's adaptive difficulty for the question's topic.
    """
    question = db.get(QuizQuestion, payload.question_id)
    if not question:
        raise HTTPException(
            status_code=404, detail=f"Question {payload.question_id} not found."
        )

    is_correct = evaluate_answer(question, payload.selected_answer)

    db.add(
        StudentAnswer(
            student_id=payload.student_id,
            question_id=question.id,
            selected_answer=payload.selected_answer,
            is_correct=is_correct,
        )
    )

    topic = question.source_chunk.topic or "general"
    progress = get_or_create_progress(db, student_id=payload.student_id, topic=topic)
    previous_difficulty = progress.current_difficulty
    next_difficulty = adjust_difficulty(previous_difficulty, is_correct=is_correct)
    progress.current_difficulty = next_difficulty

    db.flush()

    return SubmitAnswerResponse(
        is_correct=is_correct,
        correct_answer=question.answer,
        question_id=question.id,
        student_id=payload.student_id,
        previous_difficulty=previous_difficulty,
        next_difficulty=next_difficulty,
    )


# ---------------------------------------------------------------------------
# Sources
# ---------------------------------------------------------------------------

@app.get("/sources", response_model=List[SourceOut], tags=["Ingest"])
def list_sources(db: Session = Depends(get_db)) -> List[SourceOut]:
    """List all ingested source documents with their chunk counts."""
    sources = db.scalars(select(SourceDocument).order_by(SourceDocument.created_at.desc())).all()
    return [
        SourceOut(
            id=s.id,
            title=s.title,
            grade=s.grade,
            subject=s.subject,
            topic=s.topic,
            total_chunks=len(s.chunks),
            created_at=s.created_at.isoformat(),
        )
        for s in sources
    ]


@app.get("/sources/{source_id}", response_model=SourceOut, tags=["Ingest"])
def get_source(source_id: str, db: Session = Depends(get_db)) -> SourceOut:
    """Get details of a single ingested source document."""
    source = db.scalar(select(SourceDocument).where(SourceDocument.id == source_id))
    if not source:
        raise HTTPException(status_code=404, detail=f"Source '{source_id}' not found.")
    return SourceOut(
        id=source.id,
        title=source.title,
        grade=source.grade,
        subject=source.subject,
        topic=source.topic,
        total_chunks=len(source.chunks),
        created_at=source.created_at.isoformat(),
    )


# ---------------------------------------------------------------------------
# Student progress
# ---------------------------------------------------------------------------

@app.get("/student/{student_id}/progress", response_model=StudentProgressListResponse, tags=["Student"])
def get_student_progress(student_id: str, db: Session = Depends(get_db)) -> StudentProgressListResponse:
    """Return all topic-level adaptive difficulty progress for a student."""
    rows = db.scalars(
        select(StudentProgress)
        .where(StudentProgress.student_id == student_id)
        .order_by(StudentProgress.topic)
    ).all()
    return StudentProgressListResponse(
        student_id=student_id,
        progress=[
            StudentProgressOut(
                student_id=r.student_id,
                topic=r.topic,
                current_difficulty=r.current_difficulty,
                updated_at=r.updated_at.isoformat(),
            )
            for r in rows
        ],
    )


# ---------------------------------------------------------------------------
# Internal helpers
# ---------------------------------------------------------------------------

def _silent_remove(path: str) -> None:
    """Delete a file, ignoring errors (e.g. already deleted)."""
    try:
        os.remove(path)
    except OSError:
        pass

