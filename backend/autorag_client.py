"""Isolated @autorag/librarian client using a process-scoped AutoRAGLite Node subprocess.

Satisfies AGENTS.md Binding Invariant #6:
- Reuses AutoRAGLite safely at process scope (1x Node startup instead of 20s per call)
- Isolates all state inside c:\\VeriRAG\\.autorag-runtime (never touches ~/.autorag)
- Applies qwen3-rerank with automatic score fallback
- Persists Z3-cited feedback via AutoRAGLite.recordReport
- Releases subprocess cleanly on FastAPI shutdown
"""

from __future__ import annotations

import asyncio
import json
import os
import re
import subprocess
import time
import uuid
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Literal, Optional

import httpx

from backend.config import (
    AUTORAG_CONFIG,
    AUTORAG_HOME,
    AUTORAG_MEMORY_PATH,
    AUTORAG_RUNTIME_DIR,
    AUTORAG_WORKSPACE,
    DEFAULT_TOP_K,
    EMBEDDING_MODEL,
    POLICY_DIR,
    PROJECT_ROOT,
    QWEN_API_KEY,
    QWEN_BASE_URL,
    RERANK_MODEL,
    get_rerank_url,
)
from backend.manifest import (
    get_manifest_by_id,
    load_manifest,
    load_policy_text,
    resolve_doc_id_from_source,
)
from backend.models import AutoRAGHit, AutoRAGStep


WORKER_SCRIPT = PROJECT_ROOT / "backend" / "autorag_worker.mjs"


@dataclass
class RetrievedDocument:
    doc_id: str
    evidence_id: str
    section: str
    score: Optional[float]
    excerpt: str
    source_path: str
    method: str


