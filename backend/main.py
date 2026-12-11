"""VeriRAG FastAPI Application (127.0.0.1:8000 loopback only).

Strictly conforms to API_CONTRACT.md v1.1 (SSOT):
- GET  /api/health
- GET  /api/policies
- POST /api/verify  (including z3_analysis.smt2 verbatim SMT-LIB2 string)
- POST /api/index
- GET  /api/runs/{run_id}
- GET  /api/benchmark/results
"""

from __future__ import annotations

import asyncio
import io
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any

from fastapi import FastAPI, File, Form, Request, UploadFile
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from pydantic import BaseModel
from pypdf import PdfReader

from backend.config import MAX_BODY_BYTES, REQUEST_TIMEOUT_MS, get_fallback_models
from backend.llm_client import LLMClient, reset_request_llm_override, set_request_llm_override
from backend.manifest import (
    clear_manifest_caches,
    get_manifest_by_id,
    get_policy_meta_list,
    load_manifest,
    load_policy_text,
    register_uploaded_policy,
    remove_uploaded_policy,
)
from backend.retriever import LocalBM25Retriever
from backend.models import (
    AutoRAGHealth,
    ErrorEnvelope,
    HealthResponse,
    LLMHealth,
    PoliciesResponse,
    PolicyUploadResponse,
    StructuredErrorBody,
    VerifyRequestIn,
    VerifyResponse,
    Z3Health,
)
from backend.orchestrator import VeriRAGOrchestrator
from backend.z3_engine import get_z3_version


autorag_client: LocalBM25Retriever
llm_client: LLMClient
orchestrator: VeriRAGOrchestrator


@asynccontextmanager
async def lifespan(app: FastAPI):
    global autorag_client, llm_client, orchestrator
    autorag_client = LocalBM25Retriever()
    await autorag_client.start()
    llm_client = LLMClient()
    orchestrator = VeriRAGOrchestrator(autorag=autorag_client, llm=llm_client)
    try:
        yield
    finally:
        await autorag_client.aclose()
        await llm_client.aclose()


app = FastAPI(
    title="VeriRAG Neuro-Symbolic Policy Verification API",
    version="1.1.0",
    lifespan=lifespan,
)

# CORS strictly for local Vite frontend direct calls
app.add_middleware(
    CORSMiddleware,
    allow_origins=[
        "http://localhost:5173",
        "http://127.0.0.1:5173",
    ],
    allow_credentials=False,
    allow_methods=["GET", "POST", "DELETE", "OPTIONS"],
    allow_headers=["Content-Type", "X-LLM-API-Key", "X-LLM-Base-URL", "X-LLM-Model"],
)


@app.middleware("http")
async def bind_byok_llm_headers(request: Request, call_next):
    """Apply optional per-request BYOK LLM headers safely in memory (never logged or persisted)."""
    token = set_request_llm_override(
        base_url=request.headers.get("x-llm-base-url"),
        api_key=request.headers.get("x-llm-api-key"),
        model=request.headers.get("x-llm-model"),
    )
    try:
        return await call_next(request)
    finally:
        reset_request_llm_override(token)


def _error_response(
    status_code: int,
    code: str,
    message: str,
    phase: str,
    retriable: bool = False,
) -> JSONResponse:
    env = ErrorEnvelope(
        error=StructuredErrorBody(
            code=code,  # type: ignore[arg-type]
            message=message,
            phase=phase,
            retriable=retriable,
        )
    )
    return JSONResponse(status_code=status_code, content=env.model_dump())


MAX_UPLOAD_BYTES = 10 * 1024 * 1024  # 10 MB for policy document uploads


@app.middleware("http")
async def enforce_body_size_limit(request: Request, call_next):
    if request.method in ("POST", "PUT", "PATCH"):
        limit = MAX_UPLOAD_BYTES if request.url.path == "/api/policies/upload" else MAX_BODY_BYTES
        content_length = request.headers.get("content-length")
        if content_length and content_length.isdigit() and int(content_length) > limit:
            return _error_response(
                400,
                "INVALID_INPUT",
                f"Request body exceeds {limit} bytes limit",
                "VALIDATING",
                retriable=False,
            )
        if request.url.path != "/api/policies/upload":
            body = await request.body()
            if len(body) > limit:
                return _error_response(
                    400,
                    "INVALID_INPUT",
                    f"Request body exceeds {limit} bytes limit",
                    "VALIDATING",
                    retriable=False,
                )
    return await call_next(request)


@app.exception_handler(RequestValidationError)
async def handle_validation_error(_request: Request, exc: RequestValidationError):
    errs = exc.errors()
    msg = errs[0].get("msg", "Invalid request schema") if errs else "Invalid request schema"
    loc = ".".join(str(p) for p in (errs[0].get("loc") or [])) if errs else ""
    detail = f"{loc}: {msg}" if loc else msg
    return _error_response(400, "INVALID_INPUT", detail, "VALIDATING", retriable=False)


