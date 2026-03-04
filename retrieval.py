from __future__ import annotations

import hashlib
import json
import logging
import math
import re
import sqlite3
from pathlib import Path

from .models import KnowledgeSource
from .providers.embeddings import EmbeddingProvider

TOKEN_RE = re.compile(r"[a-zA-Z0-9_]{2,}")
PDF_LOGGER_NAME = "pypdf"


class _MemoryWarningHandler(logging.Handler):
    def __init__(self) -> None:
        super().__init__(level=logging.WARNING)
        self.messages: list[str] = []

    def emit(self, record: logging.LogRecord) -> None:
        self.messages.append(record.getMessage())


def tokenize(text: str) -> list[str]:
    return [t.lower() for t in TOKEN_RE.findall(text)]


def _to_unit_interval(value: float) -> float:
    # Convert cosine [-1, 1] to [0, 1] for weighted fusion with lexical score.
    return max(0.0, min(1.0, (value + 1.0) / 2.0))


def _cosine_similarity(a: list[float], b: list[float]) -> float:
    if not a or not b or len(a) != len(b):
        return 0.0
    dot = 0.0
    na = 0.0
    nb = 0.0
    for x, y in zip(a, b):
        dot += x * y
        na += x * x
        nb += y * y
    if na <= 0.0 or nb <= 0.0:
        return 0.0
    return dot / (math.sqrt(na) * math.sqrt(nb))


