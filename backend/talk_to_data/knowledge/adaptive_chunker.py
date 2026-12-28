"""Adaptive & Hierarchical Chunking Engine (AegisBox v2.1).

Builds a 3-level hierarchy (Document -> Semantic Unit -> Retrieval Chunk) with
document-type-specific chunkers for legal, contract, technical, tabular/Excel,
report/policy, and generic unstructured content.
"""
from __future__ import annotations

from dataclasses import dataclass, field
import hashlib
import io
from pathlib import Path
import re
from typing import Any

from pypdf import PdfReader

from ..upstream import extract_extended_text
from .chunking import KnowledgeChunk
from .domains import classify_document_domain

try:
    import openpyxl
except ImportError:  # pragma: no cover
    openpyxl = None


PREPROCESSING_VERSION = "adaptive-v2.1.0"

DEFAULT_TOKEN_TARGETS: dict[str, dict[str, int]] = {
    "legal": {"target_min": 250, "target_max": 500, "min_tokens": 50, "max_tokens": 560, "overlap_tokens": 0},
    "contract": {"target_min": 250, "target_max": 500, "min_tokens": 50, "max_tokens": 560, "overlap_tokens": 35},
    "technical": {"target_min": 400, "target_max": 700, "min_tokens": 60, "max_tokens": 760, "overlap_tokens": 45},
    "report": {"target_min": 400, "target_max": 700, "min_tokens": 60, "max_tokens": 760, "overlap_tokens": 45},
    "compliance": {"target_min": 350, "target_max": 650, "min_tokens": 60, "max_tokens": 720, "overlap_tokens": 40},
    "spreadsheet": {"target_min": 250, "target_max": 550, "min_tokens": 30, "max_tokens": 620, "overlap_tokens": 0},
    "generic": {"target_min": 400, "target_max": 600, "min_tokens": 60, "max_tokens": 660, "overlap_tokens": 40},
}

_DATE_RE = re.compile(r"\b(20[0-9]{2}-[01][0-9]-[0-3][0-9]|[0-3]?[0-9]/[01]?[0-9]/20[0-9]{2})\b")
_REF_RE = re.compile(
    r"\b(?:Lei|Decreto-Lei|Portaria|Regulamento|Diretiva|RGPD|GDPR|NIS2|DORA|AI\s+Act|ISO/IEC\s*27001)\s*(?:n\.?[º°]?\s*[0-9]+(?:/[0-9]{2,4})?|\(UE\)\s*[0-9]{4}/[0-9]+)?",
    re.IGNORECASE,
)
_UNIT_RE = re.compile(r"(?:€|EUR|USD|%|ms|GB|MB|GiB|MiB|kg|horas|dias)", re.IGNORECASE)

_LEGAL_TOP_RE = re.compile(
    r"^(?:DIPLOMA|LIVRO|T[ÍI]TULO|CAP[ÍI]TULO|SEC[ÇC][ÃA]O|SUBSEC[ÇC][ÃA]O)\b.*$",
    re.IGNORECASE,
)
_LEGAL_ARTICLE_RE = re.compile(r"^(?:Artigo|ARTIGO|Art\.?)\s+[0-9]+[.\u00ba\u00b0\u00aa]?\b.*$")
_CONTRACT_CLAUSE_RE = re.compile(
    r"^(?:CL[ÁA]USULA\s+[0-9IVXLCDM]+[\u00aa\u00ba.]?.*|ANEXO\s+[0-9IVXLCDM]+.*|CONSIDERANDOS\b.*|ENTRE:|OUTORGANTES?\b.*)$",
    re.IGNORECASE,
)
_TECH_UNIT_RE = re.compile(
    r"^(?:#{1,4}\s+.+|ADR[- ]?[0-9]+.*|Cap[íi]tulo\s+[0-9]+.*|Sec[çc][ãa]o\s+[0-9.]+.*|Procedimento\s+[0-9.]+.*|Procedure\s+[0-9.]+.*|(?:GET|POST|PUT|PATCH|DELETE)\s+/[^\s]+)$",
    re.IGNORECASE,
)
_REPORT_UNIT_RE = re.compile(
    r"^(?:#{1,4}\s+.+|Sec[çc][ãa]o\s+[0-9.]+.*|Achado\s+[A-Z0-9._-]+.*|Indicador(?:es)?[: ].*|KPI[: ].*|Conclus[ãa]o(?:es)?[: ]?.*|Recomenda[çc][ãa]o(?:es)?[: ]?.*|Framework[: ].*|Requisito\s+[A-Z0-9._-]+.*|Controlo\s+[A-Z0-9._-]+.*)$",
    re.IGNORECASE,
)


