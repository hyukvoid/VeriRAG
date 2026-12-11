"""Trusted policy manifest loader and quote verifier."""

from __future__ import annotations

import json
import re
from functools import lru_cache
from pathlib import Path
from typing import Optional

from backend.config import MANIFEST_PATH, POLICY_DIR
from backend.models import ManifestEntry, PolicyMeta


@lru_cache(maxsize=1)
def load_manifest() -> list[ManifestEntry]:
    """Load all policy entries from trusted manifest.json, sorted by filename."""
    raw = json.loads(MANIFEST_PATH.read_text(encoding="utf-8"))
    entries = [ManifestEntry.model_validate(item) for item in raw.get("policies", [])]
    entries.sort(key=lambda e: e.filename)
    return entries


def get_policy_meta_list() -> list[PolicyMeta]:
    """Return PolicyMeta list for GET /api/policies."""
    return [
        PolicyMeta(
            id=e.id,
            filename=e.filename,
            title=e.title,
            category=e.category,
            authority_tier=e.authority_tier,
            is_noise_candidate=e.is_noise_candidate,
        )
        for e in load_manifest()
    ]


def get_manifest_by_id() -> dict[str, ManifestEntry]:
    return {e.id: e for e in load_manifest()}


def get_manifest_by_filename() -> dict[str, ManifestEntry]:
    return {e.filename: e for e in load_manifest()}


def resolve_doc_id_from_source(source_path: str) -> Optional[str]:
    """Map an AutoRAG source path or filename safely to a trusted manifest doc_id."""
    if not source_path:
        return None
    name = Path(source_path.replace("\\", "/")).name
    by_file = get_manifest_by_filename()
    if name in by_file:
        return by_file[name].id
    # Fallback: check if any manifest filename appears as suffix
    lower = source_path.replace("\\", "/").lower()
    for fname, entry in by_file.items():
        if lower.endswith("/" + fname.lower()) or lower == fname.lower():
            return entry.id
    return None


@lru_cache(maxsize=32)
def load_policy_text(doc_id: str) -> str:
    """Read policy markdown content strictly via trusted manifest entry."""
    by_id = get_manifest_by_id()
    entry = by_id.get(doc_id)
    if entry is None:
        raise KeyError(f"Unknown doc_id: {doc_id}")
    path = (POLICY_DIR / entry.filename).resolve()
    # Guard against path traversal outside POLICY_DIR
    if POLICY_DIR not in path.parents:
        raise ValueError(f"Invalid policy path for {doc_id}")
    return path.read_text(encoding="utf-8")


def clear_manifest_caches() -> None:
    """Invalidate cached manifest and policy text after dynamic uploads."""
    load_manifest.cache_clear()
    load_policy_text.cache_clear()


def _next_policy_seq(existing_filenames: list[str]) -> int:
    max_seq = 0
    for name in existing_filenames:
        m = re.match(r"^(\d+)[_-]", name)
        if m:
            max_seq = max(max_seq, int(m.group(1)))
    for p in POLICY_DIR.iterdir():
        if p.is_file():
            m = re.match(r"^(\d+)[_-]", p.name)
            if m:
                max_seq = max(max_seq, int(m.group(1)))
    return max_seq + 1


def _sanitize_slug(stem: str) -> str:
    # Remove any leading numeric prefix or unsafe chars
    cleaned = re.sub(r"^\d+[_-]+", "", stem.strip())
    cleaned = re.sub(r"[^0-9A-Za-z가-힣_-]+", "_", cleaned).strip("_-")
    return cleaned[:48] or "uploaded_policy"


def _infer_title(text: str, fallback_stem: str) -> str:
    for line in text.splitlines():
        s = line.strip()
        if s.startswith("# "):
            heading = s[2:].strip()
            if heading:
                return heading[:120]
    return fallback_stem.replace("_", " ").replace("-", " ").strip()[:120] or "업로드 사내 규정"