@app.get("/api/health", response_model=HealthResponse)
async def health() -> HealthResponse:
    # Live probe of AutoRAG, LLM, and Z3
    (ar_ok, ar_ver, ar_count), (llm_ok, primary_model) = await asyncio.gather(
        autorag_client.check_health(),
        llm_client.health_check(),
    )
    try:
        import z3

        probe = z3.Solver()
        probe.add(z3.Int("x") > 0)
        z3_ok = probe.check() == z3.sat
        z3_ver = get_z3_version()
    except Exception:
        z3_ok = False
        z3_ver = "unavailable"

    overall = "ok" if (ar_ok and llm_ok and z3_ok) else "degraded"
    return HealthResponse(
        status=overall,
        synthetic_corpus=True,
        autorag=AutoRAGHealth(ok=ar_ok, version=ar_ver, indexed_count=ar_count),
        llm=LLMHealth(
            ok=llm_ok,
            primary_model=primary_model,
            fallback_models=get_fallback_models(),
        ),
        z3=Z3Health(ok=z3_ok, version=z3_ver),
    )


@app.get("/api/policies", response_model=PoliciesResponse)
async def list_policies() -> PoliciesResponse:
    return PoliciesResponse(policies=get_policy_meta_list())


@app.get("/api/policies/{doc_id}/content")
async def get_policy_content(doc_id: str):
    manifest_by_id = get_manifest_by_id()
    entry = manifest_by_id.get(doc_id)
    if entry is None:
        return _error_response(404, "NOT_FOUND", f"Policy '{doc_id}' not found", "LOOKUP", retriable=False)
    return {
        "doc_id": entry.id,
        "filename": entry.filename,
        "title": entry.title,
        "content": load_policy_text(entry.id),
    }


ALLOWED_UPLOAD_EXTENSIONS = {".pdf", ".txt", ".md"}
ALLOWED_AUTHORITY_TIERS = {"OFFICIAL_POLICY", "FORMAL_WAIVER", "INFORMAL_EMAIL_CHAT"}


@app.delete("/api/policies/{doc_id}")
async def delete_policy(doc_id: str):
    """Delete an uploaded policy (file + manifest record) and fully re-index AutoRAG so it can no longer be retrieved."""
    try:
        removed = remove_uploaded_policy(doc_id)
    except KeyError:
        return _error_response(404, "NOT_FOUND", f"Policy '{doc_id}' not found", "LOOKUP", retriable=False)
    except PermissionError:
        return _error_response(
            403,
            "INVALID_INPUT",  # StructuredError codes are a closed set (API_CONTRACT §1.1); HTTP 403 carries the meaning
            f"Policy '{doc_id}' is part of the base corpus; only uploaded documents (*-UPL-*) can be deleted",
            "VALIDATING",
            retriable=False,
        )
    except ValueError as exc:
        return _error_response(400, "INVALID_INPUT", str(exc), "VALIDATING", retriable=False)

    # Full rebuild (force) so stale chunks/embeddings of the deleted file are dropped from the AutoRAG index
    index_diag = await autorag_client.refresh_index(full=True)
    record = removed["record"]
    return {
        "doc_id": record.get("id"),
        "filename": record.get("filename"),
        "deleted": True,
        "file_removed": removed["file_removed"],
        "indexed_count": len(load_manifest()),
        "index_ok": bool(index_diag.get("ok", True)),
        "index_elapsed_ms": index_diag.get("elapsed_ms"),
    }


