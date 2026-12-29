"""AegisBox Document Studio — PT/UE Compliant Document Drafting & Word (.docx) Export."""
from __future__ import annotations

from datetime import date, datetime, timezone
import difflib
from io import BytesIO
from pathlib import Path
import re
from typing import Any
import unicodedata

from docx import Document
from docx.oxml import OxmlElement, parse_xml
from docx.oxml.ns import nsdecls, qn
from docx.shared import Inches, Pt, RGBColor

from .chunking import load_document_pages
from .doc_intel import DISCLAIMER_DOC_INTEL

DOCUMENT_TEMPLATES: tuple[dict[str, Any], ...] = (
    {
        "id": "contrato_prestacao_servicos_pt",
        "title": "Contrato de Prestação de Serviços & SLA (PT/UE)",
        "category": "Contratos Comerciais",
        "description": "Minuta completa com objeto, SLA, preço, proteção de dados (RGPD Art. 28.º), sigilo, responsabilidade e foro português.",
        "default_frameworks": ["RGPD", "DORA", "GOVERNANCE_ISO27001"],
        "recommended_for": "Fornecedores de software, consultoria, cloud soberana e serviços empresariais.",
    },
    {
        "id": "acordo_dpa_rgpd",
        "title": "Acordo de Subcontratação de Dados Pessoais — DPA (RGPD Art. 28.º)",
        "category": "Privacidade & RGPD",
        "description": "Adenda jurídica obrigatória sempre que um parceiro trate dados pessoais por conta da empresa, alinhada com RGPD e Lei n.º 58/2019.",
        "default_frameworks": ["RGPD", "NIS2", "GOVERNANCE_ISO27001"],
        "recommended_for": "Subcontratantes de RH, contabilidade, CRM, saúde, suporte TI e nuvem.",
    },
    {
        "id": "politica_seguranca_nis2",
        "title": "Política de Segurança da Informação & Incidentes (NIS2 / DORA)",
        "category": "Cibersegurança & Resiliência",
        "description": "Política corporativa pronta para auditoria com controlo de acessos, MFA, cifragem, backups, cadeia de fornecimento e prazos 24h/72h.",
        "default_frameworks": ["NIS2", "DORA", "GOVERNANCE_ISO27001"],
        "recommended_for": "Cumprimento da Diretiva (UE) 2022/2555 (NIS2), DORA e ISO/IEC 27001.",
    },
    {
        "id": "procedimento_sop_interno",
        "title": "Procedimento Operacional Padrão (SOP) & Registo de Evidências",
        "category": "Operações & Auditoria",
        "description": "Estrutura padronizada com âmbito, responsabilidades, fluxo passo-a-passo, KPIs e evidências SHA-256 para inspeções.",
        "default_frameworks": ["GOVERNANCE_ISO27001", "NIS2"],
        "recommended_for": "Processos internos auditáveis, resposta a incidentes, onboarding e controlo operacional.",
    },
    {
        "id": "contrato_teletrabalho_pt",
        "title": "Acordo / Adenda de Teletrabalho (Código do Trabalho PT)",
        "category": "Laboral & RH (PT)",
        "description": "Adenda compatível com o Código do Trabalho português incluindo local de trabalho, equipamentos, despesas, SST e dever de desligamento.",
        "default_frameworks": ["LABOUR_PT", "RGPD", "GOVERNANCE_ISO27001"],
        "recommended_for": "Regime híbrido ou remoto com colaboradores em Portugal.",
    },
    {
        "id": "checklist_aipd_cnpd",
        "title": "Avaliação de Impacto sobre a Proteção de Dados — AIPD (CNPD)",
        "category": "Privacidade & IA",
        "description": "Documento de avaliação prévia de necessidade, proporcionalidade, riscos aos titulares e medidas mitigadoras para sistemas críticos ou IA.",
        "default_frameworks": ["RGPD", "AI_ACT", "GOVERNANCE_ISO27001"],
        "recommended_for": "Projetos com biometria, videovigilância, IA, profiling ou dados sensíveis.",
    },
)

STUDIO_FRAMEWORKS: tuple[dict[str, str], ...] = (
    {"id": "RGPD", "name": "RGPD & Lei n.º 58/2019", "authority": "CNPD"},
    {"id": "NIS2", "name": "Diretiva (UE) 2022/2555 (NIS2)", "authority": "CNCS"},
    {"id": "DORA", "name": "Regulamento (UE) 2022/2554 (DORA)", "authority": "Banco de Portugal / ASF / CMVM"},
    {"id": "AI_ACT", "name": "Regulamento (UE) 2024/1689 (EU AI Act)", "authority": "EU AI Office / Autoridade Nacional"},
    {"id": "LABOUR_PT", "name": "Código do Trabalho & SST (PT)", "authority": "ACT / DGERT"},
    {"id": "GOVERNANCE_ISO27001", "name": "Governação, SLA & ISO/IEC 27001", "authority": "Norma Técnica"},
)

