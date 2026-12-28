"""AegisBox Document Studio — PT/UE Compliant Document Drafting & Word (.docx) Export."""
from __future__ import annotations

from datetime import date
from io import BytesIO
from pathlib import Path
import re
from typing import Any

from docx import Document
from docx.oxml import parse_xml
from docx.oxml.ns import nsdecls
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
        lines.extend([
            "## Base de Referência Consultada no AegisBox",
            *[f"- **{ref['name']}** ({ref['scope']}): {ref['excerpt']}" for ref in reference_excerpts],
            "",
        ])

    return "\n".join(lines).strip() + "\n"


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
    """Generate a compliant PT-PT draft with optional local Ollama enhancement."""
    eff_tpl_id = template_id if template_id in _VALID_TEMPLATE_IDS else DOCUMENT_TEMPLATES[0]["id"]
    tpl_meta = next(t for t in DOCUMENT_TEMPLATES if t["id"] == eff_tpl_id)
    eff_frameworks = [fw for fw in (frameworks if frameworks is not None else tpl_meta["default_frameworks"]) if fw in _VALID_FW_IDS]
    if not eff_frameworks:
        eff_frameworks = list(tpl_meta["default_frameworks"])

    excerpts: list[dict[str, str]] = []
    for ref in (reference_docs or [])[:4]:
        path = ref.get("path")
        ext = ref.get("extension") or ".txt"
        if path:
            try:
                pages = load_document_pages(Path(path), ext)
                snippet = " ".join(t for _, t in pages[:2]).strip().replace("\n", " ")[:260]
                if snippet:
                    excerpts.append({
                        "name": str(ref.get("name") or "Documento"),
                        "scope": str(ref.get("scope") or "corporate"),
                        "excerpt": snippet,
                    })
            except Exception:
                continue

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
                        {"role": "user", "content": f"Aperfeiçoa este rascunho:\n\n{structured}"},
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
