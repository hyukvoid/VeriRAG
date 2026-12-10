"""Runtime configuration for VeriRAG backend.

Loads environment variables from project .env without exposing secrets in API outputs.
"""

from __future__ import annotations

import os
from pathlib import Path
from dotenv import load_dotenv

PROJECT_ROOT = Path(__file__).resolve().parent.parent
load_dotenv(PROJECT_ROOT / ".env")

POLICY_DIR = (PROJECT_ROOT / os.getenv("AUTORAG_POLICY_DIR", "./data/policies")).resolve()
MANIFEST_PATH = POLICY_DIR / "manifest.json"
AUTORAG_RUNTIME_DIR = PROJECT_ROOT / ".autorag-runtime"
AUTORAG_HOME = AUTORAG_RUNTIME_DIR / "home"
AUTORAG_CONFIG = AUTORAG_RUNTIME_DIR / "config.json"
AUTORAG_WORKSPACE = AUTORAG_RUNTIME_DIR / "workspace"
AUTORAG_MEMORY_PATH = AUTORAG_RUNTIME_DIR / "memory.md"

QWEN_BASE_URL = os.getenv("QWEN_BASE_URL", "").rstrip("/")
QWEN_API_KEY = os.getenv("QWEN_API_KEY", "")
QWEN_PRIMARY_MODEL = os.getenv("QWEN_MODEL", "qwen4-max")

DEFAULT_FALLBACK_CHAIN = ["qwen4-max", "qwen3.8-max", "glm-5.4", "kimi-k3"]


def get_model_chain() -> list[str]:
    """Return ordered LLM fallback chain starting with configured primary model."""
    chain: list[str] = []
    if QWEN_PRIMARY_MODEL:
        chain.append(QWEN_PRIMARY_MODEL)
    for model_id in DEFAULT_FALLBACK_CHAIN:
        if model_id not in chain:
            chain.append(model_id)
    return chain


def get_fallback_models() -> list[str]:
    """Return fallback model IDs after primary model."""
    chain = get_model_chain()
    return chain[1:] if len(chain) > 1 else []


def get_rerank_url() -> str:
    """Derive DashScope text-rerank endpoint from QWEN_BASE_URL."""
    if not QWEN_BASE_URL:
        return ""
    base_host = QWEN_BASE_URL
    if base_host.endswith("/compatible-mode/v1"):
        base_host = base_host[: -len("/compatible-mode/v1")]
    return f"{base_host}/api/v1/services/rerank/text-rerank/text-rerank"


EMBEDDING_MODEL = os.getenv("AUTORAG_EMBEDDING_MODEL", "text-embedding-v4")
RERANK_MODEL = os.getenv("AUTORAG_RERANK_MODEL", "qwen3-rerank")

# Runtime safety guardrails (AGENTS.md Binding Invariant #6)
REQUEST_TIMEOUT_MS = int(os.getenv("VERIRAG_REQUEST_TIMEOUT_MS", "180000"))
Z3_CHECK_TIMEOUT_MS = int(os.getenv("VERIRAG_Z3_TIMEOUT_MS", "5000"))
MAX_RETRIEVAL_EXTRA_ROUNDS = 2
MAX_QUERIES_PER_ROUND = 3
MAX_UNKNOWN_BOOLEANS = 3
DEFAULT_TOP_K = 6
MAX_BODY_BYTES = 16 * 1024