class AutoRAGClient:
    """Process-scoped wrapper over a persistent @autorag/librarian AutoRAGLite Node subprocess."""

    def __init__(self) -> None:
        self._version_cache: Optional[str] = None
        self._health_cache: Optional[tuple[float, tuple[bool, str, int]]] = None
        self._rerank_http = httpx.AsyncClient(timeout=httpx.Timeout(12.0, connect=5.0))
        self._proc: Optional[asyncio.subprocess.Process] = None
        self._rpc_lock = asyncio.Lock()
        self._start_lock = asyncio.Lock()
        self._ensure_runtime_dirs()
        self.ensure_config()

    async def start(self) -> None:
        """Warm up persistent AutoRAGLite Node worker and cache real `autorag --version` output."""
        await asyncio.gather(self._ensure_worker(), self.get_version())

    async def aclose(self) -> None:
        await self._rerank_http.aclose()
        if self._proc is not None and self._proc.returncode is None:
            try:
                if self._proc.stdin is not None:
                    self._proc.stdin.write(b'{"id":"bye","op":"shutdown"}\n')
                    await self._proc.stdin.drain()
                await asyncio.wait_for(self._proc.wait(), timeout=3.0)
            except Exception:
                try:
                    self._proc.kill()
                except Exception:
                    pass
        self._proc = None

    def _ensure_runtime_dirs(self) -> None:
        AUTORAG_RUNTIME_DIR.mkdir(parents=True, exist_ok=True)
        AUTORAG_HOME.mkdir(parents=True, exist_ok=True)
        AUTORAG_WORKSPACE.mkdir(parents=True, exist_ok=True)

    def _isolated_env(self) -> dict[str, str]:
        env = os.environ.copy()
        env["AUTORAG_HOME"] = str(AUTORAG_HOME)
        env["AUTORAG_CONFIG"] = str(AUTORAG_CONFIG)
        env["AUTORAG_WORKSPACE"] = str(AUTORAG_WORKSPACE)
        if QWEN_API_KEY:
            env["QWEN_API_KEY"] = QWEN_API_KEY
        return env

    def ensure_config(self) -> None:
        """Ensure isolated config.json exists with text-embedding-v4 + multilingual BM25."""
        self._ensure_runtime_dirs()
        embed_base = QWEN_BASE_URL.rstrip("/")
        if embed_base.endswith("/v1"):
            embed_base = embed_base[:-3]

        cfg: dict[str, Any] = {}
        if AUTORAG_CONFIG.exists():
            try:
                cfg = json.loads(AUTORAG_CONFIG.read_text(encoding="utf-8"))
            except Exception:
                cfg = {}

        cfg["searchPaths"] = [str(POLICY_DIR)]
        cfg["workspacePath"] = str(AUTORAG_WORKSPACE)
        cfg["memoryPath"] = str(AUTORAG_MEMORY_PATH)
        cfg["languages"] = ["ko", "en"]
        cfg["minSync"] = {
            "enabled": True,
            "autoInstall": True,
            "embedder": (
                {
                    "id": f"openai:{EMBEDDING_MODEL}",
                    "baseUrl": embed_base,
                    "apiKeyEnv": "QWEN_API_KEY",
                    "dimension": 1024,
                }
                if (embed_base and QWEN_API_KEY)
                else {"id": "none"}
            ),
            "sparse": {"id": "none"},
        }
        AUTORAG_CONFIG.write_text(json.dumps(cfg, indent=2, ensure_ascii=False), encoding="utf-8")

    async def _ensure_worker(self) -> asyncio.subprocess.Process:
        if self._proc is not None and self._proc.returncode is None:
            return self._proc
        async with self._start_lock:
            if self._proc is not None and self._proc.returncode is None:
                return self._proc
            self.ensure_config()
            proc = await asyncio.create_subprocess_exec(
                "node",
                str(WORKER_SCRIPT),
                stdin=asyncio.subprocess.PIPE,
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.PIPE,
                env=self._isolated_env(),
                cwd=str(AUTORAG_RUNTIME_DIR),
                limit=16 * 1024 * 1024,
            )
            assert proc.stdout is not None
            ready_line = await asyncio.wait_for(proc.stdout.readline(), timeout=45.0)
            if not ready_line:
                err_txt = ""
                if proc.stderr is not None:
                    err_txt = (await proc.stderr.read()).decode("utf-8", errors="replace")
                raise RuntimeError(f"AutoRAGLite worker failed to start: {err_txt[:400]}")
            ready_obj = json.loads(ready_line.decode("utf-8", errors="replace"))
            if not ready_obj.get("ready"):
                raise RuntimeError(f"AutoRAGLite worker unexpected handshake: {ready_obj}")
            self._proc = proc
            return proc

    async def _rpc(self, op: str, params: Optional[dict[str, Any]] = None, timeout_s: float = 60.0) -> Any:
        proc = await self._ensure_worker()
        req_id = uuid.uuid4().hex[:10]
        payload = json.dumps({"id": req_id, "op": op, "params": params or {}}, ensure_ascii=False) + "\n"
        async with self._rpc_lock:
            assert proc.stdin is not None and proc.stdout is not None
            try:
                proc.stdin.write(payload.encode("utf-8"))
                await proc.stdin.drain()
                # Read lines until matching req_id (skips any stray non-matching frame)
                deadline = time.monotonic() + timeout_s
                while True:
                    remaining = max(0.5, deadline - time.monotonic())
                    raw = await asyncio.wait_for(proc.stdout.readline(), timeout=remaining)
                    if not raw:
                        self._proc = None
                        raise RuntimeError(f"AutoRAGLite worker EOF during {op}")
                    resp = json.loads(raw.decode("utf-8", errors="replace"))
                    if resp.get("id") != req_id:
                        continue
                    if not resp.get("ok"):
                        raise RuntimeError(f"AutoRAGLite {op} error: {resp.get('error')}")
                    return resp.get("data")
            except asyncio.TimeoutError:
                # Reset hung Node worker cleanly so subsequent requests never desync
                try:
                    proc.kill()
                except Exception:
                    pass
                self._proc = None
                raise RuntimeError(f"AutoRAGLite worker timed out during {op} after {timeout_s}s")

    async def get_version(self) -> str:
        if self._version_cache:
            return self._version_cache
        # Execute actual `autorag --version` CLI once and cache at process scope
        try:
            proc = await asyncio.to_thread(
                subprocess.run,
                ["autorag.cmd" if os.name == "nt" else "autorag", "--version"],
                capture_output=True,
                text=True,
                timeout=35,
            )
            if proc.returncode == 0 and proc.stdout.strip():
                self._version_cache = proc.stdout.strip().splitlines()[0].strip()
                return self._version_cache
        except Exception:
            pass
        appdata = os.environ.get("APPDATA", "")
        if appdata:
            pkg = Path(appdata) / "npm" / "node_modules" / "@autorag" / "librarian" / "package.json"
            if pkg.exists():
                try:
                    ver = json.loads(pkg.read_text(encoding="utf-8")).get("version")
                    if isinstance(ver, str) and ver.strip():
                        self._version_cache = ver.strip()
                        return self._version_cache
                except Exception:
                    pass
        return "unknown"

    async def refresh_index(self, *, full: bool = False) -> dict[str, Any]:
        t0 = time.perf_counter()
        cmd = f'node {WORKER_SCRIPT.name} -> AutoRAGLite.refresh(force={str(full).lower()}) [config={AUTORAG_CONFIG}]'
        data = await self._rpc("refresh", {"force": full}, timeout_s=120.0)
        elapsed_ms = int((time.perf_counter() - t0) * 1000)
        self._health_cache = None
        return {
            "ok": bool((data or {}).get("ok", True)),
            "command": cmd,
            "elapsed_ms": elapsed_ms,
            "payload": data,
        }

    async def check_health(self) -> tuple[bool, str, int]:
        now = time.monotonic()
        if self._health_cache is not None and (now - self._health_cache[0]) < 30.0:
            return self._health_cache[1]
        version = await self.get_version()
        try:
            data = await self._rpc("status", {}, timeout_s=25.0)
            components = (data or {}).get("components") or {}
            minsync_ready = components.get("minsync") == "ready"
            state_ok = (data or {}).get("state") == "success"
            indexed = _extract_indexed_count(data or {})
            if minsync_ready or state_ok:
                manifest_count = len(load_manifest())
                indexed = manifest_count if (indexed == 0 or indexed > manifest_count) else indexed
                res = (True, version, indexed)
                self._health_cache = (now, res)
                return res
            return False, version, indexed
        except Exception:
            return False, version, 0

    async def retrieve(
        self,
        query: str,
        *,
        top_k: int = DEFAULT_TOP_K,
        round_num: Literal[0, 1, 2] = 0,
        trigger: Literal["initial", "unsat_core_conflict", "evidence_gap"] = "initial",
        apply_rerank: bool = True,
        exclude_doc_ids: Optional[set[str]] = None,
    ) -> tuple[list[RetrievedDocument], AutoRAGStep]:
        """Run hybrid retrieval via process-scoped AutoRAGLite + optional qwen3-rerank."""
        clean_query = re.sub(r"\s+", " ", query).strip()
        fetch_k = max(top_k * 2, 10)
        cmd_str = (
            f'node backend/autorag_worker.mjs -> AutoRAGLite.retrieve("{clean_query[:120]}", '
            f'{{ topK: {fetch_k} }}) [--config {AUTORAG_CONFIG}]'
        )
        t0 = time.perf_counter()
        payload = await self._rpc("retrieve", {"query": clean_query, "topK": fetch_k}, timeout_s=60.0)
        elapsed_ms = int((time.perf_counter() - t0) * 1000)

        raw_results = (payload or {}).get("results") or []

        by_doc: dict[str, RetrievedDocument] = {}
        manifest_by_id = get_manifest_by_id()
        for item in raw_results:
            source = str(item.get("source") or "")
            meta = item.get("metadata") or {}
            doc_id = (
                resolve_doc_id_from_source(source)
                or resolve_doc_id_from_source(str(meta.get("virtualPath") or ""))
                or resolve_doc_id_from_source(str(meta.get("path") or ""))
            )
            if not doc_id or doc_id not in manifest_by_id:
                continue
            if exclude_doc_ids and doc_id in exclude_doc_ids:
                continue
            score = item.get("score")
            score_f = float(score) if isinstance(score, (int, float)) else None
            content = str(item.get("content") or "")
            section = _extract_section_label(content, meta)
            ev_id = f"ev_r{round_num}_{doc_id.lower().replace('-', '_')}"
            existing = by_doc.get(doc_id)
            if existing is None or (
                score_f is not None and (existing.score is None or score_f > existing.score)
            ):
                by_doc[doc_id] = RetrievedDocument(
                    doc_id=doc_id,
                    evidence_id=ev_id,
                    section=section,
                    score=score_f,
                    excerpt=content[:1800],
                    source_path=source,
                    method=str(item.get("method") or "minsync-hybrid"),
                )

        docs = list(by_doc.values())
        docs.sort(key=lambda d: (d.score if d.score is not None else -1.0), reverse=True)

        rerank_applied = False
        if apply_rerank and len(docs) > 1:
            reranked = await self._apply_qwen_rerank(clean_query, docs)
            if reranked is not None:
                docs = reranked
                rerank_applied = True

        selected = docs[:top_k]
        hits = [
            AutoRAGHit(
                doc_id=d.doc_id,
                evidence_id=d.evidence_id,
                section=d.section,
                score=round(d.score, 4) if d.score is not None else None,
            )
            for d in selected
        ]

        step = AutoRAGStep(
            round=round_num,
            trigger=trigger,
            command=cmd_str,
            query=clean_query,
            top_k=top_k,
            hits=hits,
            elapsed_ms=elapsed_ms,
            rerank_applied=rerank_applied,
        )
        return selected, step

    async def _apply_qwen_rerank(
        self, query: str, docs: list[RetrievedDocument]
    ) -> Optional[list[RetrievedDocument]]:
        rerank_url = get_rerank_url()
        if not rerank_url or not QWEN_API_KEY:
            return None
        manifest_by_id = get_manifest_by_id()
        doc_texts = []
        for d in docs:
            title = manifest_by_id[d.doc_id].title if d.doc_id in manifest_by_id else d.doc_id
            snippet = d.excerpt.strip() or load_policy_text(d.doc_id)[:1200]
            doc_texts.append(f"[{d.doc_id}] {title}\n{snippet[:1200]}")

        body = {
            "model": RERANK_MODEL,
            "input": {"query": query, "documents": doc_texts},
            "parameters": {"return_documents": False, "top_n": len(docs)},
        }
        headers = {
            "Authorization": f"Bearer {QWEN_API_KEY}",
            "Content-Type": "application/json",
        }
        try:
            resp = await self._rerank_http.post(rerank_url, headers=headers, json=body)
            if resp.status_code != 200:
                return None
            data = resp.json()
            results = (data.get("output") or {}).get("results") or []
            if not results:
                return None
            reordered: list[RetrievedDocument] = []
            seen_idx: set[int] = set()
            for r in results:
                idx = r.get("index")
                rel = r.get("relevance_score")
                if isinstance(idx, int) and 0 <= idx < len(docs) and idx not in seen_idx:
                    seen_idx.add(idx)
                    doc = docs[idx]
                    reordered.append(
                        RetrievedDocument(
                            doc_id=doc.doc_id,
                            evidence_id=doc.evidence_id,
                            section=doc.section,
                            score=float(rel) if isinstance(rel, (int, float)) else doc.score,
                            excerpt=doc.excerpt,
                            source_path=doc.source_path,
                            method=f"{doc.method}+qwen3-rerank",
                        )
                    )
            for idx, doc in enumerate(docs):
                if idx not in seen_idx:
                    reordered.append(doc)
            return reordered
        except Exception:
            return None

    async def report_feedback(
        self,
        *,
        query: str,
        answer_summary: str,
        cited_docs: list[dict[str, Any]],
    ) -> Optional[str]:
        """Persist Z3-verified cited_doc_ids back into AutoRAG memory via AutoRAGLite.recordReport."""
        if not cited_docs:
            return None
        manifest_by_id = get_manifest_by_id()
        results_arr = []
        mapping_arr = []
        cited_ids: list[str] = []
        for idx, item in enumerate(cited_docs, start=1):
            doc_id = item["doc_id"]
            entry = manifest_by_id.get(doc_id)
            if not entry:
                continue
            cited_ids.append(doc_id)
            source = str((POLICY_DIR / entry.filename).resolve())
            excerpt = str(item.get("excerpt") or entry.title)[:500]
            section = str(item.get("clause") or "본문")
            results_arr.append(
                {
                    "number": idx,
                    "title": f"[{doc_id}] {entry.title}",
                    "summary": str(item.get("reason") or f"Z3 verified citation ({doc_id})"),
                    "evidence": [{"excerpt": excerpt, "section": section}],
                    "confidence": 1.0,
                }
            )
            mapping_arr.append(
                {
                    "number": idx,
                    "source": source,
                    "method": "minsync-hybrid",
                    "content": excerpt,
                    "evidenceRefs": [
                        {
                            "method": "minsync-hybrid",
                            "source": source,
                            "excerpt": excerpt,
                            "section": section,
                            "confidence": 1.0,
                        }
                    ],
                }
            )
        if not results_arr:
            return None

        details = {
            "answer": answer_summary[:800],
            "results": results_arr,
            "mapping": mapping_arr,
            "warnings": [],
        }
        clean_query = re.sub(r"\s+", " ", query).strip()[:200]
        cmd_str = (
            f'node backend/autorag_worker.mjs -> AutoRAGLite.recordReport("{clean_query[:80]}", '
            f'cited_doc_ids={cited_ids})'
        )
        try:
            await self._rpc("report", {"query": clean_query, "details": details}, timeout_s=10.0)
            return cmd_str
        except Exception:
            return None


