"""Document-aware structural chunkers preserving document, page, section, temporal, and tenant traceability."""
from __future__ import annotations

from dataclasses import dataclass, field
import hashlib
from pathlib import Path
import re
from typing import Any

from pypdf import PdfReader

from ..upstream import extract_extended_text


@dataclass
class KnowledgeChunk:
    chunk_id: str
    document_id: str
    filename: str
    source_url: str
    tenant_id: str
    domain: str
    strategy: str
    section_reference: str
    text: str
    content_hash: str
    page_number: int | None = None
    version: str = "1.0"
    document_date: str | None = None
    permissions: dict[str, Any] = field(default_factory=lambda: {"scope": "tenant", "role_min": "USER"})

    def to_metadata(self) -> dict[str, Any]:
        return {
            "chunk_id": self.chunk_id,
            "document_id": self.document_id,
            "filename": self.filename,
            "source_url": self.source_url,
            "page_number": self.page_number,
            "section_reference": self.section_reference,
            "version": self.version,
            "document_date": self.document_date,
            "tenant_id": self.tenant_id,
            "domain": self.domain,
            "strategy": self.strategy,
            "permissions": self.permissions,
            "content_hash": self.content_hash,
        }


_LEGAL_HEADING = re.compile(
    r"^(?:DIPLOMA|LIVRO|T[ÍI]TULO|CAP[ÍI]TULO|SEC[ÇC][ÃA]O|SUBSEC[ÇC][ÃA]O|Artigo\s+[0-9]+[.º°ª]?|ARTIGO\s+[0-9]+[.º°ª]?)\b.*",
    re.IGNORECASE,
)
_CONTRACT_HEADING = re.compile(
    r"^(?:CL[ÁA]USULA\s+[0-9IVXLCDM]+[ªº.]?|SEC[ÇC][ÃA]O\s+[0-9IVXLCDM]+|SUBCL[ÁA]USULA\s+[0-9.]+|ANEXO\s+[0-9A-Z]+|CONSIDERANDOS|ENTRE:|PRIMEIRA\s+OUTORGANTE|SEGUNDA\s+OUTORGANTE)\b.*",
    re.IGNORECASE,
)
_TECH_HEADING = re.compile(
    r"^(?:#{1,4}\s+.+|ADR[- ]?[0-9]+.*|(?:GET|POST|PUT|PATCH|DELETE)\s+/[^\s]+|Procedimento\s+[0-9.]+.*|Passo\s+[0-9]+.*|Cap[íi]tulo\s+[0-9]+.*|Sec[çc][ãa]o\s+[0-9.]+.*)$",
    re.IGNORECASE,
)
_COMPLIANCE_HEADING = re.compile(
    r"^(?:Framework[: ]|Requisito\s+[A-Z0-9._-]+|Controlo\s+[A-Z0-9._-]+|(?:GDPR|RGPD|NIS2|DORA|AIACT|ISO[-_ ]?27001|ART\.?\s*[0-9]+)[- :0-9A-Z]*|Evid[êe]ncia\s+exigida.*|Orientação\s+de\s+implementa[çc][ãa]o.*)$",
    re.IGNORECASE,
)
_REPORT_HEADING = re.compile(
    r"^(?:#{1,4}\s+.+|Sec[çc][ãa]o\s+[0-9.]+.*|Achado\s+[A-Z0-9._-]+.*|Indicador[: ].*|KPI[: ].*|Recomenda[çc][ãa]o.*|Conclus[ãa]o.*)$",
    re.IGNORECASE,
)
_SHEET_HEADING = re.compile(r"^##\s*Folha:\s*(.+)$", re.IGNORECASE)
_DATE_RE = re.compile(r"\b(20[0-9]{2}-[01][0-9]-[0-3][0-9]|[0-3]?[0-9]/[01]?[0-9]/20[0-9]{2})\b")


def load_document_pages(path: Path, extension: str) -> list[tuple[int | None, str]]:
    """Reuse existing parsers (`pypdf`, `extract_extended_text`) to return [(page_number, text)]."""
    ext = extension.lower()
    if ext == ".pdf":
        reader = PdfReader(str(path))
        pages: list[tuple[int | None, str]] = []
        for idx, page in enumerate(reader.pages, start=1):
            txt = (page.extract_text() or "").strip()
            if txt:
                pages.append((idx, txt))
        return pages or [(1, "")]
    raw = path.read_bytes()
    if ext in (".txt", ".md"):
        return [(None, raw.decode("utf-8-sig", errors="replace").strip())]
    return [(None, extract_extended_text(ext, raw))]


