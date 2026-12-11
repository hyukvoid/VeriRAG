"""Pure-Python Zero-Dependency Hybrid/BM25 Retriever for VeriRAG.

Provides an instant (<5ms), offline-capable Okapi BM25 retriever using
word + character n-gram tokenization for robust Korean & English clause
retrieval without external Node binaries or API keys.
"""

from __future__ import annotations

import math
import re
import time
from collections import Counter
from dataclasses import dataclass
from typing import Any, Literal, Optional

from backend.config import DEFAULT_TOP_K, POLICY_DIR
from backend.manifest import load_manifest, load_policy_text
from backend.models import AutoRAGHit, AutoRAGStep


RETRIEVER_VERSION = "verirag-bm25-2.0.0"


@dataclass
class RetrievedDocument:
    doc_id: str
    evidence_id: str
    section: str
    score: Optional[float]
    excerpt: str
    source_path: str
    method: str = "bm25-ngram"


@dataclass
class _IndexedChunk:
    doc_id: str
    title: str
    section: str
    content: str
    source_path: str
    tf: Counter[str]
    length: int


def tokenize_multilingual(text: str) -> list[str]:
    """Tokenize Korean/English/numeric text into word stems + character 2/3-grams.

    Handles Korean postpositions/particles naturally without external C/Java morphological analyzers.
    """
    if not text:
        return []
    lowered = text.lower()
    words = re.findall(r"[0-9a-z가-힣]+", lowered)
    tokens: list[str] = []
    for w in words:
        tokens.append(w)
        # Add character 2-grams and 3-grams for Korean/compound words to survive particles (은/는/이/가/을/를/에서)
        if len(w) >= 2 and re.search(r"[가-힣]", w):
            for i in range(len(w) - 1):
                tokens.append(w[i : i + 2])
            if len(w) >= 3:
                for i in range(len(w) - 2):
                    tokens.append(w[i : i + 3])
    return tokens


def _split_into_sections(doc_text: str, title: str) -> list[tuple[str, str]]:
    """Split a markdown/text rule document into logical sections/articles for pinpoint retrieval."""
    lines = doc_text.splitlines()
    chunks: list[tuple[str, list[str]]] = []
    current_sec = "본문"
    current_lines: list[str] = []

    header_re = re.compile(r"^(?:#{2,4}\s+(.+)|(제\s*\d+\s*조(?:\s*\([^)]+\))?.*))$")

    for line in lines:
        stripped = line.strip()
        m = header_re.match(stripped)
        if m:
            if current_lines and sum(len(x) for x in current_lines) > 20:
                chunks.append((current_sec, current_lines))
            sec_label = (m.group(1) or m.group(2) or "본문").strip()
            current_sec = sec_label[:60]
            current_lines = [line]
        else:
            current_lines.append(line)

    if current_lines:
        chunks.append((current_sec, current_lines))

    results: list[tuple[str, str]] = []
    for sec, sec_lines in chunks:
        body = "\n".join(sec_lines).strip()
        if not body:
            continue
        # Prepend title + section label to enrich lexical context
        enriched = f"{title} > {sec}\n{body}"
        results.append((sec, enriched))

    if not results and doc_text.strip():
        results.append(("본문", f"{title}\n{doc_text.strip()}"))
    return results


