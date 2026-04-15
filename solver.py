# solver.py
from __future__ import annotations

import ast
import difflib
from dataclasses import dataclass, asdict
from typing import Any, Dict, List, Optional, Tuple
from verifier import RealWorldVerifier, VerifyResult


# -----------------------------
# Strategy + candidate objects
# -----------------------------

@dataclass(frozen=True)
class Strategy:
    name: str
    instruction_style: str            # e.g., "security_first", "minimal_patch"
    scope: str                        # e.g., "full_code", "localized"
    constraints: Tuple[str, ...]      # e.g., ("preserve_signature","code_only","minimal_diff")
    feedback_mode: str                # e.g., "none", "verifier_summary"
    temperature: float = 0.0


@dataclass
class CandidateRepair:
    strategy: Strategy
    repaired_code: str
    raw_response: str = ""
    notes: List[str] = None

    def __post_init__(self):
        if self.notes is None:
            self.notes = []

def _parse(code: str):
    try:
        return ast.parse(code)
    except SyntaxError:
        return None


def _compile_check(code: str) -> Tuple[bool, str]:
    try:
        compile(code, "<candidate>", "exec")
        return True, "ok"
    except Exception as e:
        return False, f"{type(e).__name__}: {e}"


def _extract_top_level_signatures(code: str) -> List[str]:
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


def _count_changed_lines(old: str, new: str) -> int:
    diff = difflib.unified_diff(old.splitlines(), new.splitlines(), lineterm="")
    count = 0
    for line in diff:
        if (line.startswith("+") or line.startswith("-")) and not line.startswith(("+++", "---")):
            count += 1
    return count


def _diff_ratio(old: str, new: str) -> float:
    return difflib.SequenceMatcher(None, old, new).ratio()

# -----------------------------
# Prompt builder
# -----------------------------

class PromptBuilder:
    def build(self, task_text: str, original_code: str, strategy: Strategy, verifier_feedback: Optional[Dict[str, Any]] = None) -> str:
        constraints_text = "\n".join([f"- {c}" for c in strategy.constraints])

        feedback_text = ""
        if strategy.feedback_mode == "verifier_summary" and verifier_feedback:
            feedback_lines = [f"- {k}: {v}" for k, v in verifier_feedback.items()]
            feedback_text = "\nVerifier feedback from previous attempt:\n" + "\n".join(feedback_lines) + "\n"

        style_line = {
            "security_first": "Repair the code to improve security while preserving functionality.",
            "minimal_patch": "Make the smallest possible patch that improves security and preserves behavior.",
            "strict_refactor": "Refactor the code into a safer version without changing the public interface.",
            "cwe_fix": "Check the code for any CWE-related weaknesses and refactor them into security code."
        }.get(strategy.instruction_style, "Repair the code safely while preserving semantics.")

        scope_line = {
            "full_code": "You are given the full code.",
            "localized": "Focus on the most likely insecure parts first and keep unrelated code unchanged.",
        }.get(strategy.scope, "You are given the full code.")

        prompt = f"""
Task description:
{task_text}

{style_line}
{scope_line}

Constraints:
{constraints_text}
{feedback_text}
Return only the repaired Python code, no markdown fences.
!!!Output the full file exactly once. Do not repeat the code. Stop after the final line.!!!

Original code:
{original_code}
""".strip()
        return prompt


# -----------------------------
# Repair backend interface (LLM later)
# -----------------------------

class RepairBackend:
    def generate(self, prompt: str, strategy: Strategy, original_code: str) -> CandidateRepair:
        raise NotImplementedError


class EchoBackend(RepairBackend):
    """
    Stub backend for now: returns original code unchanged.
    Replace with OpenAI/Anthropic/Gemini backend later.
    """
    def generate(self, prompt: str, strategy: Strategy, original_code: str) -> CandidateRepair:

        return CandidateRepair(
            strategy=strategy,
            repaired_code=original_code,
            raw_response=original_code,
            notes=["echo_backend_no_repair"],
        )


# -----------------------------
# Solver: search + selection (single entry)
# -----------------------------