FRAMEWORK_CLAUSES: dict[str, tuple[str, str]] = {
    "RGPD": (
        "Proteção de Dados Pessoais (RGPD & Lei n.º 58/2019)",
        "As Partes comprometem-se a cumprir integralmente o Regulamento (UE) 2016/679 (RGPD) e a Lei n.º 58/2019. "
        "Caso exista tratamento de dados pessoais por conta da Primeira Outorgante, aplica-se o disposto no Artigo 28.º do RGPD, "
        "garantindo residência de dados na União Europeia/EEE, ausência de subcontratação ulterior sem autorização prévia escrita, "
        "prazo de retenção limitado à vigência legal/contratual e notificação de qualquer violação de dados em prazo não superior a 24 horas para suporte à comunicação à CNPD em 72 horas.",
    ),
    "NIS2": (
        "Cibersegurança & Cadeia de Fornecimento (NIS2 / CNCS)",
        "O prestador ou unidade responsável obriga-se a manter controlos técnicos proporcionais à Diretiva (UE) 2022/2555 (NIS2), "
        "incluindo autenticação multifator (MFA), cifragem em trânsito e em repouso, gestão contínua de vulnerabilidades, cópias de segurança testadas "
        "e alerta precoce de incidentes significativos no prazo máximo de 24 horas, seguido de notificação detalhada até 72 horas junto da autoridade competente (CNCS).",
    ),
    "DORA": (
        "Resiliência Operacional Digital & Auditoria (DORA)",
        "Para serviços críticos de TIC, ficam assegurados níveis de serviço (SLA) mensuráveis, plano de continuidade de negócio e recuperação (RTO/RPO definidos), "
        "notificação inicial de incidentes graves no prazo de 4 horas após classificação (com relatório intercalar até 72 horas), direito irrestrito de inspeção e auditoria "
        "e estratégia de saída (exit strategy) com portabilidade integral dos dados.",
    ),
    "AI_ACT": (
        "Governação de Inteligência Artificial & Supervisão Humana (EU AI Act)",
        "Qualquer sistema de Inteligência Artificial utilizado neste âmbito opera sob supervisão humana efetiva, garantindo transparência sobre a origem dos resultados, "
        "proibição de utilização dos dados corporativos para treino de modelos públicos externos e registo de logs de rastreabilidade auditáveis conforme o Regulamento (UE) 2024/1689.",
    ),
    "LABOUR_PT": (
        "Conformidade Laboral, Teletrabalho & SST (Código do Trabalho PT)",
        "Em conformidade com o Código do Trabalho português e orientações da ACT/DGERT, ficam garantidos a identificação do local habitual de teletrabalho, "
        "a disponibilização e manutenção de equipamentos de trabalho, a compensação de despesas adicionais comprovadas, condições de Segurança e Saúde no Trabalho (SST) "
        "e o rigoroso cumprimento do dever de abstenção de contacto fora do período normal de trabalho (direito ao desligamento).",
    ),
    "GOVERNANCE_ISO27001": (
        "Governação, Confidencialidade & Trilho de Auditoria (ISO/IEC 27001)",
        "Ambas as Partes asseguram dever estrito de confidencialidade e sigilo comercial, controlo de acessos segundo o princípio do menor privilégio, "
        "proprietário identificado para o processo/documento, revisão anual formal e preservação de evidências íntegras (registos datados e sumários SHA-256) para fins de auditoria.",
    ),
}

_VALID_TEMPLATE_IDS = {t["id"] for t in DOCUMENT_TEMPLATES}
_VALID_FW_IDS = {f["id"] for f in STUDIO_FRAMEWORKS}


def list_studio_catalog() -> dict[str, Any]:
    """Return available PT-PT templates and supported compliance frameworks."""
    return {
        "templates": list(DOCUMENT_TEMPLATES),
        "frameworks": list(STUDIO_FRAMEWORKS),
        "disclaimer": DISCLAIMER_DOC_INTEL,
    }


def _build_structured_draft(
    *,
    template_id: str,
    title: str,
    company_name: str,
    counterparty: str,
    objective: str,
    duration_or_value: str,
    extra_notes: str,
    frameworks: list[str],
    reference_excerpts: list[dict[str, str]],
) -> str:
    tpl = next((t for t in DOCUMENT_TEMPLATES if t["id"] == template_id), DOCUMENT_TEMPLATES[0])
    today_iso = date.today().isoformat()
    doc_title = title.strip() or tpl["title"]
    org = company_name.strip() or "Empresa Contratante (Sede na UE)"
    other = counterparty.strip() or "Contraparte / Unidade Responsável"
    goal = objective.strip() or tpl["description"]
    terms = duration_or_value.strip() or "Vigência de 12 meses, renovável apenas mediante confirmação expressa com pré-aviso de 60 dias."

    lines: list[str] = [
        f"# {doc_title}",
        "",
        f"- **Modelo de Referência:** {tpl['title']}",
        f"- **Data de Emissão:** {today_iso}",
        f"- **Entidade Emitente / Primeira Outorgante:** {org}",
    ]
    if template_id in ("contrato_prestacao_servicos_pt", "acordo_dpa_rgpd", "contrato_teletrabalho_pt"):
        lines.append(f"- **Contraparte / Segunda Outorgante:** {other}")
    else:
        lines.append(f"- **Proprietário / Âmbito Aplicável:** {other}")
    fw_names = {f["id"]: f["name"] for f in STUDIO_FRAMEWORKS}
    fw_display = ", ".join(fw_names.get(fw, fw) for fw in frameworks) if frameworks else "Governação Geral PT/UE"
    lines.extend([
        f"- **Enquadramentos de Compliance Selecionados:** {fw_display}",
        "",
        "> *Rascunho assistido pelo AegisBox Document Studio. Recomenda-se revisão final jurídica ou de compliance antes de assinatura ou aprovação.*",
        "",
    ])

    if template_id in ("contrato_prestacao_servicos_pt", "acordo_dpa_rgpd", "contrato_teletrabalho_pt"):
        lines.extend([
            "## Cláusula 1.ª — Objeto e Âmbito",
            f"O presente instrumento tem por objeto: {goal}",
            "",
            "## Cláusula 2.ª — Vigência, Condições Financeiras e Pré-Aviso",
            f"{terms} Qualquer alteração de âmbito ou preço requer adenda escrita assinada por ambas as Partes.",
            "",
            "## Cláusula 3.ª — Obrigações de Execução e Níveis de Serviço (SLA)",
            "A execução decorrerá segundo padrões profissionais reconhecidos, com nomeação de pontos de contacto operacionais, "
            "registo de entregáveis e metas de disponibilidade e resposta mensais acordadas entre as Partes.",
            "",
        ])
    elif template_id == "checklist_aipd_cnpd":
        lines.extend([
            "## 1. Descrição Sistemática das Operações de Tratamento",
            f"- **Finalidade e Contexto:** {goal}",
            f"- **Horizonte / Parâmetros:** {terms}",
            "- **Categorias de Dados e Titulares:** Identificar explicitamente os dados tratados e confirmar o princípio da minimização (RGPD Art. 5.º).",
            "",
            "## 2. Necessidade, Proporcionalidade e Direitos dos Titulares",
            "- Base de licitude aplicável (Art. 6.º e, se aplicável, Art. 9.º do RGPD).",
            "- Mecanismos claros de informação transparente, acesso, retificação, apagamento e oposição.",
            "",
        ])
    else:
        lines.extend([
            "## 1. Objetivo, Âmbito e Responsabilidades",
            f"**Objetivo:** {goal}",
            "",
            f"**Aplicação e Revisão:** {terms} O proprietário documental garante revisão anual obrigatória e formação das equipas abrangidas.",
            "",
            "## 2. Regras Operacionais e Controlos Obrigatórios",
            "- Aplicar princípio do menor privilégio no acesso a sistemas, documentos e dados corporativos.",
            "- Registar todas as ações críticas e aprovações em trilho de auditoria protegido e datado.",
            "- Executar verificações periódicas e manter evidências verificáveis para auditoria interna ou regulatória.",
            "",
        ])

    is_contract_tpl = template_id in ("contrato_prestacao_servicos_pt", "acordo_dpa_rgpd", "contrato_teletrabalho_pt")
    clause_num = 4 if is_contract_tpl else 3
    for fw_id in frameworks:
        if fw_id in FRAMEWORK_CLAUSES:
            heading, body = FRAMEWORK_CLAUSES[fw_id]
            prefix = f"Cláusula {clause_num}.ª" if is_contract_tpl else f"{clause_num}."
            lines.extend([
                f"## {prefix} — {heading}",
                body,
                "",
            ])
            clause_num += 1

    if template_id in ("contrato_prestacao_servicos_pt", "acordo_dpa_rgpd", "contrato_teletrabalho_pt"):
        lines.extend([
            f"## Cláusula {clause_num}.ª — Responsabilidade, Cessação e Foro Competente",
            "1. Salvo dolo, culpa grave ou obrigação legal inderrogável, a responsabilidade contratual agregada encontra-se limitada ao valor anual do contrato.",
            "2. O contrato pode ser resolvido por incumprimento grave não sanado no prazo de 15 dias úteis após interpelação escrita.",
            "3. O presente contrato rege-se pela lei portuguesa, sendo competente o foro da comarca da sede da Primeira Outorgante, com renúncia expressa a qualquer outro.",
            "",
        ])

    if extra_notes.strip():
        lines.extend([
            "## Notas Específicas & Requisitos Adicionais",
            extra_notes.strip(),
            "",
        ])

    if reference_excerpts:
        ref_lines = []
        for ref in reference_excerpts:
            pg_lbl = f", pág. {ref['page']}" if ref.get("page") is not None else ""
            ref_lines.append(f"- **{ref['name']}** ({ref['scope']}{pg_lbl}): {ref['excerpt']}")
        lines.extend([
            "## Base de Referência Consultada no AegisBox",
            *ref_lines,
            "",
        ])

    return "\n".join(lines).strip() + "\n"


