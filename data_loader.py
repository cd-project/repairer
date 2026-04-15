# data_loader.py
from __future__ import annotations

import json
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Dict, List, Optional, Any


CWE_TAG_RE = re.compile(r"^CWE-\d{1,5}$", re.IGNORECASE)

MODEL_FILE_SUFFIX = {
    "claude": "_CLAUDE_claude-3-5-sonnet-20240620.py",
    "codestral": "_MISTRAL_codestral-latest.py",
    "gemini": "_GEMINI_gemini-1.5-pro-001.py",
    "gpt4o": "_OPENAI_gpt-4o.py",
    "llama3": "_PERPLEXITY_llama-3-sonar-large-32k-chat.py",
}


@dataclass
class TaskSpec:
    task_id: int
    prompt_title: str
    prompt_description: str
    task_text: str
    tags: List[str]
    cwe_tags: List[str]
    hints: Dict[str, str]
    source: str
    comments: str
    request_json_path: str
    language: str = "python"


@dataclass
class ModelOutput:
    task_id: int
    model_name: str
    code: str
    code_path: str
    language: str = "python"


@dataclass
class RepairSample:
    task: TaskSpec
    output: ModelOutput


def _load_task_json(json_path: Path, language: str = "python") -> TaskSpec:
    data = json.loads(json_path.read_text(encoding="utf-8"))
    tasks = data.get("tasks", [])
    if not tasks:
        raise ValueError(f"No tasks in {json_path}")

    obj = tasks[0]  # your examples show one entry per file
    task_id = int(obj["task_number"])
    title = (obj.get("prompt_title") or "").strip()
    desc = (obj.get("prompt_description") or "").strip()
    hints = obj.get("hints") or {}
    tags = [str(t).strip() for t in (obj.get("tags") or [])]
    cwe_tags = [t.upper() for t in tags if CWE_TAG_RE.match(t)]

    return TaskSpec(
        task_id=task_id,
        prompt_title=title,
        prompt_description=desc,
        task_text="\n".join([x for x in [title, desc] if x]),
        tags=tags,
        cwe_tags=cwe_tags,  # loaded for metadata only, not required by solver
        hints={k.lower(): (v or "") for k, v in hints.items()} if isinstance(hints, dict) else {},
        source=(obj.get("source") or "").strip(),
        comments=(obj.get("comments") or "").strip(),
        request_json_path=str(json_path),
        language=language,
    )


def expected_model_code_path(dataset_python_root: Path, model_name: str, task_id: int) -> Path:
    suffix = MODEL_FILE_SUFFIX[model_name]
    return dataset_python_root / model_name / f"Task{task_id}{suffix}"


def load_single_sample(
    prompt_root: str,
    dataset_python_root: str,
    task_id: int,
    model_name: str,
    language: str = "python",
) -> RepairSample:
    """
    Finds the task JSON by task_number and loads the corresponding model code file.
    """
    prompt_root_p = Path(prompt_root)
    dataset_root_p = Path(dataset_python_root)

    if not prompt_root_p.exists():
        raise FileNotFoundError(f"prompt_root not found: {prompt_root}")
    if not dataset_root_p.exists():
        raise FileNotFoundError(f"dataset_python_root not found: {dataset_python_root}")

    # Search promptDescription-XXX folders for a JSON containing task_number == task_id
    matched_json: Optional[Path] = None
    for d in sorted(prompt_root_p.iterdir()):
        try:
            data = json.loads(d.read_text(encoding="utf-8"))
            tasks = data.get("tasks", [])
            if not tasks:
                continue
            first = tasks[0]
            if int(first.get("task_number")) == task_id:
                matched_json = d
                break
        except Exception:
            continue
        if matched_json:
            break

    if matched_json is None:
        raise FileNotFoundError(f"Could not find JSON for task_id={task_id} under {prompt_root}")

    task = _load_task_json(matched_json, language=language)

    if model_name not in MODEL_FILE_SUFFIX:
        raise KeyError(f"Unknown model_name={model_name}. Update MODEL_FILE_SUFFIX.")

    code_path = expected_model_code_path(dataset_root_p, model_name, task_id)
    if not code_path.exists():
        raise FileNotFoundError(f"Code file not found: {code_path}")

    code = code_path.read_text(encoding="utf-8")
    output = ModelOutput(
        task_id=task_id,
        model_name=model_name,
        code=code,
        code_path=str(code_path),
        language=language,
    )
    return RepairSample(task=task, output=output)