# phi_backend.py
from __future__ import annotations

from dataclasses import dataclass
from typing import Optional, List, Dict, Any

import torch
from transformers import AutoModelForCausalLM, AutoTokenizer

# Import your existing classes
from solver import RepairBackend, CandidateRepair, Strategy


def _extract_code_only(text: str) -> str:
    """
    Best-effort cleaner:
    - strips markdown fences if present
    - otherwise returns raw text
    """
    t = text.strip()

    # If model accidentally returns fenced code, extract inside the first fence
    if "```" in t:
        parts = t.split("```")
        # Usually pattern: [before, "python\n....", after]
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


class Phi4MiniRepairBackend(RepairBackend):
    """
    Local HF backend using microsoft/Phi-4-mini-instruct.
    """

    def __init__(
        self,
        model_id: str = "microsoft/Phi-4-mini-instruct",
        device: str = "cuda",
        torch_dtype: str = "auto",   # "auto", "float16", "bfloat16"
        max_new_tokens: int = 768,
        do_sample: bool = False,
        temperature_default: float = 0.0,
        top_p: float = 1.0,
        trust_remote_code: bool = True,
    ):
        self.model_id = model_id
        self.max_new_tokens = max_new_tokens
        self.do_sample = do_sample
        self.temperature_default = temperature_default
        self.top_p = top_p
        self.device = device

        # dtype selection
        dtype_value = torch_dtype
        if isinstance(torch_dtype, str):
            td = torch_dtype.lower()
            if td == "auto":
                dtype_value = "auto"
            elif td in {"float16", "fp16"}:
                dtype_value = torch.float16
            elif td in {"bfloat16", "bf16"}:
                dtype_value = torch.bfloat16
            elif td in {"float32", "fp32"}:
                dtype_value = torch.float32
            else:
                raise ValueError(f"Unsupported torch_dtype={torch_dtype}")

        self.tokenizer = AutoTokenizer.from_pretrained(model_id, trust_remote_code=trust_remote_code)
        self.model = AutoModelForCausalLM.from_pretrained(
            model_id,
            torch_dtype=dtype_value,
            trust_remote_code=trust_remote_code,
        ).to(self.device)
        self.model.eval()

        # Some tokenizers don't define pad token
        if self.tokenizer.pad_token_id is None and self.tokenizer.eos_token_id is not None:
            self.tokenizer.pad_token = self.tokenizer.eos_token

    def _build_messages(self, prompt: str) -> List[Dict[str, str]]:
        # Standard chat format for instruct models
        return [
            {
                "role": "system",
                "content": (
                    "You are a secure code repair assistant. "
                    "Return only valid Python code. "
                    "Do not include markdown fences or explanations."
                    "IMPORTANT: DO NOT DUPLICATE THE CODE!"
                ),
            },
            {"role": "user", "content": prompt},
        ]

    @torch.inference_mode()
    def generate(self, prompt: str, strategy: Strategy, original_code: str) -> CandidateRepair:
        messages = self._build_messages(prompt)

        # Use chat template if available
        if hasattr(self.tokenizer, "apply_chat_template"):
            model_inputs = self.tokenizer.apply_chat_template(
                messages,
                tokenize=True,
                add_generation_prompt=True,
                return_tensors="pt",
                return_dict=True,
            )
            model_inputs = {k: v.to(self.model.device) for k, v in model_inputs.items()}
        else:
            # Fallback to plain text prompt
            text = messages[0]["content"] + "\n\n" + messages[1]["content"]
            enc = self.tokenizer(text, return_tensors="pt")
            model_inputs = {k: v.to(self.model.device) for k, v in enc.items()}

        # Strategy temperature can override default if sampling is enabled
        use_temperature = strategy.temperature if strategy.temperature is not None else self.temperature_default
        gen_kwargs = {
            "max_new_tokens": self.max_new_tokens,
            "pad_token_id": self.tokenizer.pad_token_id,
            "eos_token_id": self.tokenizer.eos_token_id,
            "do_sample": self.do_sample,
        }
        if self.do_sample:
            gen_kwargs["temperature"] = max(use_temperature, 1e-5)
            gen_kwargs["top_p"] = self.top_p

        output_ids = self.model.generate(**model_inputs, **gen_kwargs)

        # Decode only newly generated tokens if possible
        input_len = model_inputs["input_ids"].shape[1]
        gen_only_ids = output_ids[0][input_len:]
        decoded = self.tokenizer.decode(gen_only_ids, skip_special_tokens=True)

        repaired_code = _extract_code_only(decoded)

        # Fallback: if model returns empty/garbage, keep original
        notes = []
        if not repaired_code.strip():
            repaired_code = original_code
            notes.append("empty_generation_fallback_to_original")

        return CandidateRepair(
            strategy=strategy,
            repaired_code=repaired_code,
            raw_response=decoded,
            notes=notes,
        )