_REF_STOPWORDS = frozenset({
    "para", "como", "sobre", "entre", "onde", "qual", "quais", "pela", "pelo", "pelas", "pelos",
    "esta", "este", "esse", "essa", "isso", "mais", "menos", "pode", "devem", "deve", "sera",
    "será", "sido", "quando", "apos", "após", "antes", "tudo", "todo", "toda", "todos", "todas",
    "com", "sem", "por", "uma", "umas", "uns", "dos", "das", "nos", "nas", "que", "seu", "sua",
    "the", "and", "for", "with", "from", "that", "this", "into", "under", "shall", "will",
})


def _norm_tokens(text: str) -> set[str]:
    low = unicodedata.normalize("NFKD", text or "").encode("ascii", "ignore").decode("ascii").lower()
    return {t for t in re.findall(r"[a-z0-9]{4,}", low) if t not in _REF_STOPWORDS}


def extract_relevant_reference_excerpts(
    reference_docs: list[dict[str, Any]] | None,
    query_text: str,
    *,
    max_docs: int = 4,
    max_pages_per_doc: int = 20,
    max_chars_per_doc: int = 1200,
) -> list[dict[str, Any]]:
    """Extract highest-relevance clauses/paragraphs from up to 4 reference docs across up to 20 pages."""
    q_tokens = _norm_tokens(query_text)
    results: list[dict[str, Any]] = []
    for ref in (reference_docs or [])[:max_docs]:
        path = ref.get("path")
        ext = ref.get("extension") or ".txt"
        if not path:
            continue
        try:
            pages = load_document_pages(Path(path), ext)[:max_pages_per_doc]
        except Exception:
            continue
        candidates: list[tuple[float, int, str, int | None]] = []
        order = 0
        for page_num, page_text in pages:
            blocks = re.split(r"\n\s*\n+", (page_text or "").strip())
            for blk in blocks:
                cleaned = re.sub(r"\s+", " ", blk).strip()
                if len(cleaned) < 25:
                    continue
                order += 1
                p_tokens = _norm_tokens(cleaned)
                overlap = len(q_tokens & p_tokens) if q_tokens else 0
                has_clause_cue = 1.0 if re.search(r"(?:cl[áa]usula|art(?:igo|\.)|rgpd|nis2|dora|prazo|responsabilidade|confidencialidade|foro|sla|€|eur)", cleaned, re.IGNORECASE) else 0.0
                score = overlap * 3.0 + has_clause_cue * 0.5 - (order * 0.01)
                pg = int(page_num) + 1 if ext.lower() == ".pdf" and isinstance(page_num, int) and page_num >= 0 else None
                candidates.append((score, order, cleaned, pg))
        if not candidates:
            continue
        candidates.sort(key=lambda x: (-x[0], x[1]))
        chosen: list[tuple[int, str, int | None]] = []
        used = 0
        for _, ord_idx, txt, pg in candidates:
            remaining = max_chars_per_doc - used
            if remaining < 80:
                break
            piece = txt[:remaining]
            chosen.append((ord_idx, piece, pg))
            used += len(piece) + 5
        chosen.sort(key=lambda x: x[0])
        merged = " [...] ".join(t for _, t, _ in chosen)
        first_page = next((pg for _, _, pg in chosen if pg is not None), None)
        results.append({
            "name": str(ref.get("name") or "Documento"),
            "scope": str(ref.get("scope") or "corporate"),
            "page": first_page,
            "excerpt": merged,
        })
    return results


