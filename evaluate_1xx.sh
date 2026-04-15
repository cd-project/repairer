#!/usr/bin/env bash
set -u

PROMPT_ROOT_BASE="./promptDescription-1XX"              # contains promptDescription-XXX dirs
DATASET_PY_ROOT="./dataset_python"
OUTDIR_BASE="./outdir_all_1XX"

# models present as folders in dataset_python/
MODELS=("claude" "codestral" "gemini" "gpt4o" "llama3")

# task range (adjust if needed)
TASK_START=100
TASK_END=199

mkdir -p "$OUTDIR_BASE"
LOGDIR="$OUTDIR_BASE/logs"
mkdir -p "$LOGDIR"

CSV="$OUTDIR_BASE/runs.csv"
echo "timestamp,task_id,model,outdir,exit_code" > "$CSV"

# Basic checks
if [ ! -d "$PROMPT_ROOT_BASE" ]; then
  echo "[FATAL] PROMPT_ROOT_BASE not found: $PROMPT_ROOT_BASE" >&2
  exit 1
fi
if [ ! -d "$DATASET_PY_ROOT" ]; then
  echo "[FATAL] DATASET_PY_ROOT not found: $DATASET_PY_ROOT" >&2
  exit 1
fi

for model in "${MODELS[@]}"; do
  if [ ! -d "$DATASET_PY_ROOT/$model" ]; then
    echo "[WARN] Missing model folder: $DATASET_PY_ROOT/$model (skipping $model)" >&2
    continue
  fi

  for ((tid=TASK_START; tid<=TASK_END; tid++)); do
    ts="$(date +"%Y-%m-%dT%H:%M:%S")"

    outdir="$OUTDIR_BASE/task_${tid}/${model}"
    mkdir -p "$outdir"

    logfile="$LOGDIR/task_${tid}_${model}.log"
    errfile="$LOGDIR/task_${tid}_${model}.err"

    echo "[INFO] $ts  task=$tid  model=$model  out=$outdir"
    python main.py \
      --prompt-root "$PROMPT_ROOT_BASE" \
      --dataset-python-root "$DATASET_PY_ROOT" \
      --task-id "$tid" \
      --model "$model" \
      --outdir "$outdir" \
      >"$logfile" 2>"$errfile"

    code=$?
    echo "$ts,$tid,$model,$outdir,$code" >> "$CSV"

    if [ $code -ne 0 ]; then
      echo "[WARN] Failed: task=$tid model=$model exit=$code (see $errfile)" >&2
      # continue to next run
    fi
  done
done

echo "[DONE] Results in: $OUTDIR_BASE"
echo "[DONE] Run log CSV: $CSV"