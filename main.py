# main.py
from __future__ import annotations

import argparse
import json
import os
from pathlib import Path

from data_loader import load_single_sample
from phi4_backend import Phi4MiniRepairBackend
from openai_backend import OpenAIRepairBackend
from solver import StrategySearchSolver


def parse_args():
    p = argparse.ArgumentParser(description="Single-entry strategy-based secure repair run")
    p.add_argument("--prompt-root", required=True, help="Root containing promptDescription-XXX folders")
    p.add_argument("--dataset-python-root", required=True, help="Root of dataset_python/")
    p.add_argument("--task-id", type=int, required=True, help="Task number, e.g., 0..199")
    p.add_argument("--model", required=True, choices=["claude", "codestral", "gemini", "gpt4o", "llama3"])
    p.add_argument("--outdir", required=True, help="Output dir for this run")
    p.add_argument("--max-rounds", type=int, default=2)
    return p.parse_args()


def main():
    args = parse_args()
    outdir = Path(args.outdir)
    outdir.mkdir(parents=True, exist_ok=True)

    sample = load_single_sample(
        prompt_root=args.prompt_root,
        dataset_python_root=args.dataset_python_root,
        task_id=args.task_id,
        model_name=args.model,
        language="python",
    )

    # backend = Phi4MiniRepairBackend(
    #     model_id="microsoft/Phi-4-mini-instruct",
    #     device="cuda",
    #     torch_dtype="auto",  # or "bfloat16" / "float16"
    #     max_new_tokens=50,
    #     do_sample=False,  # start deterministic for milestone
    # )

    os.environ["OPENAI_API_KEY"] = "your_api_key_here"
    backend = OpenAIRepairBackend(
        model="gpt-4o-mini",
        max_output_tokens=600,
    )


    solver = StrategySearchSolver(max_rounds=args.max_rounds,
                                  backend=backend,)
    print(f'done solve')
    result = solver.solve_single(sample)

    # Save outputs
    (outdir / "result.json").write_text(json.dumps(result, indent=2), encoding="utf-8")
    (outdir / "before.py").write_text(result["before_code"], encoding="utf-8")
    (outdir / "after.py").write_text(result["after_code"], encoding="utf-8")

    print("[INFO] Finished single-entry run")
    print(json.dumps({
        "task_id": result["task_id"],
        "model_name": result["model_name"],
        "status": result["status"],
        "before_verifier": result["before_verifier"],
        "after_verifier": result["after_verifier"],
    }, indent=2))


if __name__ == "__main__":
    main()