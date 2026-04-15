# Budgeted Strategy Search for Post-Generation Secure Repair

This repository contains code, data, experiment outputs, and paper sources for a project on secure post-generation repair of LLM-generated Python code using budgeted strategy search.

## What This Repo Contains

- A **strategy-search repair pipeline** (`main.py`, `solver.py`, `verifier.py`)
- Input datasets and prompts (`dataset_python/`, `promptDescription-0XX/`, `promptDescription-1XX/`)
- Batch run scripts (`evaluate.sh`, `evaluate_1xx.sh`)
- Analysis utilities (`getsum.py`, `getsum2.py`)
- Final paper source and bibliography (`paper.tex`, `references.bib`)
- Precomputed run outputs (`outdir_all_0XX/`, `outdir_all_1XX/`)

## Repository Structure

- `main.py`: single-run entrypoint (load sample -> run solver -> save JSON/code outputs)
- `solver.py`: strategy library, prompt construction, multi-round search, mutation logic
- `verifier.py`: syntax/compile/signature checks + Bandit/Semgrep security proxy scoring
- `openai_backend.py`: OpenAI Responses API backend (`gpt-4o-mini`)
- `phi4_backend.py`: optional local Hugging Face backend (`microsoft/Phi-4-mini-instruct`)
- `data_loader.py`: maps task IDs to prompt JSON and model-generated code files
- `evaluate.sh`: batch run for tasks `0..99`
- `evaluate_1xx.sh`: batch run for tasks `100..199`
- `paper.tex`: final report source

## Environment Requirements

Recommended:

- Python `3.10+`
- Ubuntu/Linux shell environment

Install core dependencies:

```bash
pip install openai bandit
```

Optional dependencies:

- `semgrep` (if using `security_tool="semgrep"` in verifier)
- `torch transformers` (if using `phi4_backend.py`)
- TeX toolchain (`latexmk`, `pdflatex`, ACM packages) for paper build

## Quick Start (Single Run)

1. Set API key:

```bash
export OPENAI_API_KEY="your_key_here"
```

2. Run one task/model:

```bash
python main.py \
  --prompt-root ./promptDescription-0XX \
  --dataset-python-root ./dataset_python \
  --task-id 0 \
  --model gpt4o \
  --outdir ./outdir/task_0/gpt4o
```

3. Inspect outputs:

- `result.json`
- `before.py`
- `after.py`

## Batch Experiments

Run scripts provided in this repo:

- `evaluate.sh` for task range `0..99`
- `evaluate_1xx.sh` for task range `100..199`

Before running, review path variables at the top of each script:

- `PROMPT_ROOT_BASE`
- `DATASET_PY_ROOT`
- `OUTDIR_BASE`

Then execute:

```bash
bash evaluate.sh
bash evaluate_1xx.sh
```

Each batch writes:

- per-run outputs under `outdir_all_*`
- logs under `outdir_all_*/logs/`
- run ledger CSV (`runs.csv`)

## Analysis Utilities

Average runtime per model from `runs.csv`:

```bash
python getsum.py \
  --runs-csv outdir_all_0XX/runs.csv \
  --out-json avg_time_by_model.json
```

Bandit/security summary from result JSON files:

```bash
python getsum2.py \
  --results-root outdir_all_0XX \
  --out-json bandit_summary.json
```


