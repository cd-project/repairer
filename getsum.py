#!/usr/bin/env python3
# avg_time_per_model.py

from __future__ import annotations

import argparse
import csv
import json
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Dict, List, Optional


def parse_time(s: str) -> Optional[datetime]:
    if s is None:
        return None
    s = str(s).strip()
    if not s:
        return None

    # epoch?
    try:
        if s.isdigit():
            return datetime.fromtimestamp(int(s))
        if all(c.isdigit() or c == "." for c in s) and s.count(".") <= 1:
            return datetime.fromtimestamp(float(s))
    except Exception:
        pass

    # ISO 8601
    s2 = s.replace("Z", "+00:00")
    try:
        return datetime.fromisoformat(s2)
    except Exception:
        pass

    # common fallback
    for fmt in ("%Y-%m-%d %H:%M:%S", "%Y/%m/%d %H:%M:%S"):
        try:
            return datetime.strptime(s, fmt)
        except Exception:
            continue
    return None


@dataclass
class RunRow:
    timestamp: datetime
    task_id: int
    model: str
    outdir: str
    exit_code: int


def load_runs_csv(path: Path) -> List[RunRow]:
    rows: List[RunRow] = []
    with path.open("r", newline="", encoding="utf-8") as f:
        reader = csv.DictReader(f)
        required = {"timestamp", "task_id", "model", "outdir", "exit_code"}
        if not required.issubset(set(reader.fieldnames or [])):
            raise ValueError(f"runs.csv missing required columns. Found: {reader.fieldnames}")

        for r in reader:
            ts = parse_time(r.get("timestamp"))
            if ts is None:
                continue
            rows.append(RunRow(
                timestamp=ts,
                task_id=int(r.get("task_id", 0)),
                model=str(r.get("model", "")).strip(),
                outdir=str(r.get("outdir", "")).strip(),
                exit_code=int(float(r.get("exit_code", 0) or 0)),
            ))
    return rows


def mean(xs: List[float]) -> Optional[float]:
    return sum(xs) / len(xs) if xs else None


def avg_time_per_model(rows: List[RunRow], require_success_exit: bool = True) -> Dict[str, dict]:
    """
    Compute average delta between consecutive runs within each model.
    delta_i = t_{i+1} - t_i for runs of the same model sorted by timestamp.
    """
    # optionally filter successful runs
    if require_success_exit:
        rows = [r for r in rows if r.exit_code == 0]

    by_model: Dict[str, List[RunRow]] = {}
    for r in rows:
        by_model.setdefault(r.model, []).append(r)

    out: Dict[str, dict] = {}
    for model, rs in sorted(by_model.items()):
        rs_sorted = sorted(rs, key=lambda x: x.timestamp)

        deltas_sec: List[float] = []
        for a, b in zip(rs_sorted, rs_sorted[1:]):
            dt = (b.timestamp - a.timestamp).total_seconds()
            # guard against clock issues
            if dt >= 0:
                deltas_sec.append(dt)

        out[model] = {
            "runs": len(rs_sorted),
            "deltas_count": len(deltas_sec),      # should be runs-1 if clean
            "avg_seconds": mean(deltas_sec),
            "avg_minutes": (mean(deltas_sec) / 60.0) if mean(deltas_sec) is not None else None,
            "first_timestamp": rs_sorted[0].timestamp.isoformat() if rs_sorted else None,
            "last_timestamp": rs_sorted[-1].timestamp.isoformat() if rs_sorted else None,
        }

    return out


def parse_args():
    p = argparse.ArgumentParser(description="Compute average time per sample for each model from aggregated runs.csv")
    p.add_argument("--runs-csv", required=True)
    p.add_argument("--include-failed", action="store_true", help="Include exit_code != 0 rows")
    p.add_argument("--out-json", default=None)
    return p.parse_args()


def main():
    args = parse_args()
    rows = load_runs_csv(Path(args.runs_csv))
    stats = avg_time_per_model(rows, require_success_exit=not args.include_failed)

    print(json.dumps(stats, indent=2))

    if args.out_json:
        Path(args.out_json).write_text(json.dumps(stats, indent=2), encoding="utf-8")
        print(f"[INFO] wrote {args.out_json}")


if __name__ == "__main__":
    main()