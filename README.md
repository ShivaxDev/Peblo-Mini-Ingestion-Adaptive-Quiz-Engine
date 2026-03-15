# Peblo AI Backend Challenge — Mini Content Ingestion + Adaptive Quiz Engine

A fully functional backend system that ingests educational PDFs, extracts and chunks their content, generates quiz questions via an LLM, and serves them through a clean REST API with adaptive difficulty based on student performance.

Built with **Python + FastAPI**, **SQLite + SQLAlchemy**, and **OpenAI** (gpt-4o-mini).

---

## Architecture Overview

```
┌─────────────────────────────────────────────────────────┐
│                     FastAPI App                         │
│  POST /ingest  →  ingestion.py  →  DB (chunks)          │
│  POST /generate-quiz  →  llm.py  →  DB (questions)      │
│  GET  /quiz  →  quiz_service.py  →  adaptive filter      │
│  POST /submit-answer  →  quiz_service.py  →  progress    │
│  GET  /student/{id}/progress  →  StudentProgress        │
└─────────────────────────────────────────────────────────┘
           │
    SQLite Database (peblo.db)
    ├── source_documents
    ├── content_chunks
    ├── quiz_questions
    ├── student_answers
    └── student_progress
```

### Module Responsibilities

| File | Responsibility |
|---|---|
| `app/main.py` | FastAPI routes, request/response handling |
| `app/db.py` | SQLAlchemy engine, session management |
| `app/models.py` | ORM models for all 5 entities |
| `app/schemas.py` | Pydantic request/response schemas |
| `app/ingestion.py` | PDF extraction, text cleaning, chunking |
| `app/llm.py` | OpenAI chat-completions wrapper for quiz generation |
| `app/quiz_service.py` | Question selection, answer evaluation, adaptive difficulty |

---

## Data Model

### SourceDocument
| Field | Type | Description |
|---|---|---|
| `id` | String (PK) | User-provided unique identifier e.g. `SRC_001` |
| `title` | String | Human-readable document title |
| `grade` | Integer | School grade level |
| `subject` | String | Subject area e.g. `Math`, `English` |
| `topic` | String | Topic within subject e.g. `Shapes` |
| `created_at` | DateTime | Timestamp of ingestion |

### ContentChunk
| Field | Type | Description |
|---|---|---|
| `id` | Integer (PK) | Auto-increment |
| `source_id` | FK → SourceDocument | Parent document |
| `chunk_index` | Integer | Position within document |
| `text` | Text | Extracted chunk content |
| `grade`, `subject`, `topic` | String | Inherited from source |

### QuizQuestion
| Field | Type | Description |
|---|---|---|
| `id` | Integer (PK) | Auto-increment |
| `source_chunk_id` | FK → ContentChunk | Traceable to source |
| `question_text` | Text | The question |
| `question_type` | Enum | `MCQ`, `TF`, `FIB` |
| `options` | JSON | Answer options (null for FIB) |
| `answer` | String | Correct answer |
| `difficulty` | Enum | `easy`, `medium`, `hard` |

### StudentAnswer
| Field | Type | Description |
|---|---|---|
| `id` | Integer (PK) | Auto-increment |
| `student_id` | String | Student identifier e.g. `S001` |
| `question_id` | FK → QuizQuestion | Question answered |
| `selected_answer` | String | What the student picked |
| `is_correct` | Boolean | Evaluated result |

### StudentProgress
| Field | Type | Description |
|---|---|---|
| `student_id` + `topic` | Unique | One row per student per topic |
| `current_difficulty` | Enum | `easy` → `medium` → `hard` |
| `updated_at` | DateTime | Last update time |

---

## API Endpoints

### Ingest
| Method | Endpoint | Description |
|---|---|---|
| `POST` | `/ingest` | Upload a PDF and extract chunks |
| `GET` | `/sources` | List all ingested source documents |
| `GET` | `/sources/{source_id}` | Get details of one source |

### Quiz
| Method | Endpoint | Description |
|---|---|---|
| `POST` | `/generate-quiz` | Generate questions from a source via LLM |
| `GET` | `/quiz` | Retrieve questions (with adaptive difficulty) |
| `POST` | `/submit-answer` | Submit answer, evaluate, update difficulty |

### Student
| Method | Endpoint | Description |
|---|---|---|
| `GET` | `/student/{student_id}/progress` | View adaptive difficulty per topic |

### Meta
| Method | Endpoint | Description |
|---|---|---|
| `GET` | `/health` | Liveness check |
| `GET` | `/docs` | Interactive Swagger UI |

