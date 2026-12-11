"""Runtime configuration for VeriRAG core & optional Web Playground.

Zero Node/AutoRAG dependencies. Supports generic LLM_* env vars (OpenAI, Gemini, Ollama, Qwen, etc.)
with full backward compatibility for QWEN_* variables.
"""

from __future__ import annotations

import os
from pathlib import Path

try:
    from dotenv import load_dotenv
except ImportError:  # pragma: no cover - optional when running zero-key MCP only
    load_dotenv = None  # type: ignore[assignment]

PROJECT_ROOT = Path(__file__).resolve().parent.parent
if load_dotenv is not None and (PROJECT_ROOT / ".env").exists():
    load_dotenv(PROJECT_ROOT / ".env")

_raw_policy_dir = (
    os.getenv("VERIRAG_POLICY_DIR")
    or os.getenv("AUTORAG_POLICY_DIR")
    or "./data/policies"
)
POLICY_DIR = (PROJECT_ROOT / _raw_policy_dir).resolve()
MANIFEST_PATH = POLICY_DIR / "manifest.json"
RUNTIME_LOG_DIR = PROJECT_ROOT / ".verirag-runtime"

LLM_BASE_URL = (os.getenv("LLM_BASE_URL") or os.getenv("QWEN_BASE_URL") or "").rstrip("/")
LLM_API_KEY = os.getenv("LLM_API_KEY") or os.getenv("QWEN_API_KEY") or ""
LLM_PRIMARY_MODEL = os.getenv("LLM_MODEL") or os.getenv("QWEN_MODEL") or "qwen4-max"

# Backward-compatible aliases
QWEN_BASE_URL = LLM_BASE_URL
QWEN_API_KEY = LLM_API_KEY
QWEN_PRIMARY_MODEL = LLM_PRIMARY_MODEL

DEFAULT_FALLBACK_CHAIN = [
    m.strip()
    for m in os.getenv("LLM_FALLBACK_MODELS", "qwen4-max,qwen3.8-max,glm-5.4,kimi-k3").split(",")
    if m.strip()
]


def get_model_chain() -> list[str]:
    """Return ordered LLM fallback chain starting with configured primary model."""
    chain: list[str] = []
    if LLM_PRIMARY_MODEL:
        chain.append(LLM_PRIMARY_MODEL)
    for model_id in DEFAULT_FALLBACK_CHAIN:
        if model_id not in chain:
            chain.append(model_id)
    return chain


def get_fallback_models() -> list[str]:
    chain = get_model_chain()
    return chain[1:] if len(chain) > 1 else []


# Runtime safety guardrails
REQUEST_TIMEOUT_MS = int(os.getenv("VERIRAG_REQUEST_TIMEOUT_MS", "240000"))
Z3_CHECK_TIMEOUT_MS = int(os.getenv("VERIRAG_Z3_TIMEOUT_MS", "5000"))
MAX_RETRIEVAL_EXTRA_ROUNDS = 2
MAX_UNKNOWN_BOOLEANS = 3
DEFAULT_TOP_K = 8
MAX_BODY_BYTES = 16 * 1024