def estimate_tokens(text: str) -> int:
    """Fast deterministic token estimator (~word + punctuation pieces, calibrated for PT/EN)."""
    clean = (text or "").strip()
    if not clean:
        return 0
    pieces = re.findall(r"[A-Za-z0-9À-ÿ_-]+|[^\w\s]", clean)
    return max(1, int(round(len(pieces) * 1.15)))


@dataclass(frozen=True)
class ChunkingConfig:
    strategy: str
    target_min_tokens: int
    target_max_tokens: int
    min_tokens: int
    max_tokens: int
    overlap_tokens: int

    @classmethod
    def for_strategy(cls, strategy: str, *, overlap_override: int | None = None) -> "ChunkingConfig":
        key = strategy if strategy in DEFAULT_TOKEN_TARGETS else "generic"
        cfg = DEFAULT_TOKEN_TARGETS[key]
        overlap = cfg["overlap_tokens"] if overlap_override is None else max(0, min(int(overlap_override), 120))
        return cls(
            strategy=key,
            target_min_tokens=cfg["target_min"],
            target_max_tokens=cfg["target_max"],
            min_tokens=cfg["min_tokens"],
            max_tokens=cfg["max_tokens"],
            overlap_tokens=overlap,
        )


@dataclass
class DocumentLevel1:
    document_id: str
    tenant_id: str
    filename: str
    extension: str
    document_type: str
    domain: str
    strategy: str
    source_url: str
    version_number: int
    content_sha256: str
    document_date: str | None
    metadata: dict[str, Any] = field(default_factory=dict)


@dataclass
class SemanticUnitLevel2:
    id: str
    document_id: str
    tenant_id: str
    version_number: int
    unit_index: int
    unit_type: str
    title: str
    section_path: str
    text: str
    token_count: int
    content_hash: str
    parent_unit_id: str | None = None
    page_number: int | None = None
    sheet_name: str | None = None
    metadata: dict[str, Any] = field(default_factory=dict)


@dataclass
class RetrievalChunkLevel3:
    id: str
    document_id: str
    tenant_id: str
    version_number: int
    semantic_unit_id: str
    chunk_index: int
    section_reference: str
    text: str
    token_count: int
    content_hash: str
    page_number: int | None = None
    sheet_name: str | None = None
    metadata: dict[str, Any] = field(default_factory=dict)

    def to_knowledge_chunk(self, *, filename: str, source_url: str, domain: str, strategy: str, document_date: str | None) -> KnowledgeChunk:
        return KnowledgeChunk(
            chunk_id=self.id,
            document_id=self.document_id,
            filename=filename,
            source_url=source_url,
            tenant_id=self.tenant_id,
            domain=domain,
            strategy=strategy,
            section_reference=self.section_reference,
            text=self.text,
            content_hash=self.content_hash,
            page_number=self.page_number,
            version=str(self.version_number),
            document_date=document_date,
        )


def analyze_document_structure(filename: str, extension: str, sample_text: str) -> tuple[str, str, str]:
    """Return (document_type, domain, chunking_strategy) without dropping existing domain rules."""
    ext = (extension or Path(filename).suffix).lower()
    low = (sample_text or "").lower()
    if ext in (".xlsx", ".csv"):
        return ("tabular", "business", "spreadsheet")

    domain, raw_strategy = classify_document_domain(filename, sample_text)
    if re.search(r"\bcl[áa]usula\b|\bcontratad[ao]\b|\boutorgante\b", low):
        return ("contract", "legal", "contract")
    if re.search(r"\bartigo\s+[0-9]+|\bdecreto-lei\b|\bdiploma\b|\bal[íi]nea\b|\bregulamento\s+\(ue\)", low):
        return ("legal", "legal", "legal")
    if raw_strategy == "compliance" or re.search(r"\b(nis2|rgpd|gdpr|dora|iso/iec\s*27001|eu ai act)\b", low) and "política" not in low:
        return ("compliance", "compliance", "compliance")
    if re.search(r"\b(pol[íi]tica|relat[óo]rio|indicador|kpi|recomenda[çc][ãa]o|conclus[ãa]o)\b", low) or raw_strategy == "report":
        return ("report", domain, "report")
    if raw_strategy == "technical" or ext in (".md",) and ("```" in sample_text or "api" in low or "procedimento" in low):
        return ("technical", "technical", "technical")
    if not sample_text.strip() or len(re.findall(r"^(?:#|artigo|cl[áa]usula|sec[çc][ãa]o)", sample_text, re.IGNORECASE | re.MULTILINE)) == 0:
        return ("generic", domain, "generic")
    return (raw_strategy, domain, raw_strategy if raw_strategy in DEFAULT_TOKEN_TARGETS else "generic")