def register_uploaded_policy(
    *,
    original_filename: str,
    target_ext: str,
    text_content: str,
    authority_tier: str,
) -> ManifestEntry:
    """Persist uploaded policy file under data/policies/ and register in manifest.json."""
    from datetime import date

    raw = json.loads(MANIFEST_PATH.read_text(encoding="utf-8"))
    policies: list[dict] = list(raw.get("policies", []))
    existing_ids = {p.get("id") for p in policies}
    existing_filenames = [str(p.get("filename", "")) for p in policies]

    seq = _next_policy_seq(existing_filenames)
    stem = Path(original_filename).stem
    slug = _sanitize_slug(stem)
    ext = target_ext if target_ext.startswith(".") else f".{target_ext}"
    filename = f"{seq:02d}_{slug}{ext}"
    dest = (POLICY_DIR / filename).resolve()
    if POLICY_DIR not in dest.parents:
        raise ValueError("Invalid destination path outside POLICY_DIR")

    prefix = (
        "APR-UPL"
        if authority_tier == "FORMAL_WAIVER"
        else ("MSG-UPL" if authority_tier == "INFORMAL_EMAIL_CHAT" else "POL-UPL")
    )
    doc_id = f"{prefix}-{seq:03d}"
    suffix = 2
    while doc_id in existing_ids:
        doc_id = f"{prefix}-{seq:03d}-{suffix}"
        suffix += 1

    category = (
        "approval"
        if authority_tier == "FORMAL_WAIVER"
        else ("informal_chat" if authority_tier == "INFORMAL_EMAIL_CHAT" else "admin")
    )
    title = _infer_title(text_content, stem)

    dest.write_text(text_content, encoding="utf-8")

    new_record = {
        "id": doc_id,
        "filename": filename,
        "title": title,
        "category": category,
        "authority_tier": authority_tier,
        "effective_from": date.today().isoformat(),
        "effective_to": None,
        "approves_exceptions": authority_tier == "FORMAL_WAIVER",
        "is_noise_candidate": False,
        "synthetic": True,
    }
    policies.append(new_record)
    raw["policies"] = policies
    MANIFEST_PATH.write_text(
        json.dumps(raw, indent=2, ensure_ascii=False) + "\n",
        encoding="utf-8",
    )
    clear_manifest_caches()
    return ManifestEntry.model_validate(new_record)


def delete_policy_by_id(doc_id: str, *, allow_base_delete: bool = False) -> bool:
    """Remove a policy from manifest.json and delete its file from POLICY_DIR.

    When allow_base_delete=False, only dynamically uploaded policies (*-UPL-*) can be deleted.
    """
    if not allow_base_delete and "-UPL-" not in doc_id:
        raise PermissionError(f"Base corpus document '{doc_id}' cannot be deleted via UI")

    raw = json.loads(MANIFEST_PATH.read_text(encoding="utf-8"))
    policies: list[dict] = list(raw.get("policies", []))
    target = next((p for p in policies if p.get("id") == doc_id), None)
    if target is None:
        return False

    fname = str(target.get("filename") or "")
    if fname:
        fpath = (POLICY_DIR / fname).resolve()
        if POLICY_DIR in fpath.parents and fpath.exists():
            fpath.unlink()

    raw["policies"] = [p for p in policies if p.get("id") != doc_id]
    MANIFEST_PATH.write_text(
        json.dumps(raw, indent=2, ensure_ascii=False) + "\n",
        encoding="utf-8",
    )
    clear_manifest_caches()
    return True


def ingest_local_file(
    file_path: str | Path,
    *,
    authority_tier: str = "OFFICIAL_POLICY",
) -> ManifestEntry:
    """Read a local .pdf, .md, or .txt file and register it into the policy store."""
    p = Path(file_path).expanduser().resolve()
    if not p.exists() or not p.is_file():
        raise FileNotFoundError(f"File not found: {p}")

    ext = p.suffix.lower()
    if ext not in {".pdf", ".md", ".txt"}:
        raise ValueError(f"Unsupported extension '{ext}'. Allowed: .pdf, .md, .txt")

    tier = authority_tier.strip().upper()
    if tier not in {"OFFICIAL_POLICY", "FORMAL_WAIVER", "INFORMAL_EMAIL_CHAT"}:
        raise ValueError(f"Invalid authority_tier: {tier}")

    if ext == ".pdf":
        from pypdf import PdfReader

        reader = PdfReader(str(p))
        blocks: list[str] = []
        for idx, page in enumerate(reader.pages, start=1):
            t = (page.extract_text() or "").strip()
            if t:
                blocks.append(f"## Page {idx}\n\n{t}" if len(reader.pages) > 1 else t)
        if not blocks:
            raise ValueError("PDF contains no extractable text")
        stem_title = p.stem.replace("_", " ").replace("-", " ").strip() or "Uploaded PDF Rule"
        text_content = f"# {stem_title}\n\n" + "\n\n".join(blocks) + "\n"
        target_ext = ".md"
    else:
        text_content = p.read_text(encoding="utf-8-sig")
        if not text_content.strip():
            raise ValueError("File is empty")
        target_ext = ext

    return register_uploaded_policy(
        original_filename=p.name,
        target_ext=target_ext,
        text_content=text_content,
        authority_tier=tier,
    )


UPLOADED_ID_RE = re.compile(r"^(POL|APR|MSG)-UPL-\d{3}(-\d+)?$")