async def generate_document_draft(
    *,
    template_id: str,
    title: str = "",
    company_name: str = "",
    counterparty: str = "",
    objective: str = "",
    duration_or_value: str = "",
    extra_notes: str = "",
    frameworks: list[str] | None = None,
    reference_docs: list[dict[str, Any]] | None = None,
    use_ai: bool = False,
    ollama_url: str = "",
    chat_model: str = "",
    http_client: Any | None = None,
) -> dict[str, Any]:
    """Generate a compliant PT-PT draft with relevant reference excerpts and optional local Ollama enhancement."""
    eff_tpl_id = template_id if template_id in _VALID_TEMPLATE_IDS else DOCUMENT_TEMPLATES[0]["id"]
    tpl_meta = next(t for t in DOCUMENT_TEMPLATES if t["id"] == eff_tpl_id)
    eff_frameworks = [fw for fw in (frameworks if frameworks is not None else tpl_meta["default_frameworks"]) if fw in _VALID_FW_IDS]
    if not eff_frameworks:
        eff_frameworks = list(tpl_meta["default_frameworks"])

    query_text = " ".join([
        tpl_meta["title"],
        title,
        company_name,
        counterparty,
        objective,
        duration_or_value,
        extra_notes,
        " ".join(eff_frameworks),
    ])
    excerpts = extract_relevant_reference_excerpts(reference_docs, query_text, max_chars_per_doc=1200)

    structured = _build_structured_draft(
        template_id=eff_tpl_id,
        title=title,
        company_name=company_name,
        counterparty=counterparty,
        objective=objective,
        duration_or_value=duration_or_value,
        extra_notes=extra_notes,
        frameworks=eff_frameworks,
        reference_excerpts=excerpts,
    )

    ai_refined = False
    content = structured
    if use_ai and http_client is not None and ollama_url and chat_model:
        ref_context = ""
        if excerpts:
            ctx_items = []
            for r in excerpts:
                pg_lbl = f", pág. {r['page']}" if r.get("page") is not None else ""
                ctx_items.append(f"- [{r['name']}{pg_lbl}]: {r['excerpt']}")
            ref_context = "\n\nEXCERTOS RELEVANTES DA BIBLIOTECA DO CLIENTE (para alinhamento terminológico e factual):\n" + "\n".join(ctx_items)
        system = (
            "És um especialista jurídico e de compliance corporativo em Portugal e na União Europeia (PT-PT). "
            "Melhora a clareza jurídica, precisão e completude do rascunho fornecido em Markdown PT-PT, mantendo TODAS "
            "as cláusulas obrigatórias dos enquadramentos selecionados, prazos, foro português e o aviso final. "
            "Não inventes leis revogadas (nunca cites Lei 67/98)."
        )
        try:
            resp = await http_client.post(
                f"{ollama_url.rstrip('/')}/api/chat",
                json={
                    "model": chat_model,
                    "stream": False,
                    "messages": [
                        {"role": "system", "content": system},
                        {"role": "user", "content": f"Aperfeiçoa este rascunho:{ref_context}\n\n{structured}"},
                    ],
                    "options": {"num_ctx": 4096, "num_predict": 1200, "temperature": 0.2},
                },
                timeout=120.0,
            )
            if resp.status_code == 200:
                ai_text = ((resp.json() or {}).get("message") or {}).get("content") or ""
                if isinstance(ai_text, str) and len(ai_text.strip()) > 200:
                    content = ai_text.strip() + "\n"
                    ai_refined = True
        except Exception:
            content = structured

    final_title = title.strip() or tpl_meta["title"]
    safe_slug = re.sub(r"[^A-Za-z0-9._-]+", "_", final_title).strip("_")[:64] or eff_tpl_id
    return {
        "template_id": eff_tpl_id,
        "title": final_title,
        "suggested_filename": f"{safe_slug}.md",
        "suggested_docx_filename": f"{safe_slug}.docx",
        "frameworks": eff_frameworks,
        "ai_refined": ai_refined,
        "reference_count": len(excerpts),
        "content": content,
        "disclaimer": DISCLAIMER_DOC_INTEL,
    }


def _add_inline_markdown_runs(paragraph: Any, text: str) -> None:
    parts = re.split(r"(\*\*[^*]+\*\*|`[^`]+`)", text)
    for part in parts:
        if not part:
            continue
        if part.startswith("**") and part.endswith("**") and len(part) > 4:
            run = paragraph.add_run(part[2:-2])
            run.bold = True
        elif part.startswith("`") and part.endswith("`") and len(part) > 2:
            run = paragraph.add_run(part[1:-1])
            run.font.name = "Consolas"
            run.font.size = Pt(9.5)
        else:
            paragraph.add_run(part)


def _shade_cell(cell: Any, fill_hex: str) -> None:
    tc_pr = cell._tc.get_or_add_tcPr()
    shd = parse_xml(f'<w:shd {nsdecls("w")} w:fill="{fill_hex}"/>')
    tc_pr.append(shd)


def _parse_gfm_row(line: str) -> list[str]:
    stripped = line.strip()
    if stripped.startswith("|"):
        stripped = stripped[1:]
    if stripped.endswith("|"):
        stripped = stripped[:-1]
    return [c.strip() for c in stripped.split("|")]


def _is_gfm_separator(line: str) -> bool:
    stripped = line.strip()
    if "|" not in stripped:
        return False
    cells = _parse_gfm_row(stripped)
    return bool(cells) and all(bool(re.fullmatch(r":?-{3,}:?", c.replace(" ", ""))) for c in cells)


def _row_fill_for_cells(cells: list[str], row_idx: int) -> str:
    joined = " ".join(cells).lower()
    if any(tok in joined for tok in ("crítico", "critico", "requer_acao", "risco_elevado", "high")):
        return "FEF2F2"
    if any(tok in joined for tok in ("médio", "medio", "atenção", "atencao", "requer revisão", "medium")):
        return "FFFBEB"
    if any(tok in joined for tok in ("conforme", "baixo", "low")):
        return "ECFDF5"
    return "F8FAFC" if row_idx % 2 == 1 else "FFFFFF"


def _append_docx_table(doc: Any, table_lines: list[str]) -> None:
    if len(table_lines) < 2:
        return
    headers = _parse_gfm_row(table_lines[0])
    body_start = 2 if _is_gfm_separator(table_lines[1]) else 1
    body_rows = [_parse_gfm_row(r) for r in table_lines[body_start:] if r.strip()]
    col_count = max([len(headers)] + [len(r) for r in body_rows])
    if col_count == 0:
        return

    table = doc.add_table(rows=1 + len(body_rows), cols=col_count)
    table.style = "Table Grid"
    for c_idx in range(col_count):
        cell = table.rows[0].cells[c_idx]
        _shade_cell(cell, "0B1736")
        p = cell.paragraphs[0]
        r = p.add_run(headers[c_idx] if c_idx < len(headers) else "")
        r.bold = True
        r.font.size = Pt(9.5)
        r.font.color.rgb = RGBColor(255, 255, 255)

    for r_idx, row_vals in enumerate(body_rows):
        fill_hex = _row_fill_for_cells(row_vals, r_idx)
        row_obj = table.rows[r_idx + 1]
        for c_idx in range(col_count):
            cell = row_obj.cells[c_idx]
            _shade_cell(cell, fill_hex)
            p = cell.paragraphs[0]
            txt = row_vals[c_idx] if c_idx < len(row_vals) else ""
            _add_inline_markdown_runs(p, txt)
            for run in p.runs:
                run.font.size = Pt(9)
    doc.add_paragraph()


