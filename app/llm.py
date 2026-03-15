from __future__ import annotations

import json
import logging
import os
import re
from typing import Any, Dict, List, Optional

from openai import OpenAI

from .models import DifficultyLevel, QuestionType

logger = logging.getLogger(__name__)

_SYSTEM_PROMPT = (
    "You are an educational content quiz generator. "
    "Given a passage, produce high-quality quiz questions for school students. "
    "Focus on clarity, age-appropriate language, and factual correctness."
)

_USER_PROMPT_TEMPLATE = """\
You are given a content chunk from an educational PDF.
Based on this chunk, create up to {max_questions} quiz questions.

Requirements:
- Use a mix of question types: MCQ, TF (True/False), FIB (Fill in the blank).
- Each question must be answerable ONLY from this chunk.
- Provide exactly one correct answer.
- Difficulty must be one of: easy, medium, hard.
- Do NOT include explanations or any text outside the JSON.

Return ONLY a valid JSON array with objects of the form:
[
  {{
    "question": "<question text>",
    "type": "MCQ" | "TF" | "FIB",
    "options": ["A", "B", "C", "D"] or null,
    "answer": "<correct answer>",
    "difficulty": "easy" | "medium" | "hard"
  }}
]

Content chunk:
\"\"\"
{chunk_text}
\"\"\"
"""


class LLMClient:
    """Thin wrapper around the OpenAI chat-completions API for quiz generation."""

    def __init__(self) -> None:
        api_key = os.getenv("LLM_API_KEY")
        if not api_key:
            raise RuntimeError(
                "LLM_API_KEY is not set. Add it to your .env file before calling the LLM."
            )
        self.model = os.getenv("LLM_MODEL", "gpt-4o-mini")
        self._client = OpenAI(api_key=api_key)

    # ------------------------------------------------------------------
    # Public API
    # ------------------------------------------------------------------

    def generate_questions_for_chunk(
        self,
        chunk_text: str,
        source_chunk_id: int,
        max_questions: int = 5,
    ) -> List[Dict[str, Any]]:
        """Call the LLM and return a normalised list of question dicts."""
        user_prompt = _USER_PROMPT_TEMPLATE.format(
            max_questions=max_questions,
            chunk_text=chunk_text,
        )

        completion = self._client.chat.completions.create(
            model=self.model,
            messages=[
                {"role": "system", "content": _SYSTEM_PROMPT},
                {"role": "user", "content": user_prompt},
            ],
            temperature=0.7,
        )

        raw: str = (completion.choices[0].message.content or "").strip()
        data = _parse_json_array(raw)
        return [_normalise_item(item, source_chunk_id) for item in data if item.get("question")]


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _parse_json_array(raw: str) -> List[Any]:
    """Parse a JSON array from the LLM response, tolerating minor formatting noise."""
    # Strip optional markdown code fences
    raw = re.sub(r"^```(?:json)?\s*", "", raw, flags=re.IGNORECASE)
    raw = re.sub(r"```\s*$", "", raw).strip()

    try:
        return json.loads(raw)
    except json.JSONDecodeError:
        pass

    # Fall back: extract the outermost [...] block
    start, end = raw.find("["), raw.rfind("]")
    if start != -1 and end > start:
        try:
            return json.loads(raw[start: end + 1])
        except json.JSONDecodeError as exc:
            raise RuntimeError(f"LLM returned unparseable JSON: {exc}\n\nRaw:\n{raw}") from exc

    raise RuntimeError(f"LLM did not return a JSON array.\n\nRaw:\n{raw}")


def _normalise_item(item: Dict[str, Any], source_chunk_id: int) -> Dict[str, Any]:
    """Map raw LLM output dict to the shape expected by the DB layer."""
    q_type_str = str(item.get("type", "")).upper()
    if q_type_str == "MCQ":
        q_type = QuestionType.mcq
    elif q_type_str in {"TF", "TRUE_FALSE", "TRUE/FALSE"}:
        q_type = QuestionType.true_false
    else:
        q_type = QuestionType.fill_blank

    diff_str = str(item.get("difficulty", "easy")).lower()
    difficulty = DifficultyLevel(diff_str) if diff_str in {"easy", "medium", "hard"} else DifficultyLevel.easy

    options: Optional[List[str]] = item.get("options")
    if options is not None and not isinstance(options, list):
        options = None

    return {
        "question_text": str(item.get("question", "")).strip(),
        "question_type": q_type,
        "options": options,
        "answer": str(item.get("answer", "")).strip(),
        "difficulty": difficulty,
        "source_chunk_id": source_chunk_id,
    }

