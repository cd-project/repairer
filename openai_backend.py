# openai_backend.py
from __future__ import annotations

import os
import re
from dataclasses import dataclass
from typing import Optional, List, Dict, Any

from openai import OpenAI

# Import your classes from solver.py
from solver import RepairBackend, CandidateRepair, Strategy


def strip_fences(text: str) -> str:
    t = (text or "").strip()
    if "```" not in t:
        return t
    parts = t.split("```")
    for p in parts[1:]:
        p = p.strip()
        if not p:
            continue
        # remove optional language header
        if "\n" in p:
            first, rest = p.split("\n", 1)
            if first.strip().lower() in {"python", "py"}:
                return rest.strip()
        return p.strip()
    return t


def keep_first_def_block(code: str, func_name: str) -> str:
    """
    If a model repeats the function multiple times, keep only the first copy.
    """
    needle = f"def {func_name}("
    first = code.find(needle)
    if first == -1:
        return code.strip()
    second = code.find(needle, first + 1)
    if second == -1:
        return code.strip()
    return code[:second].rstrip()


def guess_primary_function_name(original_code: str) -> Optional[str]:
    """
    Heuristic: get the first top-level def name.
    """
    m = re.search(r"^\s*def\s+([A-Za-z_]\w*)\s*\(", original_code, flags=re.MULTILINE)
    return m.group(1) if m else None


class OpenAIRepairBackend(RepairBackend):
    """
    Backend that calls OpenAI gpt-4o-mini via the Responses API.
    """

    def __init__(
        self,
        model: str = "gpt-4o-mini",
        max_output_tokens: int = 600,
        api_key: Optional[str] = None,
    ) -> None:
        self.client = OpenAI(api_key=api_key or os.environ.get("OPENAI_API_KEY"))
        self.model = model
        self.max_output_tokens = max_output_tokens

    def generate(self, prompt: str, strategy: Strategy, original_code: str) -> CandidateRepair:
        # Strong formatting constraint to reduce junk
        system = (
            "You are a secure code repair assistant. "
            "Return ONLY valid Python code. "
            "Do NOT include markdown fences, explanations, or repeated copies of the code. "
            "Output the full file exactly once and stop."
        )

        # Responses API call (docs show responses.create + output_text).
        resp = self.client.responses.create(
            model=self.model,
            input=[
                {"role": "system", "content": system},
                {"role": "user", "content": prompt},
            ],
            max_output_tokens=self.max_output_tokens,
        )

        text = resp.output_text or ""
        repaired = strip_fences(text)

        # Optional: dedupe repeated function definitions (cheap safety net)
        func = guess_primary_function_name(original_code)
        if func:
            repaired = keep_first_def_block(repaired, func)

        # If the model returns nothing, fall back
        notes: List[str] = []
        if not repaired.strip():
            repaired = original_code
            notes.append("empty_generation_fallback_to_original")

        return CandidateRepair(
            strategy=strategy,
            repaired_code=repaired,
            raw_response=text,
            notes=notes,
        )