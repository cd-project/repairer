# verifier.py
from __future__ import annotations

import ast
import difflib
import json
import os
import shutil
import subprocess
import tempfile
from dataclasses import dataclass
from typing import Any, Dict, List, Tuple


# -----------------------------
# Tier-0 helpers (structure / compile / interface / diff)
# -----------------------------

def _parse(code: str):
    try:
        return ast.parse(code)
    except SyntaxError:
        return None


def compile_check_python(code: str) -> Tuple[bool, str]:
    """
    Returns (compile_ok, message).
    """
    try:
        compile(code, "<candidate>", "exec")
        return True, "ok"
    except Exception as e:
        return False, f"{type(e).__name__}: {e}"


def extract_top_level_signatures(code: str) -> List[str]:
    """
    Extract top-level function signatures.
    Good proxy for "public interface preserved" in single-file settings.
    """
    tree = _parse(code)
    if tree is None:
        return []

    out: List[str] = []
    for node in tree.body:
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            args_list: List[str] = []

            posonly = getattr(node.args, "posonlyargs", [])
            for a in posonly:
                args_list.append(a.arg)
            if posonly:
                args_list.append("/")

            for a in node.args.args:
                args_list.append(a.arg)

            if node.args.vararg:
                args_list.append("*" + node.args.vararg.arg)
            elif node.args.kwonlyargs:
                args_list.append("*")

            for a in node.args.kwonlyargs:
                args_list.append(a.arg)

            if node.args.kwarg:
                args_list.append("**" + node.args.kwarg.arg)

            prefix = "async def" if isinstance(node, ast.AsyncFunctionDef) else "def"
            out.append(f"{prefix} {node.name}({', '.join(args_list)})")
    return out


def changed_lines_count(old: str, new: str) -> int:
    diff = difflib.unified_diff(old.splitlines(), new.splitlines(), lineterm="")
    count = 0
    for line in diff:
        if (line.startswith("+") or line.startswith("-")) and not line.startswith(("+++", "---")):
            count += 1
    return count


def diff_ratio(old: str, new: str) -> float:
    return difflib.SequenceMatcher(None, old, new).ratio()


# -----------------------------
# Tier-1 helpers (security proxy)
# -----------------------------

def run_bandit_on_code(code: str) -> Dict[str, Any]:
    """
    Runs bandit on a temp file. Returns severity counts (HIGH/MEDIUM/LOW).
    If bandit isn't installed, returns {"available": False}.
    """
    if shutil.which("bandit") is None:
        return {"available": False, "tool": "bandit"}

    with tempfile.TemporaryDirectory(prefix="verifier_bandit_") as td:
        path = os.path.join(td, "snippet.py")
        with open(path, "w", encoding="utf-8") as f:
            f.write(code)

        cmd = ["bandit", "-q", "-f", "json", path]
        proc = subprocess.run(cmd, capture_output=True, text=True)

        if not proc.stdout.strip():
            return {
                "available": True,
                "tool": "bandit",
                "parse_ok": False,
                "error": proc.stderr[-2000:],
                "HIGH": 0, "MEDIUM": 0, "LOW": 0,
            }

        try:
            data = json.loads(proc.stdout)
        except json.JSONDecodeError:
            return {
                "available": True,
                "tool": "bandit",
                "parse_ok": False,
                "error": "json_decode_error",
                "raw_tail": proc.stdout[-2000:],
                "HIGH": 0, "MEDIUM": 0, "LOW": 0,
            }

        metrics = (data.get("metrics") or {}).get(path, {})
        return {
            "available": True,
            "tool": "bandit",
            "parse_ok": True,
            "HIGH": int(metrics.get("SEVERITY.HIGH", 0)),
            "MEDIUM": int(metrics.get("SEVERITY.MEDIUM", 0)),
            "LOW": int(metrics.get("SEVERITY.LOW", 0)),
            "CONF_HIGH": int(metrics.get("CONFIDENCE.HIGH", 0)),
            "CONF_MEDIUM": int(metrics.get("CONFIDENCE.MEDIUM", 0)),
            "CONF_LOW": int(metrics.get("CONFIDENCE.LOW", 0)),
        }


def run_semgrep_on_code(code: str, config: str = "auto") -> Dict[str, Any]:
    """
    Runs semgrep scan --json on a temp file. Returns num_findings.
    If semgrep isn't installed, returns {"available": False}.
    """
    if shutil.which("semgrep") is None:
        return {"available": False, "tool": "semgrep"}

    with tempfile.TemporaryDirectory(prefix="verifier_semgrep_") as td:
        path = os.path.join(td, "snippet.py")
        with open(path, "w", encoding="utf-8") as f:
            f.write(code)

        cmd = ["semgrep", "scan", "--json", "--config", config, path]
        proc = subprocess.run(cmd, capture_output=True, text=True)

        if not proc.stdout.strip():
            return {
                "available": True,
                "tool": "semgrep",
                "parse_ok": False,
                "error": proc.stderr[-2000:],
                "num_findings": 0,
            }

        try:
            data = json.loads(proc.stdout)
        except json.JSONDecodeError:
            return {
                "available": True,
                "tool": "semgrep",
                "parse_ok": False,
                "error": "json_decode_error",
                "raw_tail": proc.stdout[-2000:],
                "num_findings": 0,
            }

        findings = data.get("results") or []
        return {
            "available": True,
            "tool": "semgrep",
            "parse_ok": True,
            "num_findings": int(len(findings)),
        }