class KnowledgeBase:
    def __init__(
        self,
        docs_root: Path,
        url_catalog_path: Path,
        sqlite_path: Path,
        embedding_provider: EmbeddingProvider | None = None,
        lexical_weight: float = 0.55,
        embedding_weight: float = 0.45,
    ):
        self.docs_root = docs_root
        self.url_catalog_path = url_catalog_path
        self.sqlite_path = sqlite_path
        self.embedding_provider = embedding_provider
        self.lexical_weight = max(0.0, lexical_weight)
        self.embedding_weight = max(0.0, embedding_weight)
        self.sources: list[KnowledgeSource] = []
        self._fts_enabled = True
        self._vector_cache: dict[str, list[float]] = {}
        self._init_db()

    def _connect(self) -> sqlite3.Connection:
        return sqlite3.connect(self.sqlite_path)

    def _init_db(self) -> None:
        self.sqlite_path.parent.mkdir(parents=True, exist_ok=True)
        with self._connect() as conn:
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS kb_meta (
                  reference TEXT PRIMARY KEY,
                  reference_type TEXT NOT NULL,
                  title TEXT,
                  content TEXT NOT NULL,
                  content_hash TEXT NOT NULL,
                  updated_at TEXT DEFAULT CURRENT_TIMESTAMP
                )
                """
            )
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS kb_vec (
                  reference TEXT PRIMARY KEY,
                  content_hash TEXT NOT NULL,
                  vector_json TEXT NOT NULL,
                  updated_at TEXT DEFAULT CURRENT_TIMESTAMP
                )
                """
            )
            try:
                conn.execute(
                    """
                    CREATE VIRTUAL TABLE IF NOT EXISTS kb_fts
                    USING fts5(reference UNINDEXED, title, content)
                    """
                )
                self._fts_enabled = True
            except sqlite3.OperationalError:
                # FTS5 may be unavailable on constrained builds. Keep fallback path.
                self._fts_enabled = False
            conn.commit()

    def refresh(self) -> None:
        loaded = []
        loaded.extend(self._load_docs())
        loaded.extend(self._load_urls())
        self.sources = loaded
        self._sync_index(loaded)
        self._reload_vector_cache()

    def _load_docs(self) -> list[KnowledgeSource]:
        supported_suffixes = {".txt", ".md", ".rst", ".docx", ".pptx", ".pdf"}
        out: list[KnowledgeSource] = []
        if not self.docs_root.exists():
            return out

        for path in sorted(self.docs_root.rglob("*")):
            if not path.is_file():
                continue
            suffix = path.suffix.lower()
            if suffix not in supported_suffixes:
                continue

            try:
                if suffix in {".txt", ".md", ".rst"}:
                    content = path.read_text(encoding="utf-8", errors="ignore")
                elif suffix == ".docx":
                    content = self._extract_docx_text(path)
                elif suffix == ".pptx":
                    content = self._extract_pptx_text(path)
                else:
                    content = self._extract_pdf_text(path)
            except OSError:
                continue

            out.append(
                KnowledgeSource(
                    reference=str(path),
                    reference_type="document",
                    content=content,
                    title=path.name,
                )
            )
        return out

    def _extract_docx_text(self, path: Path) -> str:
        try:
            from docx import Document
        except Exception:
            return ""

        try:
            doc = Document(path)
        except Exception:
            return ""

        chunks: list[str] = []
        for para in doc.paragraphs:
            text = para.text.strip()
            if text:
                chunks.append(text)
        return "\n".join(chunks)

    def _extract_pptx_text(self, path: Path) -> str:
        try:
            from pptx import Presentation
        except Exception:
            return ""

        try:
            presentation = Presentation(path)
        except Exception:
            return ""

        chunks: list[str] = []
        for slide in presentation.slides:
            for shape in slide.shapes:
                text = getattr(shape, "text", None)
                if not text:
                    continue
                text = str(text).strip()
                if text:
                    chunks.append(text)
        return "\n".join(chunks)

    def _extract_pdf_text(self, path: Path) -> str:
        try:
            from pypdf import PdfReader
        except Exception:
            return ""

        logger = logging.getLogger(PDF_LOGGER_NAME)
        capture_handler = _MemoryWarningHandler()
        old_handlers = list(logger.handlers)
        old_level = logger.level
        old_propagate = logger.propagate
        logger.handlers = [capture_handler]
        logger.setLevel(logging.WARNING)
        logger.propagate = False

        try:
            try:
                reader = PdfReader(str(path))
            except Exception as exc:
                self._warn_pdf_issue(path, f"unreadable ({exc})")
                return ""

            chunks: list[str] = []
            page_extract_errors = 0
            for page in reader.pages:
                try:
                    text = (page.extract_text() or "").strip()
                except Exception:
                    page_extract_errors += 1
                    text = ""
                if text:
                    chunks.append(text)

            if capture_handler.messages or page_extract_errors > 0:
                details = []
                if capture_handler.messages:
                    details.append("parser warnings")
                if page_extract_errors > 0:
                    details.append(f"{page_extract_errors} page extraction errors")
                self._warn_pdf_issue(path, ", ".join(details))
            elif not chunks:
                self._warn_pdf_issue(path, "no extractable text")

            return "\n".join(chunks)
        finally:
            logger.handlers = old_handlers
            logger.setLevel(old_level)
            logger.propagate = old_propagate

    def _warn_pdf_issue(self, path: Path, details: str) -> None:
        print(f"[index] pdf degraded/unreadable: {path} ({details})", flush=True)

    def _load_urls(self) -> list[KnowledgeSource]:
        out: list[KnowledgeSource] = []
        if not self.url_catalog_path.exists():
            return out

        try:
            raw = json.loads(self.url_catalog_path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            return out

        for item in raw:
            url = item.get("url")
            if not url:
                continue
            out.append(
                KnowledgeSource(
                    reference=url,
                    reference_type="url",
                    content=item.get("content", ""),
                    title=item.get("title"),
                )
            )
        return out

    @staticmethod
    def _hash_content(src: KnowledgeSource) -> str:
        material = "\n".join([src.reference, src.reference_type, src.title or "", src.content])
        return hashlib.sha256(material.encode("utf-8")).hexdigest()

    @staticmethod
    def _embedding_text(src: KnowledgeSource) -> str:
        return "\n".join([src.title or "", src.content, src.reference])[:12000]

    def _sync_index(self, sources: list[KnowledgeSource]) -> None:
        current_refs = {s.reference for s in sources}

        with self._connect() as conn:
            existing = {
                ref: content_hash
                for ref, content_hash in conn.execute(
                    "SELECT reference, content_hash FROM kb_meta"
                ).fetchall()
            }

            stale_refs = set(existing.keys()) - current_refs
            if stale_refs:
                conn.executemany(
                    "DELETE FROM kb_meta WHERE reference = ?",
                    [(r,) for r in stale_refs],
                )
                conn.executemany(
                    "DELETE FROM kb_vec WHERE reference = ?",
                    [(r,) for r in stale_refs],
                )
                if self._fts_enabled:
                    conn.executemany(
                        "DELETE FROM kb_fts WHERE reference = ?",
                        [(r,) for r in stale_refs],
                    )

            changed_sources: list[KnowledgeSource] = []
            changed_hash_by_ref: dict[str, str] = {}

            for src in sources:
                new_hash = self._hash_content(src)
                if existing.get(src.reference) == new_hash:
                    continue

                changed_sources.append(src)
                changed_hash_by_ref[src.reference] = new_hash

                conn.execute(
                    """
                    INSERT INTO kb_meta (reference, reference_type, title, content, content_hash, updated_at)
                    VALUES (?, ?, ?, ?, ?, CURRENT_TIMESTAMP)
                    ON CONFLICT(reference) DO UPDATE SET
                      reference_type = excluded.reference_type,
                      title = excluded.title,
                      content = excluded.content,
                      content_hash = excluded.content_hash,
                      updated_at = CURRENT_TIMESTAMP
                    """,
                    (
                        src.reference,
                        src.reference_type,
                        src.title,
                        src.content,
                        new_hash,
                    ),
                )

                if self._fts_enabled:
                    conn.execute("DELETE FROM kb_fts WHERE reference = ?", (src.reference,))
                    conn.execute(
                        "INSERT INTO kb_fts(reference, title, content) VALUES(?, ?, ?)",
                        (src.reference, src.title or "", src.content),
                    )

            if self.embedding_provider and changed_sources:
                texts = [self._embedding_text(src) for src in changed_sources]
                try:
                    vectors = self.embedding_provider.embed_texts(texts)
                    for src, vector in zip(changed_sources, vectors):
                        vector_json = json.dumps(vector, separators=(",", ":"), ensure_ascii=True)
                        conn.execute(
                            """
                            INSERT INTO kb_vec(reference, content_hash, vector_json, updated_at)
                            VALUES (?, ?, ?, CURRENT_TIMESTAMP)
                            ON CONFLICT(reference) DO UPDATE SET
                              content_hash = excluded.content_hash,
                              vector_json = excluded.vector_json,
                              updated_at = CURRENT_TIMESTAMP
                            """,
                            (src.reference, changed_hash_by_ref[src.reference], vector_json),
                        )
                except Exception:
                    # Keep lexical retrieval healthy even if embedding calls fail.
                    pass

            conn.commit()

    def _reload_vector_cache(self) -> None:
        if not self.embedding_provider:
            self._vector_cache = {}
            return

        out: dict[str, list[float]] = {}
        with self._connect() as conn:
            rows = conn.execute("SELECT reference, vector_json FROM kb_vec").fetchall()

        for reference, vector_json in rows:
            try:
                raw_vec = json.loads(vector_json)
                vec = [float(x) for x in raw_vec]
                if vec:
                    out[reference] = vec
            except Exception:
                continue

        self._vector_cache = out

    def _fts_query(self, query: str) -> str:
        tokens = sorted(set(tokenize(query)))
        return " OR ".join(tokens)

    def _search_fallback(self, query: str, top_k: int) -> list[KnowledgeSource]:
        q_tokens = set(tokenize(query))
        if not q_tokens:
            return []

        scored: list[KnowledgeSource] = []
        for src in self.sources:
            corpus = " ".join([src.title or "", src.content, src.reference])
            overlap = q_tokens.intersection(set(tokenize(corpus)))
            if not overlap:
                continue
            score = len(overlap) / max(len(q_tokens), 1)
            scored.append(src.model_copy(update={"score": float(score)}))

        scored.sort(key=lambda s: s.score, reverse=True)
        return scored[:top_k]

    def _search_lexical_scores(self, query: str, top_k: int) -> dict[str, float]:
        if not self._fts_enabled:
            out: dict[str, float] = {}
            for src in self._search_fallback(query, top_k):
                out[src.reference] = float(src.score)
            return out

        fts_query = self._fts_query(query)
        if not fts_query:
            return {}

        with self._connect() as conn:
            try:
                rows = conn.execute(
                    """
                    SELECT m.reference, bm25(kb_fts) AS rank
                    FROM kb_fts
                    JOIN kb_meta m ON m.reference = kb_fts.reference
                    WHERE kb_fts MATCH ?
                    ORDER BY rank ASC
                    LIMIT ?
                    """,
                    (fts_query, top_k),
                ).fetchall()
            except sqlite3.OperationalError:
                out: dict[str, float] = {}
                for src in self._search_fallback(query, top_k):
                    out[src.reference] = float(src.score)
                return out

        out: dict[str, float] = {}
        for reference, rank in rows:
            rank_value = float(rank) if rank is not None else 10.0
            out[reference] = 1.0 / (1.0 + max(rank_value, 0.0))
        return out

    def _search_embedding_scores(self, query: str, top_k: int) -> dict[str, float]:
        if not self.embedding_provider or not self._vector_cache:
            return {}

        try:
            embedded = self.embedding_provider.embed_texts([query])
            if not embedded:
                return {}
            query_vec = embedded[0]
        except Exception:
            return {}

        scored: list[tuple[str, float]] = []
        for reference, vector in self._vector_cache.items():
            sim = _cosine_similarity(query_vec, vector)
            scored.append((reference, _to_unit_interval(sim)))

        scored.sort(key=lambda item: item[1], reverse=True)
        return {reference: score for reference, score in scored[:top_k]}

    def _load_sources_by_reference(self, refs: set[str]) -> dict[str, KnowledgeSource]:
        if not refs:
            return {}

        placeholders = ",".join("?" for _ in refs)
        query = (
            "SELECT reference, reference_type, title, content FROM kb_meta "
            f"WHERE reference IN ({placeholders})"
        )

        with self._connect() as conn:
            rows = conn.execute(query, tuple(refs)).fetchall()

        out: dict[str, KnowledgeSource] = {}
        for reference, reference_type, title, content in rows:
            out[reference] = KnowledgeSource(
                reference=reference,
                reference_type=reference_type,
                title=title,
                content=content,
                score=0.0,
            )
        return out

    def search(self, query: str, top_k: int = 5) -> list[KnowledgeSource]:
        if not query.strip():
            return []

        lexical_scores = self._search_lexical_scores(query, top_k=max(top_k * 6, top_k))

        if not self.embedding_provider or self.embedding_weight <= 0.0:
            refs = set(lexical_scores.keys())
            by_ref = self._load_sources_by_reference(refs)
            out: list[KnowledgeSource] = []
            for ref, score in sorted(lexical_scores.items(), key=lambda kv: kv[1], reverse=True)[:top_k]:
                src = by_ref.get(ref)
                if src:
                    out.append(src.model_copy(update={"score": float(score)}))
            return out

        vector_scores = self._search_embedding_scores(query, top_k=max(top_k * 12, top_k))
        candidate_refs = set(lexical_scores.keys()).union(vector_scores.keys())
        if not candidate_refs:
            return []

        by_ref = self._load_sources_by_reference(candidate_refs)
        wl = self.lexical_weight
        we = self.embedding_weight
        denom = wl + we if (wl + we) > 0.0 else 1.0

        fused: list[KnowledgeSource] = []
        for ref in candidate_refs:
            src = by_ref.get(ref)
            if not src:
                continue
            ls = lexical_scores.get(ref, 0.0)
            vs = vector_scores.get(ref, 0.0)
            score = ((wl * ls) + (we * vs)) / denom
            fused.append(src.model_copy(update={"score": float(score)}))

        fused.sort(key=lambda s: s.score, reverse=True)
        return fused[:top_k]