def extract_tabular_structured(filename: str, extension: str, raw_bytes: bytes) -> list[dict[str, Any]]:
    """Extract sheet/table/headers/units/formulas/row groups preserving column relationships."""
    ext = extension.lower()
    tables: list[dict[str, Any]] = []
    if ext == ".xlsx" and openpyxl is not None:
        wb_val = openpyxl.load_workbook(io.BytesIO(raw_bytes), read_only=True, data_only=True)
        wb_frm = openpyxl.load_workbook(io.BytesIO(raw_bytes), read_only=True, data_only=False)
        try:
            for s_idx, sheet_val in enumerate(wb_val.worksheets):
                sheet_frm = wb_frm.worksheets[s_idx]
                rows_val = list(sheet_val.iter_rows(values_only=True))
                rows_frm = list(sheet_frm.iter_rows(values_only=True))
                headers: list[str] = []
                data_rows: list[str] = []
                formulas: list[str] = []
                units: set[str] = set()
                for r_i, row in enumerate(rows_val):
                    vals = [("" if v is None else str(v).strip()) for v in row]
                    if not any(vals):
                        continue
                    if not headers:
                        headers = [v or f"Col{j+1}" for j, v in enumerate(vals)]
                        units.update(_UNIT_RE.findall(" ".join(headers)))
                        continue
                    frm_row = rows_frm[r_i] if r_i < len(rows_frm) else ()
                    rendered_cells: list[str] = []
                    for c_j, val in enumerate(vals):
                        col = headers[c_j] if c_j < len(headers) else f"Col{c_j+1}"
                        frm_cell = frm_row[c_j] if c_j < len(frm_row) else None
                        if isinstance(frm_cell, str) and frm_cell.startswith("="):
                            formulas.append(f"{col} (linha {r_i+1}): {frm_cell} = {val}")
                            rendered_cells.append(f"{col}: {val} [formula {frm_cell}]")
                        elif val:
                            rendered_cells.append(f"{col}: {val}")
                        units.update(_UNIT_RE.findall(val))
                    if rendered_cells:
                        data_rows.append(" | ".join(rendered_cells))
                if headers or data_rows:
                    tables.append({
                        "workbook": filename,
                        "sheet_name": sheet_val.title,
                        "table_name": f"{filename}:{sheet_val.title}",
                        "headers": headers,
                        "units": sorted(units),
                        "formulas": formulas[:20],
                        "rows": data_rows,
                    })
        finally:
            wb_val.close()
            wb_frm.close()
        return tables

    # Fallback .csv (preserve workbook/sheet parity cleanly)
    text = extract_extended_text(".csv" if ext == ".csv" else ext, raw_bytes)
    lines = [ln.strip() for ln in text.splitlines() if ln.strip()]
    if not lines:
        return []
    headers = [h.strip() for h in lines[0].split("|")]
    units = sorted(_UNIT_RE.findall(" ".join(lines)))
    data_rows: list[str] = []
    for ln in lines[1:]:
        parts = [p.strip() for p in ln.split("|")]
        pairs = [f"{headers[i] if i < len(headers) else f'Col{i+1}'}: {v}" for i, v in enumerate(parts) if v]
        if pairs:
            data_rows.append(" | ".join(pairs))
    tables.append({
        "workbook": filename,
        "sheet_name": "CSV",
        "table_name": f"{filename}:CSV",
        "headers": headers,
        "units": units,
        "formulas": [],
        "rows": data_rows,
    })
    return tables