@app.post("/api/policies/upload", response_model=PolicyUploadResponse)
async def upload_policy(
    file: UploadFile = File(...),
    authority_tier: str = Form("OFFICIAL_POLICY"),
):
    tier = (authority_tier or "OFFICIAL_POLICY").strip().upper()
    if tier not in ALLOWED_AUTHORITY_TIERS:
        return _error_response(
            400,
            "INVALID_INPUT",
            f"authority_tier must be one of {sorted(ALLOWED_AUTHORITY_TIERS)}",
            "VALIDATING",
            retriable=False,
        )

    orig_name = Path(file.filename or "").name
    ext = Path(orig_name).suffix.lower()
    if not orig_name or ext not in ALLOWED_UPLOAD_EXTENSIONS:
        return _error_response(
            400,
            "INVALID_INPUT",
            f"Unsupported file extension '{ext or '(none)'}'. Allowed: .pdf, .txt, .md",
            "VALIDATING",
            retriable=False,
        )

    raw_bytes = await file.read()
    if not raw_bytes:
        return _error_response(
            400,
            "INVALID_INPUT",
            "Uploaded file is empty",
            "VALIDATING",
            retriable=False,
        )
    if len(raw_bytes) > MAX_UPLOAD_BYTES:
        return _error_response(
            400,
            "INVALID_INPUT",
            f"Uploaded file exceeds {MAX_UPLOAD_BYTES} bytes limit",
            "VALIDATING",
            retriable=False,
        )

    if ext == ".pdf":
        try:
            reader = PdfReader(io.BytesIO(raw_bytes))
            page_blocks: list[str] = []
            for idx, page in enumerate(reader.pages, start=1):
                extracted = (page.extract_text() or "").strip()
                if extracted:
                    if len(reader.pages) > 1:
                        page_blocks.append(f"## Page {idx}\n\n{extracted}")
                    else:
                        page_blocks.append(extracted)
            if not page_blocks:
                return _error_response(
                    400,
                    "INVALID_INPUT",
                    "PDF contains no extractable text",
                    "VALIDATING",
                    retriable=False,
                )
            stem_title = Path(orig_name).stem.replace("_", " ").replace("-", " ").strip() or "업로드 PDF 규정"
            text_content = f"# {stem_title}\n\n" + "\n\n".join(page_blocks) + "\n"
            target_ext = ".md"
        except Exception as exc:
            return _error_response(
                400,
                "INVALID_INPUT",
                f"Failed to parse PDF file: {type(exc).__name__}",
                "VALIDATING",
                retriable=False,
            )
    else:
        try:
            text_content = raw_bytes.decode("utf-8-sig")
        except UnicodeDecodeError:
            return _error_response(
                400,
                "INVALID_INPUT",
                "Text/Markdown file must be valid UTF-8",
                "VALIDATING",
                retriable=False,
            )
        if not text_content.strip():
            return _error_response(
                400,
                "INVALID_INPUT",
                "Uploaded text file is empty",
                "VALIDATING",
                retriable=False,
            )
        target_ext = ext

    entry = register_uploaded_policy(
        original_filename=orig_name,
        target_ext=target_ext,
        text_content=text_content,
        authority_tier=tier,
    )

    # Immediately refresh AutoRAG Lite index so subsequent /api/verify retrieves the new policy
    index_diag = await autorag_client.refresh_index(full=False)
    indexed_count = len(load_manifest())

    return PolicyUploadResponse(
        doc_id=entry.id,
        filename=entry.filename,
        title=entry.title,
        authority_tier=entry.authority_tier,
        indexed_count=indexed_count,
        index_ok=bool(index_diag.get("ok", True)),
    )


@app.post("/api/verify", response_model=VerifyResponse)
async def verify(req: VerifyRequestIn):
    try:
        result = await asyncio.wait_for(
            orchestrator.verify(req),
            timeout=REQUEST_TIMEOUT_MS / 1000.0,
        )
        return result
    except asyncio.TimeoutError:
        return _error_response(
            408,
            "SOLVER_TIMEOUT",
            f"Verification exceeded {REQUEST_TIMEOUT_MS}ms timeout",
            "VERIFYING",
            retriable=True,
        )
    except RuntimeError as exc:
        import sys

        msg = str(exc)
        print(f"[POST /api/verify RuntimeError] {msg}", file=sys.stderr, flush=True)
        if "autorag" in msg.lower():
            return _error_response(500, "RETRIEVAL_FAILED", msg, "RETRIEVING", retriable=True)
        if "model" in msg.lower() or "extraction" in msg.lower():
            return _error_response(500, "EXTRACTION_FAILED", msg, "EXTRACTING", retriable=True)
        return _error_response(500, "SOLVER_UNAVAILABLE", msg, "VERIFYING", retriable=True)
    except Exception as exc:
        import traceback

        traceback.print_exc()
        return _error_response(
            500,
            "SOLVER_UNAVAILABLE",
            f"Unexpected verification error: {type(exc).__name__}",
            "VERIFYING",
            retriable=False,
        )


class IndexRequestIn(BaseModel):
    corpus_id: str = "verirag-universal-rules-v2"
    full: bool = False


@app.post("/api/index")
async def trigger_index(body: IndexRequestIn) -> dict[str, Any]:
    clear_manifest_caches()
    diag = await autorag_client.refresh_index(full=body.full)
    return diag


@app.get("/api/runs/{run_id}")
async def get_run(run_id: str):
    res = orchestrator.get_run(run_id)
    if res is None:
        return _error_response(404, "NOT_FOUND", f"Run {run_id} not found", "LOOKUP", retriable=False)
    return res


@app.get("/api/benchmark/results")
async def benchmark_results() -> dict[str, Any]:
    return {"status": "not_run"}


def run_server() -> None:
    import uvicorn

    uvicorn.run("backend.main:app", host="127.0.0.1", port=8000, reload=False)


if __name__ == "__main__":
    run_server()