class LocalBM25Retriever:
    """Fast, pure-Python process-scoped Okapi BM25 retriever over manifest documents."""

    def __init__(self, k1: float = 1.5, b: float = 0.75) -> None:
        self.k1 = k1
        self.b = b
        self._chunks: list[_IndexedChunk] = []
        self._df: Counter[str] = Counter()
        self._avgdl: float = 1.0
        self._indexed_doc_count: int = 0
        self._ready: bool = False

    async def start(self) -> None:
        self.build_index()

    async def aclose(self) -> None:
        pass

    def build_index(self) -> dict[str, Any]:
        """Build in-memory BM25 index across all manifest documents (<10ms)."""
        t0 = time.perf_counter()
        entries = load_manifest()
        chunks: list[_IndexedChunk] = []
        df: Counter[str] = Counter()

        for entry in entries:
            try:
                text = load_policy_text(entry.id)
            except Exception:
                continue
            src_path = str((POLICY_DIR / entry.filename).resolve())
            sections = _split_into_sections(text, entry.title)
            for sec_label, sec_text in sections:
                toks = tokenize_multilingual(sec_text)
                if not toks:
                    continue
                tf = Counter(toks)
                for term in tf.keys():
                    df[term] += 1
                chunks.append(
                    _IndexedChunk(
                        doc_id=entry.id,
                        title=entry.title,
                        section=sec_label,
                        content=sec_text,
                        source_path=src_path,
                        tf=tf,
                        length=len(toks),
                    )
                )

        self._chunks = chunks
        self._df = df
        self._avgdl = (sum(c.length for c in chunks) / len(chunks)) if chunks else 1.0
        self._indexed_doc_count = len(entries)
        self._ready = True
        elapsed_ms = int((time.perf_counter() - t0) * 1000)
        return {
            "ok": True,
            "engine": RETRIEVER_VERSION,
            "indexed_documents": self._indexed_doc_count,
            "indexed_chunks": len(chunks),
            "elapsed_ms": elapsed_ms,
        }

    async def refresh_index(self, *, full: bool = False) -> dict[str, Any]:
        diag = self.build_index()
        return {
            "ok": True,
            "command": f"LocalBM25Retriever.build_index(full={str(full).lower()})",
            "elapsed_ms": diag["elapsed_ms"],
            "payload": diag,
        }

    async def check_health(self) -> tuple[bool, str, int]:
        if not self._ready or self._indexed_doc_count != len(load_manifest()):
            self.build_index()
        return True, RETRIEVER_VERSION, self._indexed_doc_count

    def search_sync(
        self,
        query: str,
        *,
        top_k: int = DEFAULT_TOP_K,
        round_num: int = 0,
        exclude_doc_ids: Optional[set[str]] = None,
    ) -> list[RetrievedDocument]:
        """Synchronous Okapi BM25 search returning deduplicated document hits."""
        if not self._ready or self._indexed_doc_count != len(load_manifest()):
            self.build_index()

        q_tokens = tokenize_multilingual(query)
        n_chunks = len(self._chunks)
        if not q_tokens or n_chunks == 0:
            return []

        q_counts = Counter(q_tokens)
        best_by_doc: dict[str, RetrievedDocument] = {}

        for ch in self._chunks:
            if exclude_doc_ids and ch.doc_id in exclude_doc_ids:
                continue
            score = 0.0
            norm_denom = self.k1 * (1.0 - self.b + self.b * (ch.length / self._avgdl))
            for term, q_freq in q_counts.items():
                f = ch.tf.get(term, 0)
                if f == 0:
                    continue
                df_t = self._df.get(term, 0)
                idf = math.log(1.0 + (n_chunks - df_t + 0.5) / (df_t + 0.5))
                tf_norm = (f * (self.k1 + 1.0)) / (f + norm_denom)
                score += idf * tf_norm * (1.0 + 0.1 * min(q_freq - 1, 3))

            if score <= 0.0:
                continue

            ev_id = f"ev_r{round_num}_{ch.doc_id.lower().replace('-', '_')}"
            prev = best_by_doc.get(ch.doc_id)
            if prev is None or (prev.score is None or score > prev.score):
                best_by_doc[ch.doc_id] = RetrievedDocument(
                    doc_id=ch.doc_id,
                    evidence_id=ev_id,
                    section=ch.section,
                    score=score,
                    excerpt=ch.content[:1800],
                    source_path=ch.source_path,
                )

        ranked = sorted(
            best_by_doc.values(),
            key=lambda d: d.score if d.score is not None else 0.0,
            reverse=True,
        )
        # Normalize top score to [0, 1] range for clean display while keeping relative ordering
        if ranked and ranked[0].score and ranked[0].score > 0:
            top_s = ranked[0].score
            for item in ranked:
                if item.score is not None:
                    item.score = round(item.score / top_s, 4)

        return ranked[:top_k]

    async def retrieve(
        self,
        query: str,
        *,
        top_k: int = DEFAULT_TOP_K,
        round_num: Literal[0, 1, 2] = 0,
        trigger: Literal["initial", "unsat_core_conflict", "evidence_gap"] = "initial",
        apply_rerank: bool = False,
        exclude_doc_ids: Optional[set[str]] = None,
    ) -> tuple[list[RetrievedDocument], AutoRAGStep]:
        clean_q = re.sub(r"\s+", " ", query).strip()
        t0 = time.perf_counter()
        selected = self.search_sync(
            clean_q,
            top_k=top_k,
            round_num=round_num,
            exclude_doc_ids=exclude_doc_ids,
        )
        elapsed_ms = max(1, int((time.perf_counter() - t0) * 1000))
        hits = [
            AutoRAGHit(
                doc_id=d.doc_id,
                evidence_id=d.evidence_id,
                section=d.section,
                score=d.score,
            )
            for d in selected
        ]
        step = AutoRAGStep(
            round=round_num,
            trigger=trigger,
            command=f'LocalBM25Retriever.search("{clean_q[:100]}", top_k={top_k})',
            query=clean_q,
            top_k=top_k,
            hits=hits,
            elapsed_ms=elapsed_ms,
            rerank_applied=False,
        )
        return selected, step

    async def report_feedback(
        self,
        *,
        query: str,
        answer_summary: str,
        cited_docs: list[dict[str, Any]],
    ) -> Optional[str]:
        return None