def _split_tokens_with_context(
    text: str,
    *,
    max_tokens: int,
    overlap_tokens: int,
    prefix_header: str = "",
) -> list[str]:
    """Split text cleanly along paragraph/sentence boundaries while enforcing max_tokens."""
    clean = (text or "").strip()
    if not clean:
        return []
    if estimate_tokens(clean) <= max_tokens:
        return [clean]

    paragraphs = [p.strip() for p in re.split(r"\n{2,}", clean) if p.strip()]
    if len(paragraphs) == 1:
        # Split on single newlines or sentences if a single large paragraph
        paragraphs = [s.strip() for s in re.split(r"(?<=[.!?])\s+|\n", clean) if s.strip()]

    parts: list[str] = []
    current: list[str] = []
    for para in paragraphs:
        candidate = "\n".join(current + [para]) if current else para
        if current and estimate_tokens((prefix_header + "\n" if prefix_header else "") + candidate) > max_tokens:
            chunk_body = "\n".join(current).strip()
            if prefix_header and not chunk_body.startswith(prefix_header):
                chunk_body = f"{prefix_header}\n{chunk_body}".strip()
            parts.append(chunk_body)
            if overlap_tokens > 0:
                tail_words = current[-1].split()
                keep = " ".join(tail_words[-overlap_tokens:])
                current = [keep, para] if keep else [para]
            else:
                current = [para]
        else:
            current.append(para)

    if current:
        chunk_body = "\n".join(current).strip()
        if prefix_header and not chunk_body.startswith(prefix_header):
            chunk_body = f"{prefix_header}\n{chunk_body}".strip()
        parts.append(chunk_body)
    return [p for p in parts if p]


def chunk_fixed_window(text: str, *, window_tokens: int = 320, overlap_tokens: int = 40) -> list[str]:
    """Baseline fixed token window chunker used solely for Phase 8 comparative benchmarking."""
    words = (text or "").split()
    if not words:
        return []
    step = max(1, window_tokens - overlap_tokens)
    out: list[str] = []
    for i in range(0, len(words), step):
        seg = " ".join(words[i : i + window_tokens]).strip()
        if seg:
            out.append(seg)
        if i + window_tokens >= len(words):
            break
    return out