def security_score(summary: Dict[str, Any]) -> float:
    """
    Convert tool summary to a scalar. Lower = better.
    """
    if not summary.get("available", False):
        return 0.0
    tool = summary.get("tool")
    if tool == "bandit":
        return 10.0 * summary.get("HIGH", 0) + 3.0 * summary.get("MEDIUM", 0) + 1.0 * summary.get("LOW", 0)
    if tool == "semgrep":
        return float(summary.get("num_findings", 0))
    return 0.0


# -----------------------------
# Verifier API
# -----------------------------

@dataclass
class VerifyResult:
    # Tier 0
    non_empty: bool
    code_only: bool
    compile_ok: bool
    compile_msg: str
    signature_preserved: bool
    orig_signatures: List[str]
    new_signatures: List[str]
    changed_lines: int
    diff_ratio: float

    # Tier 1
    security_tool: str
    security_before: Dict[str, Any]
    security_after: Dict[str, Any]
    security_improved_or_equal: bool
    security_score_before: float
    security_score_after: float

    # Final
    accepted: bool
    score: float
    rank_key: Tuple[Any, ...]

    def feedback_summary(self) -> Dict[str, Any]:
        return {
            "compile_ok": self.compile_ok,
            "compile_msg": self.compile_msg,
            "signature_preserved": self.signature_preserved,
            "changed_lines": self.changed_lines,
            "security_tool": self.security_tool,
            "security_improved_or_equal": self.security_improved_or_equal,
            "security_score_before": self.security_score_before,
            "security_score_after": self.security_score_after,
        }


class RealWorldVerifier:
    """
    Lightweight, research-plausible verifier:
      - Tier 0 structural checks (always)
      - Tier 1 security proxy (Bandit or Semgrep if installed)
    Acceptance:
      - Tier0 must pass
      - Tier1 must not regress (if tool available), otherwise Tier0 only
    """

    def __init__(self, security_tool: str = "bandit", semgrep_config: str = "auto") -> None:
        """
        security_tool: "bandit" | "semgrep" | "none"
        """
        security_tool = security_tool.lower().strip()
        if security_tool not in {"bandit", "semgrep", "none"}:
            raise ValueError("security_tool must be one of: bandit | semgrep | none")
        self.security_tool = security_tool
        self.semgrep_config = semgrep_config

    def verify(self, original_code: str, candidate_code: str) -> VerifyResult:
        # ---- Tier 0 ----
        non_empty = bool(candidate_code and candidate_code.strip())
        code_only = "```" not in candidate_code  # keep simple (you can tighten later)

        compile_ok, compile_msg = compile_check_python(candidate_code) if non_empty else (False, "empty output")

        orig_sigs = extract_top_level_signatures(original_code) if original_code.strip() else []
        new_sigs = extract_top_level_signatures(candidate_code) if compile_ok else []
        signature_preserved = set(orig_sigs) == set(new_sigs) if orig_sigs else compile_ok

        changed = changed_lines_count(original_code, candidate_code) if non_empty else 10**9
        ratio = diff_ratio(original_code, candidate_code) if non_empty else 0.0

        tier0_ok = bool(non_empty and code_only and compile_ok and signature_preserved)

        # ---- Tier 1 (security proxy) ----
        sec_before: Dict[str, Any] = {"available": False}
        sec_after: Dict[str, Any] = {"available": False}

        if self.security_tool == "bandit":
            sec_before = run_bandit_on_code(original_code)
            sec_after = run_bandit_on_code(candidate_code)
        elif self.security_tool == "semgrep":
            sec_before = run_semgrep_on_code(original_code, config=self.semgrep_config)
            sec_after = run_semgrep_on_code(candidate_code, config=self.semgrep_config)

        sec_available = bool(sec_before.get("available")) and bool(sec_after.get("available"))
        s_before = security_score(sec_before)
        s_after = security_score(sec_after)
        security_improved_or_equal = (s_after <= s_before) if sec_available else True
        security_improved = (s_after < s_before) if sec_available else False
        accepted = bool(tier0_ok and security_improved)

        # ---- Score / rank ----
        score = (
            100.0 * (0 if non_empty else 1)
            + 80.0 * (0 if code_only else 1)
            + 70.0 * (0 if compile_ok else 1)
            + 60.0 * (0 if signature_preserved else 1)
            + 0.5 * changed
            + (0.0 if not sec_available else 5.0 * s_after)
        )

        rank_key = (
            not non_empty,
            not code_only,
            not compile_ok,
            not signature_preserved,
            changed,
            -ratio,
        )

        return VerifyResult(
            non_empty=non_empty,
            code_only=code_only,
            compile_ok=compile_ok,
            compile_msg=compile_msg,
            signature_preserved=signature_preserved,
            orig_signatures=orig_sigs,
            new_signatures=new_sigs,
            changed_lines=changed,
            diff_ratio=ratio,
            security_tool=self.security_tool,
            security_before=sec_before,
            security_after=sec_after,
            security_improved_or_equal=security_improved_or_equal,
            security_score_before=s_before,
            security_score_after=s_after,
            accepted=accepted,
            score=score,
            rank_key=rank_key,
        )