def _detect_document_date(text: str) -> str | None:
    m = _DATE_RE.search(text[:3000])
    return m.group(1) if m else None


def _heading_pattern(strategy: str) -> re.Pattern[str] | None:
    return {
        "legal": _LEGAL_HEADING,
        "contract": _CONTRACT_HEADING,
        "technical": _TECH_HEADING,
        "compliance": _COMPLIANCE_HEADING,
        "report": _REPORT_HEADING,
        "spreadsheet": _SHEET_HEADING,
    }.get(strategy)


def _split_oversized(text: str, max_chars: int = 1600, overlap: int = 160) -> list[str]:
    clean = text.strip()
    if len(clean) <= max_chars:
        return [clean] if clean else []
    out: list[str] = []
    start = 0
    while start < len(clean):
        end = min(len(clean), start + max_chars)
        if end < len(clean):
            nl = clean.rfind("\n", start + max_chars // 2, end)
            if nl > start:
                end = nl
        out.append(clean[start:end].strip())
        if end >= len(clean):
            break
        start = max(end - overlap, start + 1)
    return [c for c in out if c]


def chunk_document(
    *,
    document_id: str,
    filename: str,
    source_url: str,
    tenant_id: str,
    domain: str,
    strategy: str,
    pages: list[tuple[int | None, str]],
    version: str = "1.0",
    max_chars: int = 1600,
) -> list[KnowledgeChunk]:
    """Split a document into structurally labeled chunks respecting domain boundaries."""
    full_sample = "\n".join(t for _, t in pages[:2])
    doc_date = _detect_document_date(full_sample)
    pattern = _heading_pattern(strategy)
    chunks: list[KnowledgeChunk] = []
    seq = 0

    for page_num, raw_text in pages:
        lines = raw_text.splitlines()
        current_section = f"Secção Geral (Pág. {page_num})" if page_num else "Secção Geral"
        buf: list[str] = []
        in_code_block = False

        def flush_buf():
            nonlocal seq
            joined = "\n".join(buf).strip()
            buf.clear()
            if not joined:
                return
            for part in _split_oversized(joined, max_chars=max_chars):
                seq += 1
                chash = hashlib.sha256(f"{document_id}|{current_section}|{part}".encode("utf-8")).hexdigest()
                chunks.append(
                    KnowledgeChunk(
                        chunk_id=f"{document_id}-chk-{seq:04d}",
                        document_id=document_id,
                        filename=filename,
                        source_url=source_url,
                        tenant_id=tenant_id,
                        domain=domain,
                        strategy=strategy,
                        section_reference=current_section[:220],
                        text=part,
                        content_hash=chash,
                        page_number=page_num,
                        version=version,
                        document_date=doc_date,
                    )
                )

        if strategy == "spreadsheet":
            # Keep CSV/XLSX header line with bounded coherent row groups
            header_line = ""
            row_group: list[str] = []
            for raw_line in lines:
                line = raw_line.strip()
                if not line:
                    continue
                m = _SHEET_HEADING.match(line)
                if m:
                    if row_group:
                        buf.extend(row_group)
                        flush_buf()
                        row_group = []
                    current_section = f"Folha: {m.group(1).strip()}"
                    header_line = ""
                    continue
                if not header_line and "|" in line:
                    header_line = line
                    row_group.append(f"Cabeçalho: {header_line}")
                    continue
                row_group.append(line)
                if len("\n".join(row_group)) >= 1100:
                    buf.extend(row_group)
                    flush_buf()
                    row_group = [f"Cabeçalho: {header_line}"] if header_line else []
            if row_group and (len(row_group) > 1 or not header_line):
                buf.extend(row_group)
                flush_buf()
            continue

        for raw_line in lines:
            stripped = raw_line.strip()
            if strategy == "technical" and stripped.startswith("```"):
                in_code_block = not in_code_block
            if not in_code_block and pattern and stripped and pattern.match(stripped):
                flush_buf()
                current_section = stripped.lstrip("# ").strip()[:220]
            buf.append(raw_line)
        flush_buf()

    return chunks