class AdaptiveChunkingEngine:
    """Builds Level 1 Document, Level 2 Semantic Units, and Level 3 Retrieval Chunks."""

    def build_hierarchy(
        self,
        *,
        document_id: str,
        filename: str,
        extension: str,
        raw_bytes: bytes,
        tenant_id: str,
        source_url: str = "",
        version_number: int = 1,
        overlap_override: int | None = None,
    ) -> tuple[DocumentLevel1, list[SemanticUnitLevel2], list[RetrievalChunkLevel3]]:
        ext = (extension or Path(filename).suffix).lower()
        content_sha = hashlib.sha256(raw_bytes).hexdigest()

        # Load pages cleanly reusing pypdf / extract_extended_text
        if ext == ".pdf":
            reader = PdfReader(io.BytesIO(raw_bytes))
            pages = [(i, (p.extract_text() or "").strip()) for i, p in enumerate(reader.pages, start=1) if (p.extract_text() or "").strip()]
            if not pages:
                pages = [(1, "")]
        elif ext in (".txt", ".md"):
            pages = [(None, raw_bytes.decode("utf-8-sig", errors="replace").strip())]
        else:
            pages = [(None, extract_extended_text(ext, raw_bytes))]

        sample_text = "\n".join(t for _, t in pages[:3])
        doc_type, domain, strategy = analyze_document_structure(filename, ext, sample_text)
        cfg = ChunkingConfig.for_strategy(strategy, overlap_override=overlap_override)
        date_m = _DATE_RE.search(sample_text[:3000])
        doc_date = date_m.group(1) if date_m else None

        doc_lvl1 = DocumentLevel1(
            document_id=document_id,
            tenant_id=tenant_id,
            filename=filename,
            extension=ext,
            document_type=doc_type,
            domain=domain,
            strategy=strategy,
            source_url=source_url,
            version_number=version_number,
            content_sha256=content_sha,
            document_date=doc_date,
            metadata={"preprocessing_version": PREPROCESSING_VERSION, "target_tokens": [cfg.target_min_tokens, cfg.target_max_tokens]},
        )

        units: list[SemanticUnitLevel2] = []
        chunks: list[RetrievalChunkLevel3] = []

        # Branch A: Structured Tabular / Excel (.xlsx, .csv)
        if strategy == "spreadsheet":
            tables = extract_tabular_structured(filename, ext, raw_bytes)
            for u_idx, tbl in enumerate(tables, start=1):
                header_ctx = f"Workbook: {tbl['workbook']} | Folha: {tbl['sheet_name']} | Cabeçalhos: {' | '.join(tbl['headers'])}"
                if tbl["units"]:
                    header_ctx += f" | Unidades: {', '.join(tbl['units'])}"
                full_tbl_text = header_ctx + "\n" + "\n".join(tbl["rows"])
                if tbl["formulas"]:
                    full_tbl_text += "\nFórmulas:\n" + "\n".join(tbl["formulas"])
                u_hash = hashlib.sha256(f"{document_id}|v{version_number}|u{u_idx}|{full_tbl_text}".encode("utf-8")).hexdigest()
                unit_id = f"{document_id}-v{version_number}-u{u_idx:04d}"
                unit = SemanticUnitLevel2(
                    id=unit_id,
                    document_id=document_id,
                    tenant_id=tenant_id,
                    version_number=version_number,
                    unit_index=u_idx,
                    unit_type="table",
                    title=tbl["table_name"],
                    section_path=f"{tbl['workbook']} > {tbl['sheet_name']}",
                    sheet_name=tbl["sheet_name"],
                    text=full_tbl_text,
                    token_count=estimate_tokens(full_tbl_text),
                    content_hash=u_hash,
                    metadata={"headers": tbl["headers"], "units": tbl["units"], "formulas": tbl["formulas"]},
                )
                units.append(unit)

                # Group rows keeping header_ctx in EVERY retrieval chunk so columns are never orphaned
                row_buf: list[str] = []
                for row_str in tbl["rows"] or ["(sem linhas)"]:
                    candidate = header_ctx + "\n" + "\n".join(row_buf + [row_str])
                    if row_buf and estimate_tokens(candidate) > cfg.max_tokens:
                        c_text = header_ctx + "\n" + "\n".join(row_buf)
                        self._append_chunk(chunks, doc_lvl1, unit, c_text, section_ref=f"Folha: {tbl['sheet_name']}")
                        row_buf = [row_str]
                    else:
                        row_buf.append(row_str)
                if row_buf:
                    c_text = header_ctx + "\n" + "\n".join(row_buf)
                    if tbl["formulas"]:
                        c_text += "\nFórmulas: " + "; ".join(tbl["formulas"][:5])
                    self._append_chunk(chunks, doc_lvl1, unit, c_text, section_ref=f"Folha: {tbl['sheet_name']}")
            return doc_lvl1, units, chunks

        # Branch B: Document-aware structural extraction across pages
        raw_units: list[dict[str, Any]] = []
        current_chapter = ""
        current_title = "Secção Geral"
        current_type = "section"
        current_page: int | None = pages[0][0] if pages else None
        buf: list[str] = []
        in_code = False

        def flush_raw_unit():
            text_body = "\n".join(buf).strip()
            buf.clear()
            if not text_body:
                return
            section_path = f"{current_chapter} > {current_title}".strip(" >") if current_chapter and current_chapter != current_title else current_title
            raw_units.append({
                "unit_type": current_type,
                "title": current_title[:220],
                "section_path": section_path[:340],
                "page_number": current_page,
                "text": text_body,
            })

        for page_num, page_text in pages:
            for ln in page_text.splitlines():
                st = ln.strip()
                if strategy == "technical" and st.startswith("```"):
                    in_code = not in_code
                if not in_code and st:
                    if strategy == "legal":
                        if _LEGAL_TOP_RE.match(st):
                            flush_raw_unit()
                            current_chapter = st[:160]
                            current_title = st[:200]
                            current_type = "chapter"
                            current_page = page_num
                        elif _LEGAL_ARTICLE_RE.match(st):
                            flush_raw_unit()
                            current_title = st[:200]
                            current_type = "article"
                            current_page = page_num
                    elif strategy == "contract":
                        if _CONTRACT_CLAUSE_RE.match(st):
                            flush_raw_unit()
                            current_title = st[:200]
                            current_type = "clause"
                            current_page = page_num
                    elif strategy == "technical":
                        if _TECH_UNIT_RE.match(st):
                            flush_raw_unit()
                            current_title = st.lstrip("# ").strip()[:200]
                            current_type = "procedure" if "procedimento" in st.lower() or "procedure" in st.lower() else "section"
                            current_page = page_num
                    elif strategy in ("report", "compliance"):
                        if _REPORT_UNIT_RE.match(st):
                            flush_raw_unit()
                            current_title = st.lstrip("# ").strip()[:200]
                            current_type = "section"
                            current_page = page_num
                buf.append(ln)
        flush_raw_unit()

        if not raw_units:
            combined = "\n\n".join(t for _, t in pages if t.strip())
            if combined:
                raw_units.append({
                    "unit_type": "generic",
                    "title": filename,
                    "section_path": filename,
                    "page_number": pages[0][0] if pages else None,
                    "text": combined,
                })

        # Merge undersized non-heading units ONLY within generic/report unless they hold distinct headings
        merged_units: list[dict[str, Any]] = []
        for ru in raw_units:
            t_cnt = estimate_tokens(ru["text"])
            if merged_units and strategy == "generic" and t_cnt < cfg.min_tokens and estimate_tokens(merged_units[-1]["text"]) + t_cnt <= cfg.target_max_tokens:
                merged_units[-1]["text"] += "\n\n" + ru["text"]
            else:
                merged_units.append(ru)

        # Build Level 2 semantic units & Level 3 retrieval chunks
        for u_idx, ru in enumerate(merged_units, start=1):
            u_text = ru["text"]
            u_tokens = estimate_tokens(u_text)
            refs = sorted(set(_REF_RE.findall(u_text)))
            unit_id = f"{document_id}-v{version_number}-u{u_idx:04d}"
            u_hash = hashlib.sha256(f"{document_id}|v{version_number}|{ru['title']}|{u_text}".encode("utf-8")).hexdigest()
            unit = SemanticUnitLevel2(
                id=unit_id,
                document_id=document_id,
                tenant_id=tenant_id,
                version_number=version_number,
                unit_index=u_idx,
                unit_type=ru["unit_type"],
                title=ru["title"],
                section_path=ru["section_path"],
                page_number=ru["page_number"],
                text=u_text,
                token_count=u_tokens,
                content_hash=u_hash,
                metadata={
                    "legal_references": refs,
                    "tiny_unit_flagged": u_tokens < cfg.min_tokens,
                    "has_code_block": "```" in u_text,
                    "has_table": "|" in u_text and u_text.count("|") >= 3,
                },
            )
            units.append(unit)

            # Intact clause / article / unit if within max_tokens; otherwise parent-linked subchunks
            if u_tokens <= cfg.max_tokens:
                self._append_chunk(
                    chunks,
                    doc_lvl1,
                    unit,
                    u_text,
                    section_ref=unit.title,
                    tiny_flagged=(u_tokens < cfg.min_tokens),
                )
            else:
                prefix = f"[{unit.title}]" if ru["unit_type"] in ("clause", "article", "procedure") else ""
                subparts = _split_tokens_with_context(
                    u_text,
                    max_tokens=cfg.max_tokens,
                    overlap_tokens=cfg.overlap_tokens,
                    prefix_header=prefix,
                )
                for sp in subparts:
                    self._append_chunk(
                        chunks,
                        doc_lvl1,
                        unit,
                        sp,
                        section_ref=unit.title,
                        tiny_flagged=(estimate_tokens(sp) < cfg.min_tokens),
                        split_from_oversized=True,
                    )

        return doc_lvl1, units, chunks

    @staticmethod
    def _append_chunk(
        chunks: list[RetrievalChunkLevel3],
        doc: DocumentLevel1,
        unit: SemanticUnitLevel2,
        text: str,
        *,
        section_ref: str,
        tiny_flagged: bool = False,
        split_from_oversized: bool = False,
    ) -> None:
        idx = len(chunks) + 1
        chash = hashlib.sha256(f"{PREPROCESSING_VERSION}|{section_ref}|{text}".encode("utf-8")).hexdigest()
        chunks.append(
            RetrievalChunkLevel3(
                id=f"{doc.document_id}-v{doc.version_number}-rc{idx:04d}",
                document_id=doc.document_id,
                tenant_id=doc.tenant_id,
                version_number=doc.version_number,
                semantic_unit_id=unit.id,
                chunk_index=idx,
                section_reference=section_ref[:240],
                page_number=unit.page_number,
                sheet_name=unit.sheet_name,
                text=text,
                token_count=estimate_tokens(text),
                content_hash=chash,
                metadata={
                    "tiny_chunk": tiny_flagged,
                    "split_from_oversized": split_from_oversized,
                    "unit_type": unit.unit_type,
                    "section_path": unit.section_path,
                },
            )
        )