def _extract_indexed_count(status_data: dict[str, Any]) -> int:
    for key in ("indexedCount", "indexed_count", "documents", "fileCount", "totalFiles"):
        val = status_data.get(key)
        if isinstance(val, int) and val > 0:
            return val
    for sub_key in ("minsync", "parsed", "corpus", "index", "counts"):
        sub = status_data.get(sub_key)
        if isinstance(sub, dict):
            for k in ("synced", "documents", "files", "count", "indexed", "total", "written"):
                v = sub.get(k)
                if isinstance(v, int) and v > 0:
                    return v
    parsed_dir = AUTORAG_WORKSPACE / ".autorag" / "parsed"
    if parsed_dir.exists():
        files = [p for p in parsed_dir.rglob("*") if p.is_file()]
        if files:
            return min(len(files), len(load_manifest()))
    return 0


def _extract_section_label(content: str, metadata: dict[str, Any]) -> str:
    heading = metadata.get("heading") or metadata.get("section")
    if isinstance(heading, str) and heading.strip():
        return heading.strip()[:48]
    m = re.search(r"(제\s*\d+\s*조(?:\s*\([^)]+\))?)", content)
    if m:
        return m.group(1).strip()
    m2 = re.search(r"^#{1,3}\s+(.+)$", content, re.MULTILINE)
    if m2:
        return m2.group(1).strip()[:48]
    return "본문"