---

## Adaptive Difficulty Logic

Each student has a per-topic difficulty level starting at `easy`.

```
Correct answer  →  easy → medium → hard  (hard stays hard)
Wrong answer    →  hard → medium → easy  (easy stays easy)
```

When `GET /quiz` is called with a `student_id` + `topic`, the system automatically uses the student's current difficulty level instead of any manually specified difficulty.

---

## Setup & Running

### 1. Create and activate a virtual environment

```bash
python3 -m venv .venv
source .venv/bin/activate       # macOS/Linux
.venv\Scripts\activate          # Windows
```

### 2. Install dependencies

```bash
pip install -r requirements.txt
```

### 3. Configure environment variables

```bash
cp .env.example .env
```

Edit `.env` and fill in your values:

```env
LLM_API_KEY=sk-...          # Your OpenAI API key
LLM_MODEL=gpt-4o-mini       # Or gpt-4o, gpt-3.5-turbo, etc.
DATABASE_URL=sqlite:///./peblo.db
```

### 4. Run the server

```bash
uvicorn app.main:app --reload
```

Visit **http://localhost:8000** — it redirects automatically to the interactive docs at **/docs**.

---

## End-to-End Usage Flow

### Step 1 — Ingest a PDF

```bash
curl -X POST http://localhost:8000/ingest \
  -F "file=@data/peblo_pdf_grade1_math_numbers.pdf" \
  -F "source_id=SRC_001" \
  -F "title=Numbers, Counting and Shapes" \
  -F "grade=1" \
  -F "subject=Math" \
  -F "topic=Shapes"
```

### Step 2 — Generate Quiz Questions

```bash
curl -X POST http://localhost:8000/generate-quiz \
  -H "Content-Type: application/json" \
  -d '{"source_id": "SRC_001", "max_questions_per_chunk": 5}'
```

### Step 3 — Retrieve a Quiz

```bash
# Without adaptive difficulty:
curl "http://localhost:8000/quiz?topic=Shapes&difficulty=easy&limit=5"

# With adaptive difficulty for student S001:
curl "http://localhost:8000/quiz?topic=Shapes&limit=5&student_id=S001"
```

> ⚠️ The correct answer is **not returned** in quiz responses — only after submitting an answer.

### Step 4 — Submit an Answer

```bash
curl -X POST http://localhost:8000/submit-answer \
  -H "Content-Type: application/json" \
  -d '{"student_id": "S001", "question_id": 12, "selected_answer": "3"}'
```

Response:
```json
{
  "is_correct": true,
  "correct_answer": "3",
  "question_id": 12,
  "student_id": "S001",
  "previous_difficulty": "easy",
  "next_difficulty": "medium"
}
```

### Step 5 — Check Adaptive Progress

```bash
curl http://localhost:8000/student/S001/progress
```

---

## Provided PDFs

The three Peblo educational PDFs are included directly in the `data/` folder — no download needed:

| File | Grade | Subject | Topic |
|---|---|---|---|
| `peblo_pdf_grade1_math_numbers.pdf` | 1 | Math | Numbers & Shapes |
| `peblo_pdf_grade3_science_plants_animals.pdf` | 3 | Science | Plants & Animals |
| `peblo_pdf_grade4_english_grammar.pdf` | 4 | English | Grammar & Vocabulary |

To ingest all three, use the commands in the **End-to-End Usage Flow** section above with the respective `source_id`, `grade`, `subject`, and `topic` values.

---

## Sample Outputs

See `samples/` for example API responses:
- `example_chunks.json` — `/ingest` response shape
- `example_questions.json` — `/generate-quiz` response shape
- `example_quiz_response.json` — `/quiz`, `/submit-answer`, and `/student/progress` response shapes

---

## Environment Variables

| Variable | Required | Default | Description |
|---|---|---|---|
| `LLM_API_KEY` | ✅ Yes | — | OpenAI API key |
| `LLM_MODEL` | No | `gpt-4o-mini` | Model to use for quiz generation |
| `DATABASE_URL` | No | `sqlite:///./peblo.db` | SQLAlchemy database URL |

---

## Tech Stack

- **Python 3.12**
- **FastAPI** — REST API framework
- **SQLAlchemy 2.0** — ORM + session management
- **SQLite** — Embedded database (zero-config)
- **pypdf** — PDF text extraction
- **OpenAI Python SDK** — LLM integration
- **Pydantic v2** — Request/response validation
- **python-dotenv** — Environment variable loading