def markdown_to_docx_bytes(title: str, markdown_text: str, *, subtitle: str = "") -> bytes:
    """Render clean PT-PT Markdown (including GFM tables) into an enterprise-formatted Microsoft Word (.docx) binary."""
    doc = Document()
    for sec in doc.sections:
        sec.top_margin = Inches(0.85)
        sec.bottom_margin = Inches(0.85)
        sec.left_margin = Inches(0.9)
        sec.right_margin = Inches(0.9)
        hdr = sec.header.paragraphs[0]
        hdr_run = hdr.add_run("AegisBox Europe · IA Privada & Soberania UE")
        hdr_run.font.size = Pt(8.5)
        hdr_run.font.color.rgb = RGBColor(100, 116, 139)
        ftr = sec.footer.paragraphs[0]
        ftr_run = ftr.add_run("Documento assistido por IA soberana local — recomenda-se revisão humana final antes de aprovação.")
        ftr_run.font.size = Pt(8)
        ftr_run.font.color.rgb = RGBColor(100, 116, 139)

    normal = doc.styles["Normal"]
    normal.font.name = "Calibri"
    normal.font.size = Pt(10.5)

    h0 = doc.add_heading(title.strip() or "Documento AegisBox", level=0)
    if subtitle:
        sub_p = doc.add_paragraph()
        sub_r = sub_p.add_run(subtitle)
        sub_r.font.size = Pt(9.5)
        sub_r.font.color.rgb = RGBColor(71, 85, 105)
    elif not h0.text:
        pass

    lines = (markdown_text or "").splitlines()
    first_h1_skipped = False
    idx = 0
    while idx < len(lines):
        line = lines[idx].rstrip()
        if not line.strip():
            idx += 1
            continue
        if line.lstrip().startswith("|") and idx + 1 < len(lines) and _is_gfm_separator(lines[idx + 1]):
            table_block = [line]
            idx += 1
            while idx < len(lines) and lines[idx].lstrip().startswith("|"):
                table_block.append(lines[idx].rstrip())
                idx += 1
            _append_docx_table(doc, table_block)
            continue
        if line.startswith("# "):
            # Avoid duplicating the top document title if Markdown already opens with the same H1
            if not first_h1_skipped and line[2:].strip().lower() == (title or "").strip().lower():
                first_h1_skipped = True
                idx += 1
                continue
            first_h1_skipped = True
            doc.add_heading(line[2:].strip(), level=1)
        elif line.startswith("## "):
            doc.add_heading(line[3:].strip(), level=2)
        elif line.startswith("### "):
            doc.add_heading(line[4:].strip(), level=3)
        elif line.startswith("> "):
            p = doc.add_paragraph()
            p.paragraph_format.left_indent = Inches(0.25)
            r = p.add_run(line[2:].strip().strip("*"))
            r.italic = True
            r.font.size = Pt(9.5)
            r.font.color.rgb = RGBColor(71, 85, 105)
        elif line.lstrip().startswith(("- ", "* ")):
            item_txt = line.lstrip()[2:].strip()
            p = doc.add_paragraph(style="List Bullet")
            _add_inline_markdown_runs(p, item_txt)
        elif re.match(r"^\s*[0-9]+\.\s+", line):
            item_txt = re.sub(r"^\s*[0-9]+\.\s+", "", line).strip()
            p = doc.add_paragraph(style="List Number")
            _add_inline_markdown_runs(p, item_txt)
        else:
            p = doc.add_paragraph()
            _add_inline_markdown_runs(p, line.strip())
        idx += 1

    buf = BytesIO()
    doc.save(buf)
    return buf.getvalue()


# ---------------------------------------------------------------------------
# Pure-Python PDF 1.4 Export (WinAnsiEncoding / PT-PT diacritics + tables)
# ---------------------------------------------------------------------------

_PDF_CHAR_MAP = {
    "\u2014": "-",
    "\u2013": "-",
    "\u2018": "'",
    "\u2019": "'",
    "\u201c": '"',
    "\u201d": '"',
    "\u2022": "-",
    "\u2026": "...",
    "\u2192": "->",
    "\u2194": "<->",
    "\u2264": "<=",
    "\u2265": ">=",
    "\u00a0": " ",
}


def _pdf_escape_winansi(text: str) -> bytes:
    cleaned = []
    for ch in text or "":
        if ch in _PDF_CHAR_MAP:
            cleaned.append(_PDF_CHAR_MAP[ch])
        elif ord(ch) < 32 and ch not in ("\t",):
            continue
        else:
            cleaned.append(ch)
    raw = "".join(cleaned).encode("cp1252", errors="replace")
    out = bytearray()
    for b in raw:
        if b in (0x28, 0x29, 0x5C):  # ( ) \
            out.append(0x5C)
            out.append(b)
        else:
            out.append(b)
    return bytes(out)


def _strip_md_inline(text: str) -> str:
    s = re.sub(r"\*\*([^*]+)\*\*", r"\1", text or "")
    s = re.sub(r"`([^`]+)`", r"\1", s)
    s = re.sub(r"\*([^*]+)\*", r"\1", s)
    return s.strip()


def _wrap_pdf_line(text: str, max_chars: int) -> list[str]:
    words = text.split()
    if not words:
        return [""]
    lines: list[str] = []
    cur = words[0]
    for w in words[1:]:
        if len(cur) + 1 + len(w) <= max_chars:
            cur += " " + w
        else:
            lines.append(cur)
            cur = w
    lines.append(cur)
    result: list[str] = []
    for ln in lines:
        while len(ln) > max_chars:
            result.append(ln[:max_chars])
            ln = ln[max_chars:]
        result.append(ln)
    return result