def is_uploaded_doc_id(doc_id: str) -> bool:
    """Only documents created via POST /api/policies/upload are deletable; the base corpus is protected."""
    return bool(UPLOADED_ID_RE.match(doc_id))


def remove_uploaded_policy(doc_id: str) -> dict:
    """Delete an uploaded policy: its file under POLICY_DIR and its manifest.json record.

    Raises KeyError if the id is unknown, PermissionError if it is not an uploaded document.
    """
    raw = json.loads(MANIFEST_PATH.read_text(encoding="utf-8"))
    policies: list[dict] = list(raw.get("policies", []))
    record = next((p for p in policies if p.get("id") == doc_id), None)
    if record is None:
        raise KeyError(doc_id)
    if not is_uploaded_doc_id(doc_id):
        raise PermissionError(doc_id)

    target = (POLICY_DIR / str(record.get("filename", ""))).resolve()
    if POLICY_DIR.resolve() not in target.parents:
        raise ValueError("Invalid policy path outside POLICY_DIR")

    raw["policies"] = [p for p in policies if p.get("id") != doc_id]
    MANIFEST_PATH.write_text(
        json.dumps(raw, indent=2, ensure_ascii=False) + "\n",
        encoding="utf-8",
    )
    file_removed = False
    if target.is_file():
        target.unlink()
        file_removed = True
    clear_manifest_caches()
    return {"record": record, "file_removed": file_removed}


def normalize_quote_preserving_tokens(text: str) -> str:
    """Normalize markdown emphasis and whitespace while preserving digits, operators, units, and negations."""
    s = text.replace("\r\n", "\n")
    # Strip markdown bold/backtick wrappers without altering numbers/operators/words
    s = s.replace("**", "").replace("__", "").replace("`", "")
    # Strip leading markdown list markers on lines
    s = re.sub(r"(?m)^\s*[-*]\s+", "", s)
    s = re.sub(r"\s+", " ", s).strip()
    return s


def _extract_numeric_and_negation_tokens(text: str) -> list[str]:
    """Extract numbers, comparisons, and Korean/English negation tokens for fidelity checks."""
    return re.findall(
        r"\d+(?:,\d+)*(?:\.\d+)?|>=|<=|≥|≤|>|<|!=|==|금지|불가|미만|이하|이상|초과|제외|없|아니|미발급|만료|미구축",
        text,
    )


def verify_quote(raw_quote: str, doc_text: str) -> tuple[bool, str]:
    """Verify that raw_quote matches doc_text verbatim or via token-preserving normalization.

    Returns (verified, exact_excerpt_from_doc).
    """
    quote = (raw_quote or "").strip()
    if len(quote) < 6:
        return False, quote

    # 1. Exact verbatim match
    if quote in doc_text:
        return True, quote

    # 2. Token-preserving normalized match (handles **bold** / line breaks / markdown list markers)
    norm_quote = normalize_quote_preserving_tokens(quote)
    norm_doc = normalize_quote_preserving_tokens(doc_text)
    if norm_quote and norm_quote in norm_doc:
        # Attempt to recover verbatim line/sentence from doc_text containing key tokens
        recovered = _recover_verbatim_span(norm_quote, doc_text)
        return True, recovered or quote

    # 3. Line-level overlap fallback ONLY if all numeric & negation tokens in quote match a verbatim line
    q_tokens = _extract_numeric_and_negation_tokens(norm_quote)
    best_line = ""
    best_score = 0.0
    q_words = [w for w in re.split(r"\s+", norm_quote) if len(w) >= 2]
    if not q_words:
        return False, quote

    for line in doc_text.splitlines():
        clean_line = line.strip()
        if len(clean_line) < 10:
            continue
        norm_line = normalize_quote_preserving_tokens(clean_line)
        if q_tokens:
            l_tokens = _extract_numeric_and_negation_tokens(norm_line)
            if not all(t in l_tokens for t in q_tokens):
                continue
        hits = sum(1 for w in q_words if w in norm_line)
        ratio = hits / len(q_words)
        if ratio > best_score:
            best_score = ratio
            best_line = clean_line

    if best_score >= 0.72 and best_line:
        return True, best_line

    return False, quote


def _recover_verbatim_span(norm_quote: str, doc_text: str) -> Optional[str]:
    """Locate the original verbatim line in doc_text corresponding to norm_quote."""
    for line in doc_text.splitlines():
        stripped = line.strip()
        if not stripped:
            continue
        norm_line = normalize_quote_preserving_tokens(stripped)
        if norm_quote in norm_line:
            # Strip leading numbered/bullet prefix only if it was not part of the quote
            return stripped.lstrip("-* ").strip()
    return None