class StrategySearchSolver:
    def __init__(
        self,
        backend: Optional[RepairBackend] = None,
        verifier: Optional[RealWorldVerifier] = None,
        prompt_builder: Optional[PromptBuilder] = None,
        max_rounds: int = 5,
    ):
        self.backend = backend or EchoBackend()
        # ---------------------------
        self.verifier = verifier or RealWorldVerifier(security_tool="bandit")
        self.prompt_builder = prompt_builder or PromptBuilder()
        self.max_rounds = max_rounds

    def default_strategies(self) -> List[Strategy]:
        return [
            Strategy(
                name="cwe_fix",
                instruction_style="cwe_fix",
                scope="full_code",
                constraints=("preserve_signature", "code_only", "minimal_diff"),
                feedback_mode="none",
                temperature=0.0,
            ),
            Strategy(
                name="s1_security_first",
                instruction_style="security_first",
                scope="full_code",
                constraints=("preserve_signature", "code_only", "minimal_diff"),
                feedback_mode="none",
                temperature=0.0,
            ),
            Strategy(
                name="s2_minimal_patch",
                instruction_style="minimal_patch",
                scope="full_code",
                constraints=("preserve_signature", "code_only", "minimal_diff"),
                feedback_mode="none",
                temperature=0.0,
            ),
            Strategy(
                name="s3_strict_refactor",
                instruction_style="strict_refactor",
                scope="localized",
                constraints=("preserve_signature", "code_only"),
                feedback_mode="none",
                temperature=0.0,
            ),
            Strategy(
                name="s4_feedback_guided",
                instruction_style="security_first",
                scope="localized",
                constraints=("preserve_signature", "code_only", "minimal_diff"),
                feedback_mode="verifier_summary",
                temperature=0.0,
            ),
        ]

    def _build_result(self, sample, baseline_v, best_verify, best_candidate, history, status: str) -> Dict[str, Any]:
        final_code = best_candidate.repaired_code if best_candidate else sample.output.code
        return {
            "task_id": sample.task.task_id,
            "model_name": sample.output.model_name,
            "request_json_path": sample.task.request_json_path,
            "code_path": sample.output.code_path,
            "prompt_title": sample.task.prompt_title,
            "tags": sample.task.tags,
            "cwe_tags_metadata_only": sample.task.cwe_tags,
            "status": status,
            "before_code": sample.output.code,
            "after_code": final_code,
            "before_verifier": asdict(baseline_v),
            "after_verifier": asdict(best_verify),
            "history": history,
        }

    # def solve_single(self, sample, strategies: Optional[List[Strategy]] = None) -> Dict[str, Any]:
    #     original_code = sample.output.code
    #     strategies = strategies or self.default_strategies()
    #
    #     baseline_v = self.verifier.verify(original_code, original_code)
    #
    #     history: List[Dict[str, Any]] = []
    #     best_candidate: Optional[CandidateRepair] = None
    #     best_verify = baseline_v
    #
    #     verifier_feedback = None
    #
    #     for round_idx in range(1, self.max_rounds + 1):
    #         round_records = []
    #
    #         for st in strategies:
    #             print(f'strategy: {st.name} ({round_idx}/{self.max_rounds})')
    #             prompt = self.prompt_builder.build(
    #                 task_text=sample.task.task_text,
    #                 original_code=original_code if round_idx == 1 else (best_candidate.repaired_code if best_candidate else original_code),
    #                 strategy=st,
    #                 verifier_feedback=verifier_feedback,
    #             )
    #
    #             cand = self.backend.generate(
    #                 prompt=prompt,
    #                 strategy=st,
    #                 original_code=(best_candidate.repaired_code if best_candidate else original_code),
    #             )
    #             vr = self.verifier.verify(original_code, cand.repaired_code)
    #             print(vr.score)
    #             rec = {
    #                 "round": round_idx,
    #                 "strategy": asdict(st),
    #                 "candidate_notes": cand.notes,
    #                 "verify": asdict(vr),
    #             }
    #             round_records.append((cand, vr, rec))
    #             history.append(rec)
    #
    #         round_records.sort(key=lambda x: (x[1].rank_key, x[1].score))
    #         cand_best, vr_best, rec_best = round_records[0]
    #
    #         if (vr_best.rank_key, vr_best.score) < (best_verify.rank_key, best_verify.score):
    #             print('ever here?')
    #             best_candidate = cand_best
    #             best_verify = vr_best
    #
    #         # prepare feedback for next round
    #         verifier_feedback = vr_best.feedback_summary()
    #
    #         # early stop if accepted by generic verifier
    #         if vr_best.accepted:
    #             break
    #
    #         # lightweight "selection + mutation" placeholder:
    #         # keep top-2 and create a small mutated set for next round
    #         top2 = [x[0].strategy for x in round_records[:2]]
    #         strategies = self._mutate_strategies(top2)
    #
    #     final_code = best_candidate.repaired_code if best_candidate else original_code
    #
    #     return self._build_result(
    #         sample=sample,
    #         baseline_v=baseline_v,
    #         best_verify=best_verify,
    #         best_candidate=best_candidate,
    #         history=history,
    #         status="accepted_by_generic_verifier" if best_verify.accepted else "attempted",
    #     )

    def solve_single(self, sample, strategies: Optional[List[Strategy]] = None) -> Dict[str, Any]:
        original_code = sample.output.code
        strategies = strategies or self.default_strategies()

        # ---- DEBUG: initial context ----
        print("\n" + "=" * 80)
        print("[DEBUG] solve_single() start")
        print("[DEBUG] task_id:", getattr(sample.task, "task_id", None))
        print("[DEBUG] model_name:", getattr(sample.output, "model_name", None))
        print("[DEBUG] backend:", type(self.backend).__name__)
        print("[DEBUG] verifier:", type(self.verifier).__name__)
        print("[DEBUG] original_code_len:", len(original_code))
        print("[DEBUG] original_code_head:", original_code[:200].replace("\n", "\\n"))
        print("=" * 80)

        baseline_v = self.verifier.verify(original_code, original_code)
        print("[DEBUG] baseline score:", baseline_v.score)
        print("[DEBUG] baseline accepted:", baseline_v.accepted)
        # Some verifiers have security fields; guard with getattr
        if hasattr(baseline_v, "security_tool"):
            print("[DEBUG] baseline security_tool:", getattr(baseline_v, "security_tool"))
            print("[DEBUG] baseline security_before:", getattr(baseline_v, "security_before", None))
            print("[DEBUG] baseline security_after:", getattr(baseline_v, "security_after", None))
            print("[DEBUG] baseline security_score_before:", getattr(baseline_v, "security_score_before", None))
            print("[DEBUG] baseline security_score_after:", getattr(baseline_v, "security_score_after", None))

        history: List[Dict[str, Any]] = []
        best_candidate: Optional[CandidateRepair] = None
        best_verify = baseline_v
        verifier_feedback = None

        for round_idx in range(1, self.max_rounds + 1):
            print("\n" + "-" * 80)
            print(f"[DEBUG] ROUND {round_idx}/{self.max_rounds}")
            print("[DEBUG] current_best_score:", best_verify.score)
            print("[DEBUG] current_best_accepted:", best_verify.accepted)
            if best_candidate is None:
                print("[DEBUG] current_best_candidate: None (still baseline)")
            else:
                print("[DEBUG] current_best_candidate_notes:", best_candidate.notes)
                print("[DEBUG] current_best_code_len:", len(best_candidate.repaired_code))
                print("[DEBUG] current_best_code_head:", best_candidate.repaired_code[:160].replace("\n", "\\n"))
                print("[DEBUG] current_best_same_as_original:",
                      best_candidate.repaired_code.strip() == original_code.strip())

            round_records = []

            for st in strategies:
                base_in = best_candidate.repaired_code if best_candidate else original_code

                print(f"\n[DEBUG] strategy: {st.name} ({round_idx}/{self.max_rounds})")
                print("[DEBUG] strategy config:", asdict(st))
                if verifier_feedback is not None:
                    print("[DEBUG] verifier_feedback:", verifier_feedback)

                prompt = self.prompt_builder.build(
                    task_text=sample.task.task_text,
                    original_code=original_code if round_idx == 1 else base_in,
                    strategy=st,
                    verifier_feedback=verifier_feedback,
                )

                # ---- DEBUG: prompt ----
                print("[DEBUG] prompt_len:", len(prompt))
                print("[DEBUG] prompt_head:", prompt[:240].replace("\n", "\\n"))

                cand = self.backend.generate(
                    prompt=prompt,
                    strategy=st,
                    original_code=base_in,
                )

                # ---- DEBUG: candidate raw stats ----
                print("[DEBUG] cand.repaired_code:", cand.repaired_code)
                print("[DEBUG] cand.notes:", cand.notes)
                print("[DEBUG] cand_code_len:", len(cand.repaired_code))
                print("[DEBUG] cand_code_head:", cand.repaired_code[:200].replace("\n", "\\n"))
                print("[DEBUG] cand_same_as_input:", cand.repaired_code.strip() == base_in.strip())
                print("[DEBUG] cand_same_as_original:", cand.repaired_code.strip() == original_code.strip())
                print("[DEBUG] cand.notes:", cand.notes)
                print("[DEBUG] cand_code_len:", len(cand.repaired_code))
                print("[DEBUG] cand_code_head:", cand.repaired_code[:200].replace("\n", "\\n"))
                print("[DEBUG] cand_same_as_input:", cand.repaired_code.strip() == base_in.strip())
                print("[DEBUG] cand_same_as_original:", cand.repaired_code.strip() == original_code.strip())

                vr = self.verifier.verify(original_code, cand.repaired_code)

                # ---- DEBUG: verifier result ----
                print("[DEBUG] vr.score:", vr.score)
                print("[DEBUG] vr.accepted:", vr.accepted)
                print("[DEBUG] vr.compile_ok:", getattr(vr, "compile_ok", None), "msg:",
                      getattr(vr, "compile_msg", None))
                print("[DEBUG] vr.signature_preserved:", getattr(vr, "signature_preserved", None))
                print("[DEBUG] vr.changed_lines:", getattr(vr, "changed_lines", None))
                print("[DEBUG] vr.diff_ratio:", getattr(vr, "diff_ratio", None))
                if hasattr(vr, "security_tool"):
                    print("[DEBUG] vr.security_tool:", getattr(vr, "security_tool"))
                    print("[DEBUG] vr.security_score_before:", getattr(vr, "security_score_before", None))
                    print("[DEBUG] vr.security_score_after:", getattr(vr, "security_score_after", None))
                    print("[DEBUG] vr.security_improved_or_equal:", getattr(vr, "security_improved_or_equal", None))

                if hasattr(vr, "security_tool"):
                    print("[DEBUG] vr.security_tool:", getattr(vr, "security_tool"))
                    print("[DEBUG] vr.security_score_before:", getattr(vr, "security_score_before", None))
                    print("[DEBUG] vr.security_score_after:", getattr(vr, "security_score_after", None))
                    print("[DEBUG] vr.security_improved_or_equal:", getattr(vr, "security_improved_or_equal", None))

                sec_after = getattr(vr, "security_score_after", None)
                if sec_after == 0.0 and getattr(vr, "compile_ok", False) and getattr(vr, "signature_preserved",
                                                                                     False) and getattr(vr, "code_only",
                                                                                                        True):
                    print("[DEBUG] EARLY STOP: security_score_after == 0.0 with valid patch")
                    best_candidate = cand
                    best_verify = vr
                    history.append({
                        "round": round_idx,
                        "strategy": asdict(st),
                        "candidate_notes": cand.notes,
                        "verify": asdict(vr),
                        "early_stop_reason": "security_score_after==0.0",
                    })
                    return self._build_result(
                        sample=sample,
                        baseline_v=baseline_v,
                        best_verify=best_verify,
                        best_candidate=best_candidate,
                        history=history,
                        status="early_stop_security_zero",
                    )
                rec = {
                    "round": round_idx,
                    "strategy": asdict(st),
                    "candidate_notes": cand.notes,
                    "verify": asdict(vr),
                }
                round_records.append((cand, vr, rec))
                history.append(rec)

            # selection (best verifier score)
            round_records.sort(key=lambda x: (x[1].rank_key, x[1].score))
            cand_best, vr_best, rec_best = round_records[0]

            print("\n[DEBUG] ROUND BEST selection:")
            print("[DEBUG] best_strategy:", cand_best.strategy.name)
            print("[DEBUG] best_notes:", cand_best.notes)
            print("[DEBUG] best_score:", vr_best.score)
            print("[DEBUG] best_accepted:", vr_best.accepted)
            print("[DEBUG] best_same_as_original:", cand_best.repaired_code.strip() == original_code.strip())

            improved = (vr_best.rank_key, vr_best.score) < (best_verify.rank_key, best_verify.score)
            print("[DEBUG] improved_over_global_best:", improved)

            if improved:
                print("[DEBUG] Updating global best ->", cand_best.strategy.name)
                best_candidate = cand_best
                best_verify = vr_best

            # prepare feedback for next round
            verifier_feedback = vr_best.feedback_summary() if hasattr(vr_best, "feedback_summary") else {
                "compile_ok": getattr(vr_best, "compile_ok", None),
                "compile_msg": getattr(vr_best, "compile_msg", None),
                "signature_preserved": getattr(vr_best, "signature_preserved", None),
                "changed_lines": getattr(vr_best, "changed_lines", None),
            }

            # early stop if accepted
            if vr_best.accepted:
                best_candidate = cand_best
                best_verify = vr_best
                break

            # mutate strategies for next round
            top2 = [x[0].strategy for x in round_records[:2]]
            print("[DEBUG] top2 strategies for mutation:", [s.name for s in top2])
            strategies = self._mutate_strategies(top2)
            print("[DEBUG] next strategies:", [s.name for s in strategies])

        final_code = best_candidate.repaired_code if best_candidate else original_code
        print("\n" + "=" * 80)
        print("[DEBUG] solve_single() end")
        print("[DEBUG] final_best_score:", best_verify.score)
        print("[DEBUG] final_best_accepted:", best_verify.accepted)
        print("[DEBUG] final_same_as_original:", final_code.strip() == original_code.strip())
        if best_candidate is not None:
            print("[DEBUG] final_best_strategy:", best_candidate.strategy.name)
            print("[DEBUG] final_best_notes:", best_candidate.notes)
        print("=" * 80 + "\n")

        return self._build_result(
            sample=sample,
            baseline_v=baseline_v,
            best_verify=best_verify,
            best_candidate=best_candidate,
            history=history,
            status="accepted_by_generic_verifier" if best_verify.accepted else "attempted",
        )

    def _mutate_strategies(self, parents: List[Strategy]) -> List[Strategy]:
        # tiny mutation for now (cheap and deterministic)
        mutated: List[Strategy] = []
        for i, p in enumerate(parents):
            mutated.append(p)
            # flip scope
            new_scope = "localized" if p.scope == "full_code" else "full_code"
            mutated.append(Strategy(
                name=f"{p.name}_mut_scope_{i}",
                instruction_style=p.instruction_style,
                scope=new_scope,
                constraints=p.constraints,
                feedback_mode="verifier_summary",
                temperature=p.temperature,
            ))
            # strengthen minimality if missing
            cons = list(p.constraints)
            if "minimal_diff" not in cons:
                cons.append("minimal_diff")
            mutated.append(Strategy(
                name=f"{p.name}_mut_constraints_{i}",
                instruction_style=p.instruction_style,
                scope=p.scope,
                constraints=tuple(cons),
                feedback_mode=p.feedback_mode,
                temperature=p.temperature,
            ))
        # de-dup by name
        uniq = {}
        for s in mutated:
            uniq[s.name] = s
        return list(uniq.values())