def markdown_to_pdf_bytes(title: str, markdown_text: str, *, subtitle: str = "") -> bytes:
    """Generate a valid, searchable A4 PDF 1.4 document with PT-PT WinAnsiEncoding (no extra dependencies)."""
    page_w, page_h = 595, 842
    margin_x = 50
    top_y = 780
    bottom_y = 58
    content_w = page_w - 2 * margin_x

    pages_ops: list[list[bytes]] = []
    cur_ops: list[bytes] = []
    y = top_y

    def start_page() -> None:
        nonlocal cur_ops, y
        if cur_ops:
            pages_ops.append(cur_ops)
        cur_ops = []
        hdr = _pdf_escape_winansi("AegisBox Europe - IA Privada & Soberania UE")
        cur_ops.append(b"0.39 0.45 0.55 rg BT /F1 8 Tf 50 812 Td (" + hdr + b") Tj ET 0 g")
        cur_ops.append(b"0.80 0.84 0.88 RG 0.6 w 50 804 m 545 804 l S 0 G")
        y = top_y

    def ensure_space(needed: float) -> None:
        if y - needed < bottom_y:
            start_page()

    def draw_line(font: str, size: float, text: str, *, x: float = margin_x, leading: float = 0, rgb: tuple[float, float, float] = (0.08, 0.12, 0.20)) -> None:
        nonlocal y
        step = leading if leading > 0 else size * 1.4
        ensure_space(step)
        esc = _pdf_escape_winansi(text)
        r, g, b = rgb
        cur_ops.append(f"{r:.2f} {g:.2f} {b:.2f} rg BT /{font} {size:.1f} Tf {x:.1f} {y:.1f} Td (".encode("ascii") + esc + b") Tj ET 0 g")
        y -= step

    start_page()

    clean_title = _strip_md_inline(title.strip() or "Documento AegisBox")
    for ln in _wrap_pdf_line(clean_title, 48):
        draw_line("F2", 16.0, ln, leading=21.0, rgb=(0.04, 0.09, 0.21))
    if subtitle.strip():
        for ln in _wrap_pdf_line(_strip_md_inline(subtitle), 88):
            draw_line("F1", 9.0, ln, leading=13.0, rgb=(0.28, 0.33, 0.41))
    cur_ops.append(f"0.04 0.09 0.21 RG 1.2 w {margin_x} {y - 2:.1f} m {page_w - margin_x} {y - 2:.1f} l S 0 G".encode("ascii"))
    y -= 16

    lines = (markdown_text or "").splitlines()
    first_h1_skipped = False
    idx = 0
    while idx < len(lines):
        raw = lines[idx].rstrip()
        if not raw.strip():
            y -= 6
            idx += 1
            continue
        if raw.lstrip().startswith("|") and idx + 1 < len(lines) and _is_gfm_separator(lines[idx + 1]):
            table_block = [raw]
            idx += 1
            while idx < len(lines) and lines[idx].lstrip().startswith("|"):
                table_block.append(lines[idx].rstrip())
                idx += 1
            headers = _parse_gfm_row(table_block[0])
            body_rows = [_parse_gfm_row(r) for r in table_block[2:] if r.strip()]
            cols = max([len(headers)] + [len(r) for r in body_rows]) if headers else 0
            if cols > 0:
                col_chars = max(10, int(92 / cols))
                hdr_line = " | ".join(_strip_md_inline(h)[:col_chars] for h in headers)
                draw_line("F3", 7.8, hdr_line, leading=11.5, rgb=(0.04, 0.09, 0.21))
                cur_ops.append(f"0.60 0.65 0.72 RG 0.5 w {margin_x} {y + 6:.1f} m {margin_x + content_w} {y + 6:.1f} l S 0 G".encode("ascii"))
                for r_vals in body_rows:
                    row_line = " | ".join(_strip_md_inline(r_vals[c] if c < len(r_vals) else "")[:col_chars] for c in range(cols))
                    for wln in _wrap_pdf_line(row_line, 96):
                        draw_line("F3", 7.5, wln, leading=10.8, rgb=(0.15, 0.20, 0.28))
                y -= 6
            continue
        if raw.startswith("# "):
            h_txt = _strip_md_inline(raw[2:])
            if not first_h1_skipped and h_txt.lower() == clean_title.lower():
                first_h1_skipped = True
                idx += 1
                continue
            first_h1_skipped = True
            y -= 6
            for ln in _wrap_pdf_line(h_txt, 58):
                draw_line("F2", 13.0, ln, leading=17.5, rgb=(0.04, 0.09, 0.21))
            y -= 3
        elif raw.startswith("## "):
            y -= 5
            for ln in _wrap_pdf_line(_strip_md_inline(raw[3:]), 68):
                draw_line("F2", 11.2, ln, leading=15.0, rgb=(0.07, 0.16, 0.34))
            y -= 2
        elif raw.startswith("### "):
            y -= 3
            for ln in _wrap_pdf_line(_strip_md_inline(raw[4:]), 76):
                draw_line("F2", 10.0, ln, leading=13.5, rgb=(0.12, 0.22, 0.40))
        elif raw.startswith("> "):
            quote_txt = _strip_md_inline(raw[2:])
            for ln in _wrap_pdf_line(quote_txt, 82):
                draw_line("F1", 8.8, ln, x=margin_x + 12, leading=12.5, rgb=(0.32, 0.38, 0.46))
        elif raw.lstrip().startswith(("- ", "* ")):
            item = _strip_md_inline(raw.lstrip()[2:])
            for li, ln in enumerate(_wrap_pdf_line(item, 84)):
                prefix = "- " if li == 0 else "  "
                draw_line("F1", 9.6, prefix + ln, x=margin_x + 8, leading=13.5)
        elif re.match(r"^\s*[0-9]+\.\s+", raw):
            m = re.match(r"^\s*([0-9]+\.)\s+(.*)$", raw)
            num_lbl, item_txt = m.group(1), _strip_md_inline(m.group(2))
            for li, ln in enumerate(_wrap_pdf_line(item_txt, 82)):
                prefix = f"{num_lbl} " if li == 0 else "   "
                draw_line("F1", 9.6, prefix + ln, x=margin_x + 8, leading=13.5)
        else:
            for ln in _wrap_pdf_line(_strip_md_inline(raw), 88):
                draw_line("F1", 9.6, ln, leading=13.6)
        idx += 1

    if cur_ops:
        pages_ops.append(cur_ops)

    total_pages = len(pages_ops)
    for p_idx, ops in enumerate(pages_ops, 1):
        ops.append(b"0.80 0.84 0.88 RG 0.5 w 50 44 m 545 44 l S 0 G")
        ftr = _pdf_escape_winansi(
            f"Documento assistido por IA soberana local - recomenda-se revisao humana.   Pagina {p_idx}/{total_pages}"
        )
        ops.append(b"0.42 0.47 0.55 rg BT /F1 7.5 Tf 50 32 Td (" + ftr + b") Tj ET 0 g")

    objects: list[bytes] = []

    def add_obj(body: bytes) -> int:
        objects.append(body)
        return len(objects)

    catalog_id = add_obj(b"")  # placeholder
    pages_id = add_obj(b"")    # placeholder
    f1_id = add_obj(b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica /Encoding /WinAnsiEncoding >>")
    f2_id = add_obj(b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica-Bold /Encoding /WinAnsiEncoding >>")
    f3_id = add_obj(b"<< /Type /Font /Subtype /Type1 /BaseFont /Courier /Encoding /WinAnsiEncoding >>")

    page_ids: list[int] = []
    for ops in pages_ops:
        stream = b"\n".join(ops) + b"\n"
        c_id = add_obj(f"<< /Length {len(stream)} >>\nstream\n".encode("ascii") + stream + b"endstream")
        p_id = add_obj(
            (
                f"<< /Type /Page /Parent {pages_id} 0 R /MediaBox [0 0 {page_w} {page_h}] "
                f"/Resources << /Font << /F1 {f1_id} 0 R /F2 {f2_id} 0 R /F3 {f3_id} 0 R >> >> "
                f"/Contents {c_id} 0 R >>"
            ).encode("ascii")
        )
        page_ids.append(p_id)

    kids = " ".join(f"{pid} 0 R" for pid in page_ids)
    objects[pages_id - 1] = f"<< /Type /Pages /Kids [{kids}] /Count {len(page_ids)} >>".encode("ascii")
    objects[catalog_id - 1] = f"<< /Type /Catalog /Pages {pages_id} 0 R >>".encode("ascii")

    pdf = bytearray(b"%PDF-1.4\n%\xe2\xe3\xcf\xd3\n")
    offsets: list[int] = [0]
    for obj_num, body in enumerate(objects, 1):
        offsets.append(len(pdf))
        pdf.extend(f"{obj_num} 0 obj\n".encode("ascii"))
        pdf.extend(body)
        pdf.extend(b"\nendobj\n")

    xref_pos = len(pdf)
    pdf.extend(f"xref\n0 {len(objects) + 1}\n".encode("ascii"))
    pdf.extend(b"0000000000 65535 f \n")
    for off in offsets[1:]:
        pdf.extend(f"{off:010d} 00000 n \n".encode("ascii"))
    pdf.extend(
        f"trailer\n<< /Size {len(objects) + 1} /Root {catalog_id} 0 R >>\nstartxref\n{xref_pos}\n%%EOF\n".encode("ascii")
    )
    return bytes(pdf)


# ---------------------------------------------------------------------------
# Genuine OOXML Tracked Changes (w:del / w:ins) Redline .DOCX Builders
# ---------------------------------------------------------------------------

def _enable_word_track_revisions(doc: Any) -> None:
    settings_el = doc.settings.element
    if settings_el.find(qn("w:trackRevisions")) is None:
        settings_el.append(OxmlElement("w:trackRevisions"))


def _xml_space_preserve(el: Any, text: str) -> None:
    el.set("{http://www.w3.org/XML/1998/namespace}space", "preserve")
    el.text = text


def _append_tracked_change(paragraph: Any, tag: str, text: str, rev_id: int, author: str, iso_date: str, *, color_hex: str | None = None) -> None:
    wrapper = OxmlElement(f"w:{tag}")
    wrapper.set(qn("w:id"), str(rev_id))
    wrapper.set(qn("w:author"), author)
    wrapper.set(qn("w:date"), iso_date)
    r_el = OxmlElement("w:r")
    rpr = OxmlElement("w:rPr")
    rfonts = OxmlElement("w:rFonts")
    rfonts.set(qn("w:ascii"), "Calibri")
    rfonts.set(qn("w:hAnsi"), "Calibri")
    rpr.append(rfonts)
    sz = OxmlElement("w:sz")
    sz.set(qn("w:val"), "20")
    rpr.append(sz)
    if color_hex:
        col = OxmlElement("w:color")
        col.set(qn("w:val"), color_hex)
        rpr.append(col)
    if tag == "del":
        rpr.append(OxmlElement("w:strike"))
    elif tag == "ins":
        u_el = OxmlElement("w:u")
        u_el.set(qn("w:val"), "single")
        rpr.append(u_el)
    r_el.append(rpr)
    t_el = OxmlElement("w:delText" if tag == "del" else "w:t")
    _xml_space_preserve(t_el, text)
    r_el.append(t_el)
    wrapper.append(r_el)
    paragraph._p.append(wrapper)


def _append_inline_word_diff(paragraph: Any, left_text: str, right_text: str, rev_counter: list[int], author: str, iso_date: str) -> None:
    left_tokens = re.findall(r"\S+|\s+", left_text or "")
    right_tokens = re.findall(r"\S+|\s+", right_text or "")
    matcher = difflib.SequenceMatcher(None, left_tokens, right_tokens)
    for op, i1, i2, j1, j2 in matcher.get_opcodes():
        if op == "equal":
            paragraph.add_run("".join(left_tokens[i1:i2]))
        elif op in ("delete", "replace"):
            deleted = "".join(left_tokens[i1:i2])
            if deleted:
                rev_counter[0] += 1
                _append_tracked_change(paragraph, "del", deleted, rev_counter[0], author, iso_date, color_hex="B91C1C")
            if op == "replace":
                inserted = "".join(right_tokens[j1:j2])
                if inserted:
                    rev_counter[0] += 1
                    _append_tracked_change(paragraph, "ins", inserted, rev_counter[0], author, iso_date, color_hex="047857")
        elif op == "insert":
            inserted = "".join(right_tokens[j1:j2])
            if inserted:
                rev_counter[0] += 1
                _append_tracked_change(paragraph, "ins", inserted, rev_counter[0], author, iso_date, color_hex="047857")


def build_redline_docx_bytes(
    title: str,
    left_name: str,
    right_name: str,
    clause_diffs: list[dict[str, Any]],
    *,
    subtitle: str = "",
    author: str = "AegisBox Review",
) -> bytes:
    """Create a Microsoft Word .docx with genuine OOXML Tracked Changes (w:del / w:ins) from clause diffs."""
    doc = Document()
    _enable_word_track_revisions(doc)
    iso_date = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    rev_counter = [0]

    for sec in doc.sections:
        sec.top_margin = Inches(0.8)
        sec.bottom_margin = Inches(0.8)
        sec.left_margin = Inches(0.85)
        sec.right_margin = Inches(0.85)
        hdr = sec.header.paragraphs[0]
        hdr_run = hdr.add_run("AegisBox Europe · Redline com Alterações Registadas (Word Track Changes)")
        hdr_run.font.size = Pt(8.5)
        hdr_run.font.color.rgb = RGBColor(100, 116, 139)

    doc.styles["Normal"].font.name = "Calibri"
    doc.styles["Normal"].font.size = Pt(10)
    doc.add_heading(title.strip() or "Comparação Redline", level=0)
    meta = subtitle or f"Documento Base: {left_name}  →  Nova Versão: {right_name}"
    mp = doc.add_paragraph()
    mr = mp.add_run(meta)
    mr.font.size = Pt(9.5)
    mr.font.color.rgb = RGBColor(71, 85, 105)

    note = doc.add_paragraph()
    nr = note.add_run("Abra em Microsoft Word / LibreOffice Writer (separador Rever) para Aceitar ou Rejeitar cada alteração individualmente.")
    nr.italic = True
    nr.font.size = Pt(9)
    nr.font.color.rgb = RGBColor(71, 85, 105)

    for item in clause_diffs:
        dtype = item.get("type")
        l_txt = str(item.get("left_text") or "")
        r_txt = str(item.get("right_text") or "")
        p = doc.add_paragraph()
        if dtype == "equal":
            p.add_run(l_txt)
        elif dtype == "removed":
            rev_counter[0] += 1
            _append_tracked_change(p, "del", l_txt, rev_counter[0], author, iso_date, color_hex="B91C1C")
        elif dtype == "added":
            rev_counter[0] += 1
            _append_tracked_change(p, "ins", r_txt, rev_counter[0], author, iso_date, color_hex="047857")
        else:
            _append_inline_word_diff(p, l_txt, r_txt, rev_counter, author, iso_date)

    buf = BytesIO()
    doc.save(buf)
    return buf.getvalue()


def build_validation_redline_docx_bytes(
    title: str,
    document_name: str,
    findings: list[dict[str, Any]],
    compliance: dict[str, Any],
    reference_links: list[dict[str, Any]] | None = None,
    *,
    author: str = "AegisBox Compliance Review",
) -> bytes:
    """Create a validation report .docx with real OOXML Tracked Changes (w:del/w:ins) per actionable finding."""
    doc = Document()
    _enable_word_track_revisions(doc)
    iso_date = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    rev_counter = [0]

    for sec in doc.sections:
        sec.top_margin = Inches(0.8)
        sec.bottom_margin = Inches(0.8)
        sec.left_margin = Inches(0.85)
        sec.right_margin = Inches(0.85)
        hdr = sec.header.paragraphs[0]
        hdr_run = hdr.add_run("AegisBox Europe · Parecer Redline de Conformidade PT/UE")
        hdr_run.font.size = Pt(8.5)
        hdr_run.font.color.rgb = RGBColor(100, 116, 139)

    doc.styles["Normal"].font.name = "Calibri"
    doc.styles["Normal"].font.size = Pt(10)
    doc.add_heading(title.strip() or f"Parecer Redline — {document_name}", level=0)
    sp = doc.add_paragraph()
    sr = sp.add_run(
        f"Documento: {document_name} · Veredito: {compliance.get('verdict_label', '')} · Score: {compliance.get('score', 0)}/100"
    )
    sr.font.size = Pt(9.5)
    sr.font.color.rgb = RGBColor(71, 85, 105)

    doc.add_heading("Alterações Propostas (Alterações Registadas / Track Changes)", level=1)
    if not findings:
        doc.add_paragraph("Nenhum achado crítico ou de melhoria identificado pelas regras determinísticas atuais.")
    for idx, f in enumerate(findings, 1):
        sev = str(f.get("severity") or "MEDIUM")
        heading_txt = f"{idx}. [{sev}] {f.get('title') or f.get('category') or 'Achado'}"
        doc.add_heading(heading_txt, level=2)
        if f.get("explanation"):
            ep = doc.add_paragraph()
            er = ep.add_run(str(f["explanation"]))
            er.font.size = Pt(9.5)
        orig = str(f.get("original_text") or "").strip()
        prop = str(f.get("proposed_change") or "").strip()
        rp = doc.add_paragraph()
        rp.add_run("Proposta redline: ").bold = True
        if orig:
            rev_counter[0] += 1
            _append_tracked_change(rp, "del", orig, rev_counter[0], author, iso_date, color_hex="B91C1C")
            rp.add_run(" ")
        if prop:
            rev_counter[0] += 1
            _append_tracked_change(rp, "ins", prop, rev_counter[0], author, iso_date, color_hex="047857")
        elif not orig:
            rp.add_run("Rever manualmente com base no enquadramento aplicável.")

    if reference_links:
        doc.add_heading("Referências da Base Legal PT/UE", level=1)
        for ref in reference_links:
            p = doc.add_paragraph(style="List Bullet")
            p.add_run(f"{ref.get('document_name') or ref.get('name') or 'Referência'} ({ref.get('framework_id') or ''})")

    disc = doc.add_paragraph()
    dr = disc.add_run(DISCLAIMER_DOC_INTEL)
    dr.italic = True
    dr.font.size = Pt(8.5)
    dr.font.color.rgb = RGBColor(100, 116, 139)

    buf = BytesIO()
    doc.save(buf)
    return buf.getvalue()


# ---------------------------------------------------------------------------
# Client .DOCX Template Placeholder Detection & Filling ({{campo}})
# ---------------------------------------------------------------------------

_PLACEHOLDER_RE = re.compile(r"\{\{\s*([a-zA-Z0-9_.\-áéíóúâêôãõçÁÉÍÓÚÂÊÔÃÕÇ]{1,64})\s*\}\}")


def _iter_docx_paragraphs(doc: Any):
    for p in doc.paragraphs:
        yield p
    for tbl in doc.tables:
        for row in tbl.rows:
            for cell in row.cells:
                for p in cell.paragraphs:
                    yield p
    for sec in doc.sections:
        for p in sec.header.paragraphs:
            yield p
        for p in sec.footer.paragraphs:
            yield p


def extract_docx_placeholders(docx_path: Path) -> list[str]:
    """Return ordered unique {{placeholder}} names found across a client .docx template."""
    doc = Document(str(docx_path))
    found: list[str] = []
    seen: set[str] = set()
    for p in _iter_docx_paragraphs(doc):
        txt = p.text or ""
        for m in _PLACEHOLDER_RE.finditer(txt):
            key = m.group(1).strip()
            if key and key not in seen:
                seen.add(key)
                found.append(key)
    return found


def _replace_placeholders_in_paragraph(paragraph: Any, values: dict[str, str]) -> int:
    full_text = "".join(r.text for r in paragraph.runs)
    if "{{" not in full_text:
        return 0
    count = 0

    def repl(match: re.Match[str]) -> str:
        nonlocal count
        key = match.group(1).strip()
        if key in values:
            count += 1
            return str(values[key])
        return match.group(0)

    new_text = _PLACEHOLDER_RE.sub(repl, full_text)
    if count > 0 and paragraph.runs:
        paragraph.runs[0].text = new_text
        for r in paragraph.runs[1:]:
            r.text = ""
    return count


def fill_docx_template_bytes(docx_path: Path, values: dict[str, str]) -> tuple[bytes, int]:
    """Replace {{placeholder}} tokens in a client .docx template while preserving formatting."""
    doc = Document(str(docx_path))
    replaced = 0
    for p in _iter_docx_paragraphs(doc):
        replaced += _replace_placeholders_in_paragraph(p, values)
    buf = BytesIO()
    doc.save(buf)
    return buf.getvalue(), replaced
