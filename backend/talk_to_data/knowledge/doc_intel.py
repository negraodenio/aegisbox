"""Document Intelligence & Contract Review Engine.

Detects objective errors, inconsistencies, missing clauses/info, compliance gaps,
risks, and improvement suggestions with graph links, evidence references, non-destructive
proposed revisions, and human ACCEPT / REJECT / DEFER decisions.
"""
from __future__ import annotations

import difflib
import re
from typing import Any
import uuid

from .chunking import load_document_pages
from .domains import classify_document_domain
from .repository import KnowledgeRepository, _require_tenant

FINDING_CATEGORIES: tuple[str, ...] = (
    "OBJECTIVE_ERROR",
    "POSSIBLE_ERROR",
    "INCONSISTENCY",
    "MISSING_INFORMATION",
    "COMPLIANCE_GAP",
    "RISK",
    "IMPROVEMENT_SUGGESTION",
)

HUMAN_DECISIONS: tuple[str, ...] = ("ACCEPTED", "REJECTED", "DEFERRED", "PENDING_REVIEW")

DISCLAIMER_DOC_INTEL = (
    "As constatações e propostas de correção baseiam-se em análise estrutural, regras documentais e evidências do Grafo de Conhecimento. "
    "Não constituem aconselhamento jurídico vinculativo, não comprovam exaustividade e a ausência de achados não garante conformidade legal ou técnica."
)

# Known superseded Portuguese / EU legal references checked explicitly with replacement guidance.
_DEPRECATED_LEGAL_REFS: list[tuple[re.Pattern[str], str, str, str]] = [
    (
        re.compile(r"\bLei\s+n\.?[º°]?\s*67/98\b", re.IGNORECASE),
        "Lei n.º 67/98 (revogada)",
        "A Lei n.º 67/98 foi revogada pelo Regulamento (UE) 2016/679 (RGPD) e pela Lei n.º 58/2019 (execução nacional do RGPD).",
        "Substituir referência à Lei n.º 67/98 por 'Regulamento (UE) 2016/679 (RGPD) e Lei n.º 58/2019, de 8 de agosto'.",
    ),
    (
        re.compile(r"\bDiretiva\s+95/46/CE\b", re.IGNORECASE),
        "Diretiva 95/46/CE (revogada)",
        "A Diretiva 95/46/CE foi revogada com efeitos desde 25 de maio de 2018 pelo Regulamento (UE) 2016/679 (RGPD).",
        "Atualizar referência para 'Regulamento (UE) 2016/679 (RGPD)'.",
    ),
    (
        re.compile(r"\bDecreto-Lei\s+n\.?[º°]?\s*143/2008\b|\bDiretiva\s+\(UE\)\s*2016/1148\b", re.IGNORECASE),
        "Diretiva NIS1 / DL 65/2021 (em transição para NIS2)",
        "A Diretiva (UE) 2016/1148 (NIS1) foi revogada pela Diretiva (UE) 2022/2555 (NIS2).",
        "Referenciar a 'Diretiva (UE) 2022/2555 (NIS2)' e respetivo regime de transposição nacional aplicável à data efetiva.",
    ),
]

_WORD_VALUES_PT = {
    "dez mil": 10000,
    "vinte mil": 20000,
    "vinte e cinco mil": 25000,
    "trinta mil": 30000,
    "quarenta mil": 40000,
    "cinquenta mil": 50000,
    "sessenta mil": 60000,
    "setenta e cinco mil": 75000,
    "oitenta mil": 80000,
    "noventa mil": 90000,
    "cem mil": 100000,
    "cento e cinquenta mil": 150000,
    "duzentos mil": 200000,
}


def _parse_pt_number(raw: str) -> float | None:
    clean = raw.strip().replace(" ", "")
    if "," in clean and "." in clean:
        clean = clean.replace(".", "").replace(",", ".")
    elif "," in clean:
        clean = clean.replace(",", ".")
    elif clean.count(".") == 1 and len(clean.split(".")[1]) == 3:
        clean = clean.replace(".", "")
    elif clean.count(".") > 1:
        clean = clean.replace(".", "")
    try:
        return float(clean)
    except ValueError:
        return None


def _norm_date(raw: str) -> str:
    if "/" in raw:
        parts = raw.split("/")
        if len(parts) == 3:
            d, m, y = parts
            return f"{y.zfill(4)}-{m.zfill(2)}-{d.zfill(2)}"
    return raw


def extract_contract_elements(text: str) -> dict[str, Any]:
    """Extract structured contract elements across all Section 12 dimensions."""
    low = text.lower()
    parties = sorted({
        m.group(1).strip()
        for m in re.finditer(r"(?:PRIMEIR[AO]|SEGUND[AO]|CONTRATANTE|CONTRATADA|OUTORGANTE)[:\s]+([A-ZÀ-Ý][A-Za-zÀ-ÿ0-9&,.\- ]{3,90})", text)
    })
    if not parties:
        parties = sorted({
            m.strip()
            for m in re.findall(r"\b([A-ZÀ-Ý][A-Za-zÀ-ÿ0-9&,.\- ]{3,60}\s+(?:S\.?A\.?|Lda\.?|Unipessoal|SGPS))\b", text)
        })[:6]

    iso_dates = [_norm_date(d) for d in re.findall(r"\b(20[0-9]{2}-[01][0-9]-[0-3][0-9])\b", text)]
    pt_dates = [_norm_date(d) for d in re.findall(r"\b([0-3]?[0-9]/[01]?[0-9]/20[0-9]{2})\b", text)]
    all_dates = sorted(set(iso_dates + pt_dates))

    amounts = [
        m.group(0).strip()
        for m in re.finditer(r"(?:€\s*[0-9][0-9.\s]*(?:,[0-9]{2})?|[0-9][0-9.\s]*(?:,[0-9]{2})?\s*(?:EUR|euros?))(?:\s*\([^)]+\))?", text, re.IGNORECASE)
    ]

    obligations = [
        m.group(1).strip()
        for m in re.finditer(r"([^.\n]{12,180}\b(?:obriga-se|deve[rá]*|compromete-se|assegura)\b[^.\n]{0,160}\.)", text, re.IGNORECASE)
    ][:12]
    deadlines = [
        m.group(0).strip()
        for m in re.finditer(r"prazo\s+(?:máximo\s+)?de\s+[0-9]+\s+(?:dias|meses|anos|horas)", text, re.IGNORECASE)
    ]
    payment_terms = [
        m.group(0).strip()
        for m in re.finditer(r"(?:pagamento|fatura[çc][ãa]o)[^.\n]{0,140}\.", text, re.IGNORECASE)
    ][:6]
    renewal = [m.group(0).strip() for m in re.finditer(r"renova[çc][ãa]o[^.\n]{0,140}\.", text, re.IGNORECASE)][:4]
    termination = [m.group(0).strip() for m in re.finditer(r"(?:rescis[ãa]o|den[úu]ncia|resolu[çc][ãa]o\s+contratual)[^.\n]{0,140}\.", text, re.IGNORECASE)][:4]
    liability = [m.group(0).strip() for m in re.finditer(r"responsabilidade[^.\n]{0,160}\.", text, re.IGNORECASE)][:4]
    confidentiality = [m.group(0).strip() for m in re.finditer(r"confidencialidade[^.\n]{0,140}\.", text, re.IGNORECASE)][:4]
    data_protection = [m.group(0).strip() for m in re.finditer(r"(?:prote[çc][ãa]o de dados|RGPD|GDPR|dados pessoais|subcontratante)[^.\n]{0,160}\.", text, re.IGNORECASE)][:6]
    references = sorted(set(re.findall(r"\b(?:Lei|Decreto-Lei|Regulamento|Diretiva|RGPD|GDPR|NIS2|DORA|ISO/IEC\s*27001)\s*(?:n\.?[º°]?\s*[0-9]+(?:/[0-9]{2,4})?|\(UE\)\s*[0-9]{4}/[0-9]+)?\b", text, re.IGNORECASE)))
    defined_annexes = sorted(set(re.findall(r"(?m)^(?:ANEXO|Anexo)\s+([0-9IVXLCDM]+|[A-Z])\b", text)))
    referenced_annexes = sorted(set(re.findall(r"\bAnexo\s+([0-9IVXLCDM]+|[A-Z])\b", text, re.IGNORECASE)))

    return {
        "parties": parties,
        "dates": all_dates,
        "values": amounts,
        "obligations": obligations,
        "deadlines": deadlines,
        "payment_terms": payment_terms,
        "renewal": renewal,
        "termination": termination,
        "liability": liability,
        "confidentiality": confidentiality,
        "data_protection": data_protection,
        "references": [r.strip() for r in references if r.strip()],
        "defined_annexes": defined_annexes,
        "referenced_annexes": [a.upper() for a in referenced_annexes],
        "has_pt_law_cue": "portuguesa" in low or "diário da república" in low or "lei n." in low or "decreto-lei" in low,
    }


def _find_line_context(text: str, needle: str) -> str:
    idx = text.lower().find(needle.lower())
    if idx < 0:
        return ""
    start = max(0, text.rfind("\n", 0, idx) + 1)
    end = text.find("\n", idx)
    if end < 0:
        end = min(len(text), idx + 240)
    return text[start:end].strip()[:400]


_COMPLIANCE_RULES: tuple[dict[str, Any], ...] = (
    {
        "framework_id": "RGPD",
        "name": "RGPD & Lei n.º 58/2019",
        "authority": "CNPD",
        "trigger_rx": re.compile(
            r"\b(?:rgpd|gdpr|dados\s+pessoais|titular(?:es)?\s+dos\s+dados|encarregado\s+de\s+prote[çc][ãa]o|dpo|epd|aipd|dpia|subcontratante|respons[áa]vel\s+pelo\s+tratamento|cnpd|lei\s+n\.?[º°]?\s*(?:58/2019|67/98)|transfer[êe]ncia\s+internacional|anonimiza[çc][ãa]o|biometri)\b",
            re.IGNORECASE,
        ),
        "trigger_labels": "dados pessoais / RGPD / titulares / subcontratação",
        "controls": (
            ("Art. 28.º — Acordo de Subcontratação (DPA) ou base jurídica", re.compile(r"\b(?:subcontratante|art\.?\s*28|dpa|acordo\s+de\s+tratamento|base\s+j[úu]ridica|consentimento|execu[çc][ãa]o\s+contratual)\b", re.IGNORECASE)),
            ("Prazo de retenção e eliminação/devolução de dados", re.compile(r"\b(?:reten[çc][ãa]o|conserva[çc][ãa]o|elimina[çc][ãa]o|apagamento|devolu[çc][ãa]o\s+dos\s+dados)\b", re.IGNORECASE)),
            ("Notificação de violações de dados (72h / CNPD)", re.compile(r"\b(?:viola[çc][ãa]o\s+de\s+dados|72\s*horas|cnpd|incidente\s+de\s+privacidade)\b", re.IGNORECASE)),
            ("Residência de dados na UE / EEE", re.compile(r"\b(?:ue|eee|uni[ãa]o\s+europeia|pa[íi]ses\s+terceiros|soberania|soberan[ao]|europa)\b", re.IGNORECASE)),
        ),
    },
    {
        "framework_id": "NIS2",
        "name": "Diretiva (UE) 2022/2555 (NIS2)",
        "authority": "CNCS",
        "trigger_rx": re.compile(
            r"\b(?:nis2|2022/2555|cncs|ciberseguran[çc]a|infraestrutura\s+cr[íi]tica|cadeia\s+de\s+fornecimento|nuvem|cloud|saas|soc|siem|incidente\s+significativo|telecomunica[çc][õo]es|energia|sa[úu]de)\b",
            re.IGNORECASE,
        ),
        "trigger_labels": "cibersegurança / cadeia de fornecimento / nuvem / NIS2",
        "controls": (
            ("Alerta precoce de incidente em 24 horas e relatório em 72h", re.compile(r"\b(?:24\s*h(?:oras)?|alerta\s+precoce|72\s*h(?:oras)?|notifica[çc][ãa]o\s+de\s+incidente)\b", re.IGNORECASE)),
            ("Controlos técnicos (MFA, cifragem, gestão de vulnerabilidades)", re.compile(r"\b(?:mfa|autentica[çc][ãa]o\s+multi|cifragem|encripta[çc][ãa]o|vulnerabilidade|backup|c[óo]pia\s+de\s+seguran[çc]a)\b", re.IGNORECASE)),
            ("Continuidade de negócio e recuperação (BCP/DRP)", re.compile(r"\b(?:continuidade|rto|rpo|recupera[çc][ãa]o|plano\s+de\s+conting[êe]ncia)\b", re.IGNORECASE)),
        ),
    },
    {
        "framework_id": "DORA",
        "name": "Regulamento (UE) 2022/2554 (DORA)",
        "authority": "Banco de Portugal / ASF / CMVM",
        "trigger_rx": re.compile(
            r"\b(?:dora|2022/2554|resili[êe]ncia\s+operacional|institui[çc][ãa]o\s+financeira|entidade\s+financeira|banc[áa]ri[ao]s?|segurador[ae]s?|fintech|terceiros?\s+(?:cr[íi]ticos?\s+)?de\s+(?:tic|ict)|servi[çc]os\s+(?:de\s+)?(?:tic|ict))\b",
            re.IGNORECASE,
        ),
        "trigger_labels": "serviços financeiros / terceiros de TIC / SLA / DORA",
        "controls": (
            ("Classificação e notificação de incidentes graves de TIC (4h/72h)", re.compile(r"\b(?:4\s*horas|incidente\s+grave|relat[óo]rio\s+intercalar|relat[óo]rio\s+final)\b", re.IGNORECASE)),
            ("Direito de auditoria, acesso e estratégia de saída (exit)", re.compile(r"\b(?:direito\s+de\s+auditoria|auditoria|estrat[ée]gia\s+de\s+sa[íi]da|portabilidade|rescis[ãa]o)\b", re.IGNORECASE)),
            ("Métricas SLA, disponibilidade e continuidade TIC", re.compile(r"\b(?:sla|disponibilidade|99[.,][0-9]+%|continuidade)\b", re.IGNORECASE)),
        ),
    },
    {
        "framework_id": "AI_ACT",
        "name": "Regulamento (UE) 2024/1689 (EU AI Act)",
        "authority": "EU AI Office / Autoridade Nacional",
        "trigger_rx": re.compile(
            r"\b(?:ai\s+act|2024/1689|intelig[êe]ncia\s+artificial|\bia\b|llm|modelo\s+generativo|machine\s+learning|rag|decis[ãa]o\s+automatizada|scoring|alto\s+risco|biometria|chatbot)\b",
            re.IGNORECASE,
        ),
        "trigger_labels": "sistemas de IA / modelos / decisão automatizada",
        "controls": (
            ("Supervisão humana obrigatória e aviso de limitações", re.compile(r"\b(?:supervis[ãa]o\s+humana|decis[ãa]o\s+humana|revis[ãa]o\s+humana|human\s+in\s+the\s+loop|não\s+constitui\s+aconselhamento)\b", re.IGNORECASE)),
            ("Transparência, rastreabilidade e proveniência de fontes", re.compile(r"\b(?:transpar[êe]ncia|rastreabilidade|proveni[êe]ncia|registo\s+de\s+auditoria|logs?)\b", re.IGNORECASE)),
            ("Governação de dados de treino/RAG sem envio a terceiros não autorizados", re.compile(r"\b(?:local|on-premise|soberan|sem\s+envio|n[ãa]o\s+treino|minimiza[çc][ãa]o)\b", re.IGNORECASE)),
        ),
    },
    {
        "framework_id": "LABOUR_PT",
        "name": "Código do Trabalho & SST (PT)",
        "authority": "ACT / DGERT",
        "trigger_rx": re.compile(
            r"\b(?:c[óo]digo\s+do\s+trabalho|trabalhador|contrato\s+de\s+trabalho|teletrabalho|desconex[ãa]o|dgert|higiene\s+e\s+seguran[çc]a|sst|f[ée]rias|remunera[çc][ãa]o|despedimento)\b",
            re.IGNORECASE,
        ),
        "trigger_labels": "relação laboral / teletrabalho / SST PT",
        "controls": (
            ("Direito ao descanso, privacidade e dever de abstenção de contacto", re.compile(r"\b(?:desconex[ãa]o|descanso|privacidade|per[íi]odo\s+normal\s+de\s+trabalho)\b", re.IGNORECASE)),
            ("Identificação de local de trabalho, equipamentos e custos/despesas", re.compile(r"\b(?:equipamento|despesas|teletrabalho|local\s+de\s+trabalho|subs[íi]dio)\b", re.IGNORECASE)),
            ("Condições de segurança e saúde no trabalho (SST)", re.compile(r"\b(?:seguran[çc]a\s+e\s+sa[úu]de|acidente\s+de\s+trabalho|sst|ergonomia)\b", re.IGNORECASE)),
        ),
    },
    {
        "framework_id": "GOVERNANCE_ISO27001",
        "name": "Governação, SLA & ISO/IEC 27001",
        "authority": "Norma Técnica / Auditoria Interna",
        "trigger_rx": re.compile(
            r"\b(?:pol[íi]tica|procedimento|sop|iso/?iec\s*27001|iso\s*27001|auditoria|evid[êe]ncia|confidencialidade|controlo\s+de\s+acessos?|contrato|prestação\s+de\s+servi[çc]os|governa[çc][ãa]o)\b",
            re.IGNORECASE,
        ),
        "trigger_labels": "política / procedimento / contrato / ISO 27001",
        "controls": (
            ("Proprietário responsável e periodicidade de revisão", re.compile(r"\b(?:propriet[áa]rio|respons[áa]vel|revis[ãa]o\s+anual|periodicidade|aprova[çc][ãa]o)\b", re.IGNORECASE)),
            ("Controlo de acessos e confidencialidade", re.compile(r"\b(?:confidencialidade|sigilo|controlo\s+de\s+acesso|menor\s+privil[ée]gio)\b", re.IGNORECASE)),
            ("Registo de evidências e trilho de auditoria", re.compile(r"\b(?:evid[êe]ncia|auditoria|registo|sha-?256|log)\b", re.IGNORECASE)),
        ),
    },
)


def assess_compliance_applicability(
    text: str,
    filename: str,
    domain: str,
    findings: list[dict[str, Any]],
) -> dict[str, Any]:
    """Evaluate which PT/UE compliance frameworks apply and compute readiness verdict/score."""
    combined = f"{filename}\n{domain}\n{text}"
    low_findings_text = " ".join(
        f"{f.get('section_reference', '')} {f.get('explanation', '')}" for f in findings
    ).lower()
    frameworks: list[dict[str, Any]] = []
    required_names: list[str] = []

    for rule in _COMPLIANCE_RULES:
        matches = sorted({m.group(0).strip() for m in rule["trigger_rx"].finditer(combined)})[:6]
        # Domain heuristics ensure contracts/legal/security docs never get blanked out silently
        needs = bool(matches)
        if rule["framework_id"] == "GOVERNANCE_ISO27001" and domain in ("contract", "compliance", "policy", "security"):
            needs = True
        if rule["framework_id"] == "RGPD" and domain == "contract":
            needs = True

        missing_controls: list[str] = []
        recommended_actions: list[str] = []
        if needs:
            for ctrl_desc, ctrl_rx in rule["controls"]:
                if not ctrl_rx.search(combined):
                    missing_controls.append(ctrl_desc)
                    recommended_actions.append(f"Incorporar evidência/cláusula para: {ctrl_desc}.")

        # Cross-check deprecated laws flagged by findings (e.g., Lei 67/98 -> RGPD)
        deprecated_hit = (
            rule["framework_id"] == "RGPD" and ("67/98" in low_findings_text or "95/46" in low_findings_text)
        ) or (
            rule["framework_id"] == "NIS2" and ("143/2008" in low_findings_text or "2016/1148" in low_findings_text)
        )
        if deprecated_hit:
            needs = True
            missing_controls.insert(0, "Referência legal revogada ou desatualizada detetada no texto")
            recommended_actions.insert(0, f"Atualizar diploma legal citado conforme {rule['name']}.")

        if not needs:
            fw_status = "NAO_APLICAVEL"
        elif deprecated_hit or len(missing_controls) >= 2:
            fw_status = "REQUER_ACAO"
            required_names.append(rule["name"])
        elif len(missing_controls) == 1:
            fw_status = "ATENCAO"
            required_names.append(rule["name"])
        else:
            fw_status = "CONFORME_BASICO"
            required_names.append(rule["name"])

        frameworks.append({
            "framework_id": rule["framework_id"],
            "name": rule["name"],
            "authority": rule["authority"],
            "needs_compliance": needs,
            "status": fw_status,
            "triggers_found": matches or ([f"domínio:{domain}"] if needs else []),
            "missing_controls": missing_controls,
            "recommended_actions": recommended_actions,
        })

    # Compute deterministic 0-100 readiness score from findings severity & missing compliance controls
    penalty = 0
    high_cnt = sum(1 for f in findings if f.get("severity") == "high")
    med_cnt = sum(1 for f in findings if f.get("severity") == "medium")
    low_cnt = sum(1 for f in findings if f.get("severity") == "low")
    penalty += high_cnt * 18 + med_cnt * 8 + low_cnt * 4
    total_missing = sum(len(fw["missing_controls"]) for fw in frameworks if fw["needs_compliance"])
    penalty += total_missing * 5
    score = max(10, min(100, 100 - penalty))

    if score >= 80 and high_cnt == 0 and not any(fw["status"] == "REQUER_ACAO" for fw in frameworks):
        verdict = "CONFORME"
        verdict_label = "Pronto / Conformidade Base Validada"
    elif score >= 50 and high_cnt <= 1:
        verdict = "REQUER_REVISAO"
        verdict_label = "Requer Revisão Antes de Aprovar"
    else:
        verdict = "RISCO_ELEVADO"
        verdict_label = "Risco Elevado — Ação Obrigatória"

    if required_names:
        summary_msg = f"Enquadramentos aplicáveis ({len(required_names)}): {', '.join(required_names)}."
    else:
        summary_msg = "Nenhum enquadramento setorial específico acionado automaticamente; recomenda-se revisão humana."

    return {
        "score": score,
        "verdict": verdict,
        "verdict_label": verdict_label,
        "needs_compliance": bool(required_names),
        "needs_compliance_summary": summary_msg,
        "applicable_count": len(required_names),
        "frameworks": frameworks,
    }


def find_reference_links(
    *,
    repo: KnowledgeRepository,
    catalog: Any | None,
    tenant_id: str,
    query_text: str,
    limit: int = 4,
) -> list[dict[str, Any]]:
    """Find matching Base Legal PT/UE chunks cleanly without touching rag_api."""
    if catalog is None or not query_text.strip():
        return []
    try:
        hits = repo.search_retrieval_chunks_lexical(tenant_id, query_text, limit=24)
    except Exception:
        return []
    cat_tid = tenant_id if getattr(catalog, "multi_tenant", False) else None
    seen_docs: set[str] = set()
    links: list[dict[str, Any]] = []
    for chunk in hits:
        doc_id = chunk.get("document_id")
        if not doc_id or doc_id in seen_docs:
            continue
        row = catalog.get(doc_id, tenant_id=cat_tid)
        if not row or row.get("scope") != "reference":
            continue
        seen_docs.add(doc_id)
        links.append({
            "id": row["id"],
            "name": row["name"],
            "sector": row.get("sector"),
            "classification": row.get("classification"),
            "page": chunk.get("page_number"),
            "excerpt": str(chunk.get("text") or "").strip()[:280],
        })
        if len(links) >= limit:
            break
    return links


def build_validation_report_markdown(
    job: dict[str, Any],
    findings: list[dict[str, Any]],
    compliance_assessment: dict[str, Any],
    reference_links: list[dict[str, Any]],
) -> str:
    """Format a complete, executive PT-PT validation & compliance report in Markdown."""
    lines = [
        f"# Relatório de Validação & Compliance — {job.get('document_name', 'Documento')}",
        "",
        f"- **Score de Conformidade:** `{compliance_assessment.get('score', 0)} / 100`",
        f"- **Veredito:** `{compliance_assessment.get('verdict_label', '')}`",
        f"- **Resumo de Aplicabilidade:** {compliance_assessment.get('needs_compliance_summary', '')}",
        f"- **Tipo de revisão:** `{job.get('review_type', 'auto')}` · **Achados detetados:** `{len(findings)}`",
        "",
        f"> *{DISCLAIMER_DOC_INTEL}*",
        "",
        "## 1. Enquadramentos Legais e Normativos (PT/UE)",
        "",
    ]
    for fw in compliance_assessment.get("frameworks", []):
        lines.append(f"### {fw['name']} ({fw['authority']}) — Estado: `{fw['status']}`")
        if fw.get("triggers_found"):
            lines.append(f"- **Indicadores encontrados no texto:** {', '.join(fw['triggers_found'])}")
        if fw.get("missing_controls"):
            lines.append("- **Controlos / cláusulas em falta:**")
            for mc in fw["missing_controls"]:
                lines.append(f"  - {mc}")
        if fw.get("recommended_actions"):
            lines.append("- **Ações recomendadas:**")
            for act in fw["recommended_actions"]:
                lines.append(f"  - {act}")
        if not fw.get("needs_compliance"):
            lines.append("- Sem indícios diretos neste documento.")
        lines.append("")

    lines.append("## 2. Quadro Redline de Revisão & Propostas de Correção")
    lines.append("")
    if not findings:
        lines.append("Nenhuma inconformidade objetiva ou cláusula em falta sinalizada pelas regras estruturais.")
        lines.append("")
    else:
        def _cell(txt: Any, limit: int = 180) -> str:
            cleaned = re.sub(r"\s+", " ", str(txt or "")).replace("|", "/").strip()
            return cleaned[:limit] + ("…" if len(cleaned) > limit else "")

        sev_map = {"high": "Crítico", "medium": "Médio", "low": "Baixo"}
        lines.extend([
            "| # | Secção / Cláusula | Gravidade | Condição Atual | Correção Sugerida (pt-PT) |",
            "|---|---|---|---|---|",
        ])
        for idx, f in enumerate(findings, 1):
            sev_label = sev_map.get(str(f.get("severity") or "").lower(), str(f.get("severity") or ""))
            lines.append(
                f"| {idx} | {_cell(f.get('section_reference'), 60)} | {sev_label} | {_cell(f.get('original_text') or f.get('explanation'))} | {_cell(f.get('proposed_correction'))} |"
            )
        lines.append("")
        for idx, f in enumerate(findings, 1):
            lines.extend([
                f"### {idx}. [{f['category']}] {f['section_reference']} (`{f['severity']}`)",
                f"- **Condição / texto observado:** {f['original_text']}",
                f"- **Explicação:** {f['explanation']}",
                f"- **Correção proposta:** {f['proposed_correction']}",
                "",
            ])

    if reference_links:
        lines.append("## 3. Referências Cruzadas na Base Legal PT/UE")
        lines.append("")
        for ref in reference_links:
            cls = ref.get("classification") or "REFERENCIA"
            lines.append(f"- **{ref['name']}** (`{cls}`) — {ref.get('excerpt', '')}")
        lines.append("")

    lines.extend([
        "## 4. Decisão e Validação Humana Final",
        "",
        "| Responsável | Decisão | Data | Observações |",
        "|---|---|---|---|",
        "| | [ ] Aprovar  [ ] Rever  [ ] Rejeitar | ____/____/202__ | |",
        "",
    ])

    return "\n".join(lines)


def analyze_document_content(
    *,
    repo: KnowledgeRepository,
    tenant_id: str,
    document_id: str,
    document_name: str,
    text: str,
    review_type: str = "auto",
    requested_by: str = "system",
    catalog: Any | None = None,
) -> dict[str, Any]:
    """Analyze a document using structural rules + Knowledge Graph evidence & generate non-destructive findings."""
    tid = _require_tenant(tenant_id)
    domain, auto_strategy = classify_document_domain(document_name, text)
    eff_review = review_type.lower() if review_type and review_type.lower() != "auto" else (
        "contract" if auto_strategy == "contract" else domain
    )
    low = text.lower()
    findings: list[dict[str, Any]] = []

    # Link related graph entities already persisted for this tenant
    related_ents, _ = repo.list_entities(tid, query=document_name, limit=8)
    doc_entity_ids = [e["id"] for e in related_ents]
    doc_rels = repo.list_relationships(tid, document_id=document_id, limit=25)
    rel_ids = [r["id"] for r in doc_rels]
    ev_rows = repo.search_evidence_lexical(tid, document_name.rsplit(".", 1)[0], limit=4)
    ev_ids = [e["id"] for e in ev_rows]

    def add_finding(
        *,
        section_reference: str,
        original_text: str,
        category: str,
        explanation: str,
        severity: str,
        confidence: float,
        proposed_correction: str,
        source_references: list[str] | None = None,
    ):
        assert category in FINDING_CATEGORIES
        findings.append({
            "id": "difnd-" + uuid.uuid4().hex[:16],
            "section_reference": section_reference,
            "original_text": original_text,
            "category": category,
            "explanation": explanation,
            "severity": severity,
            "confidence": confidence,
            "entity_ids": doc_entity_ids[:5],
            "relationship_ids": rel_ids[:5],
            "evidence_ids": ev_ids[:4],
            "source_references": source_references or [document_name],
            "proposed_correction": proposed_correction,
            "validation_status": "PENDING_REVIEW",
        })

    # 1. Deprecated / Repealed Legal References
    for pat, label, expl, corr in _DEPRECATED_LEGAL_REFS:
        for m in pat.finditer(text):
            ctx = _find_line_context(text, m.group(0))
            add_finding(
                section_reference="Referências Normativas",
                original_text=ctx or m.group(0),
                category="OBJECTIVE_ERROR",
                explanation=f"{label}: {expl}",
                severity="high",
                confidence=0.95,
                proposed_correction=corr,
                source_references=[document_name, "Regulamento (UE) 2016/679 (RGPD)", "Lei n.º 58/2019"],
            )

    # 2. Temporal Date Inversion Check (start_date vs end_date)
    start_m = re.search(r"(?:data\s+de\s+in[íi]cio|entra\s+em\s+vigor\s+em|assinado\s+em)\s*[: ]*([0-9]{4}-[0-9]{2}-[0-9]{2}|[0-3]?[0-9]/[01]?[0-9]/20[0-9]{2})", text, re.IGNORECASE)
    end_m = re.search(r"(?:data\s+de\s+termo|termina\s+em|expira\s+em|vig[êe]ncia\s+at[ée])\s*[: ]*([0-9]{4}-[0-9]{2}-[0-9]{2}|[0-3]?[0-9]/[01]?[0-9]/20[0-9]{2})", text, re.IGNORECASE)
    if start_m and end_m:
        s_iso = _norm_date(start_m.group(1))
        e_iso = _norm_date(end_m.group(1))
        if e_iso < s_iso:
            add_finding(
                section_reference="Vigência e Prazos",
                original_text=f"Início: {start_m.group(1)} | Termo: {end_m.group(1)}",
                category="OBJECTIVE_ERROR",
                explanation=f"Inconsistência temporal objetiva: a data de termo ({e_iso}) é anterior à data de início/assinatura ({s_iso}).",
                severity="high",
                confidence=0.97,
                proposed_correction=f"Corrigir data de termo para data posterior a {s_iso} em conformidade com a duração acordada.",
            )

    # 3. Numeric vs Written Monetary Discrepancy (EUR)
    for m_amt in re.finditer(r"([0-9][0-9.\s]*(?:,[0-9]{2})?)\s*(?:EUR|euros?)\s*\(\s*([a-zà-ÿ ]{5,40}\s+euros?)\s*\)", text, re.IGNORECASE):
        num_val = _parse_pt_number(m_amt.group(1))
        words_raw = m_amt.group(2).lower().replace(" euros", "").replace(" euro", "").strip()
        word_val = _WORD_VALUES_PT.get(words_raw)
        if num_val is not None and word_val is not None and abs(num_val - float(word_val)) > 0.01:
            add_finding(
                section_reference="Valor Contratual / Financeiro",
                original_text=m_amt.group(0),
                category="OBJECTIVE_ERROR",
                explanation=f"Discrepância objetiva entre algarismo ({num_val:,.2f} EUR) e extenso ('{m_amt.group(2)}').",
                severity="high",
                confidence=0.96,
                proposed_correction="Uniformizar algarismo e valor por extenso para o montante efetivamente aprovado entre as partes.",
            )

    # 4. Cross-clause Conflicting Monetary Amounts or Conflicting Deadlines
    eur_nums = sorted({_parse_pt_number(m.group(1) or m.group(2)) for m in re.finditer(r"(?:€\s*([0-9][0-9.\s]*(?:,[0-9]{2})?)|([0-9][0-9.\s]*(?:,[0-9]{2})?)\s*(?:EUR|euros?))", text, re.IGNORECASE) if (m.group(1) or m.group(2)) and _parse_pt_number(m.group(1) or m.group(2)) is not None})
    pct_sla = sorted({float(m.group(1).replace(",", ".")) for m in re.finditer(r"disponibilidade[^.\n]{0,60}?([0-9]{2}(?:[.,][0-9]+)?)\s*%", text, re.IGNORECASE)})
    if len(pct_sla) >= 2:
        add_finding(
            section_reference="Níveis de Serviço (SLA)",
            original_text=", ".join(f"{p}%" for p in pct_sla),
            category="INCONSISTENCY",
            explanation=f"Valores conflitantes de disponibilidade SLA detetados no mesmo documento ({', '.join(f'{p}%' for p in pct_sla)}).",
            severity="medium",
            confidence=0.9,
            proposed_correction=f"Alinhar todas as cláusulas e anexos para um único objetivo SLA inequívoco.",
        )

    # 5. Broken Clause or Annex References
    contract_info = extract_contract_elements(text)
    defined_ann = {a.upper() for a in contract_info["defined_annexes"]}
    for ref_ann in contract_info["referenced_annexes"]:
        if ref_ann not in defined_ann:
            add_finding(
                section_reference=f"Referência a Anexo {ref_ann}",
                original_text=_find_line_context(text, f"Anexo {ref_ann}") or f"Anexo {ref_ann}",
                category="MISSING_INFORMATION",
                explanation=f"O documento remete para o 'Anexo {ref_ann}', mas esse anexo não se encontra definido na estrutura do documento.",
                severity="medium",
                confidence=0.88,
                proposed_correction=f"Juntar o 'ANEXO {ref_ann}' ao documento ou corrigir a remissão para o anexo correto ({', '.join(sorted(defined_ann)) or 'nenhum definido'}).",
            )

    # 6. Contract-Specific & Compliance Missing Elements
    if eff_review == "contract":
        required_checks = [
            ("rescisão|denúncia|resolução", "Cláusula de Cessação / Rescisão", "COMPLIANCE_GAP", "O contrato não explicita condições ou pré-aviso de rescisão/resolução.", "Adicionar cláusula de rescisão e prazo de pré-aviso razoável."),
            ("confidencialidade|sigilo", "Cláusula de Confidencialidade", "MISSING_INFORMATION", "Não foi identificada cláusula explícita de confidencialidade / proteção de informação comercial.", "Incluir cláusula de confidencialidade mútua com prazo pós-contratual."),
            ("rgpd|gdpr|proteção de dados|dados pessoais|subcontratante", "Cláusula RGPD / Subcontratação (Art. 28.º)", "COMPLIANCE_GAP", "Ausência de cláusula ou acordo de tratamento de dados pessoais (RGPD Artigo 28.º) caso haja acesso a dados.", "Avaliar aplicabilidade do RGPD e anexar Acordo de Tratamento de Dados (DPA) se aplicável."),
            ("foro|lei aplicável|legislação portuguesa", "Lei Aplicável e Foro", "MISSING_INFORMATION", "Lei aplicável e jurisdição competente não claramente identificadas.", "Definir explicitamente a lei aplicável (ex.: lei portuguesa) e tribunal competente."),
        ]
        for rx, sec_title, cat, expl, corr in required_checks:
            if not re.search(rx, low):
                add_finding(
                    section_reference=sec_title,
                    original_text="(Secção ausente)",
                    category=cat,
                    explanation=expl,
                    severity="medium" if cat == "MISSING_INFORMATION" else "high",
                    confidence=0.84,
                    proposed_correction=corr,
                )

        if "responsabilidade ilimitada" in low or "sem limite de responsabilidade" in low:
            add_finding(
                section_reference="Responsabilidade Contratual",
                original_text=_find_line_context(text, "responsabilidade ilimitada") or _find_line_context(text, "sem limite de responsabilidade"),
                category="RISK",
                explanation="Cláusula prevê responsabilidade financeira ilimitada sem teto máximo contratual.",
                severity="high",
                confidence=0.92,
                proposed_correction="Negociar limitação de responsabilidade proporcional ao valor anual do contrato (exceto dolo ou obrigação legal inderrogável).",
            )

        if "renovação automática" in low and not re.search(r"aviso\s+pr[ée]vio|opos[çc][ãa]o|den[úu]ncia", low):
            add_finding(
                section_reference="Renovação Contratual",
                original_text=_find_line_context(text, "renovação automática"),
                category="RISK",
                explanation="Renovação automática sem mecanismo ou prazo expresso de oposição/denúncia.",
                severity="medium",
                confidence=0.85,
                proposed_correction="Especificar prazo explícito de pré-aviso (ex.: 60 dias antes do termo) para impedir renovação tácita.",
            )

    elif eff_review in ("compliance", "policy", "regulatory"):
        if not re.search(r"revis[ãa]o|periodicidade|anual", low):
            add_finding(
                section_reference="Governação e Revisão",
                original_text="(Periodicidade de revisão não especificada)",
                category="IMPROVEMENT_SUGGESTION",
                explanation="A política/norma não define periodicidade formal de revisão e aprovação pela gestão.",
                severity="low",
                confidence=0.8,
                proposed_correction="Definir ciclo anual de revisão, proprietário responsável e registo de aprovações.",
            )

    elif eff_review == "technical":
        if "http://" in low and "localhost" not in low and "127.0.0.1" not in low:
            add_finding(
                section_reference="Segurança de Transporte",
                original_text=_find_line_context(text, "http://"),
                category="RISK",
                explanation="Referência a URL HTTP não cifrado (`http://`) em especificação técnica.",
                severity="medium",
                confidence=0.85,
                proposed_correction="Substituir ligações externas não locais por HTTPS/TLS.",
            )

    # 7. Knowledge Graph Contradiction Check against existing tenant relationships
    contradicts = [r for r in repo.list_relationships(tid, relationship_type="CONTRADICTS", limit=50) if r.get("source_document_id") == document_id]
    for c_rel in contradicts:
        add_finding(
            section_reference="Grafo de Conhecimento",
            original_text=c_rel.get("description") or f"{c_rel.get('source_name')} CONTRADICTS {c_rel.get('target_name')}",
            category="INCONSISTENCY",
            explanation="Contradição identificada em relação de conhecimento existente no repositório do tenant.",
            severity="high",
            confidence=float(c_rel.get("confidence", 0.75)),
            proposed_correction="Reconciliar documento com a fonte autoritativa associada no grafo.",
        )

    # Build separate non-destructive proposed revision markdown
    rev_lines = [
        f"# Proposta de Revisão (Não Destrutiva) — {document_name}",
        f"**Tipo de análise:** `{eff_review}` · **Total de achados:** `{len(findings)}`",
        "",
        f"> *{DISCLAIMER_DOC_INTEL}*",
        "",
    ]
    for idx, f in enumerate(findings, 1):
        rev_lines.extend([
            f"## {idx}. [{f['category']}] {f['section_reference']} (`{f['severity']}`)",
            f"- **Texto / Condição observada:** {f['original_text']}",
            f"- **Explicação:** {f['explanation']}",
            f"- **Correção proposta:** {f['proposed_correction']}",
            "",
        ])
    if not findings:
        rev_lines.append("Nenhuma inconformidade objetiva detetada pelas regras atuais; recomenda-se revisão humana final.")
    proposed_revision = "\n".join(rev_lines)

    by_cat: dict[str, int] = {}
    by_sev: dict[str, int] = {}
    for f in findings:
        by_cat[f["category"]] = by_cat.get(f["category"], 0) + 1
        by_sev[f["severity"]] = by_sev.get(f["severity"], 0) + 1

    compliance_assessment = assess_compliance_applicability(text, document_name, domain, findings)
    ref_query = " ".join(
        [document_name, domain]
        + [t for fw in compliance_assessment["frameworks"] if fw["needs_compliance"] for t in fw["triggers_found"][:2]]
    )
    reference_links = find_reference_links(repo=repo, catalog=catalog, tenant_id=tid, query_text=ref_query, limit=4)

    summary = {
        "domain": domain,
        "review_type": eff_review,
        "total_findings": len(findings),
        "by_category": by_cat,
        "by_severity": by_sev,
        "contract_elements": contract_info if eff_review == "contract" else None,
        "graph_entities_linked": len(doc_entity_ids),
        "graph_relationships_linked": len(rel_ids),
        "compliance_assessment": compliance_assessment,
        "reference_links": reference_links,
    }
    job, saved_findings = repo.save_doc_intel_analysis(
        tid,
        document_id=document_id,
        document_name=document_name,
        review_type=eff_review,
        summary=summary,
        proposed_revision=proposed_revision,
        disclaimer=DISCLAIMER_DOC_INTEL,
        requested_by=requested_by,
        findings=findings,
    )
    return {
        "job": job,
        "findings": saved_findings,
        "compliance_assessment": compliance_assessment,
        "reference_links": reference_links,
    }


def analyze_catalog_document(
    *,
    repo: KnowledgeRepository,
    security_repo: Any | None,
    catalog: Any,
    tenant_id: str,
    document_id: str,
    review_type: str = "auto",
    actor_id: str = "system",
) -> dict[str, Any]:
    cat_tid = tenant_id if getattr(catalog, "multi_tenant", False) else None
    row = catalog.get(document_id, tenant_id=cat_tid)
    if not row:
        raise ValueError(f"Documento '{document_id}' não encontrado.")
    path = catalog.path(row, tenant_id=cat_tid)
    if not path.is_file():
        raise FileNotFoundError(f"Ficheiro em disco ausente: {document_id}")
    pages = load_document_pages(path, row["extension"])
    text = "\n\n".join(t for _, t in pages)
    res = analyze_document_content(
        repo=repo,
        tenant_id=tenant_id,
        document_id=document_id,
        document_name=row["name"],
        text=text,
        review_type=review_type,
        requested_by=actor_id,
        catalog=catalog,
    )
    if security_repo:
        security_repo.append_audit(
            source="document_intelligence",
            category="document_review",
            action="document_analyzed",
            resource=row["name"],
            actor_id=actor_id,
            result="success",
            correlation_id=res["job"]["id"],
            metadata={"document_id": document_id, "review_type": res["job"]["review_type"], "findings": len(res["findings"])},
            tenant_id=tenant_id,
        )
    return res


def _split_diff_clauses(text: str) -> list[str]:
    """Split text into normalized paragraphs/clauses for reliable diffing."""
    raw_blocks = re.split(r"\n\s*\n+", (text or "").strip())
    clauses: list[str] = []
    for blk in raw_blocks:
        lines = [ln.strip() for ln in blk.splitlines() if ln.strip()]
        if not lines:
            continue
        if len(lines) > 1 and all(re.match(r"^(?:[-*#]|[0-9]+[.)]|Cl[áa]usula\b|Art(?:igo|\.)\b)", ln, re.IGNORECASE) for ln in lines):
            clauses.extend(lines)
        else:
            clauses.append(" ".join(lines))
    return clauses


def compute_clause_diffs(left_text: str, right_text: str) -> tuple[list[dict[str, Any]], dict[str, int]]:
    """Compute paragraph/clause-level diff using SequenceMatcher."""
    left_clauses = _split_diff_clauses(left_text)
    right_clauses = _split_diff_clauses(right_text)
    matcher = difflib.SequenceMatcher(None, left_clauses, right_clauses)
    diffs: list[dict[str, Any]] = []
    summary = {"added": 0, "removed": 0, "modified": 0, "unchanged": 0}
    idx = 0
    for op, i1, i2, j1, j2 in matcher.get_opcodes():
        if op == "equal":
            for k in range(i2 - i1):
                idx += 1
                diffs.append({"index": idx, "type": "equal", "left_text": left_clauses[i1 + k], "right_text": right_clauses[j1 + k]})
                summary["unchanged"] += 1
        elif op == "delete":
            for k in range(i1, i2):
                idx += 1
                diffs.append({"index": idx, "type": "removed", "left_text": left_clauses[k], "right_text": ""})
                summary["removed"] += 1
        elif op == "insert":
            for k in range(j1, j2):
                idx += 1
                diffs.append({"index": idx, "type": "added", "left_text": "", "right_text": right_clauses[k]})
                summary["added"] += 1
        elif op == "replace":
            l_slice = left_clauses[i1:i2]
            r_slice = right_clauses[j1:j2]
            pair_count = min(len(l_slice), len(r_slice))
            for k in range(pair_count):
                idx += 1
                diffs.append({"index": idx, "type": "modified", "left_text": l_slice[k], "right_text": r_slice[k]})
                summary["modified"] += 1
            for k in range(pair_count, len(l_slice)):
                idx += 1
                diffs.append({"index": idx, "type": "removed", "left_text": l_slice[k], "right_text": ""})
                summary["removed"] += 1
            for k in range(pair_count, len(r_slice)):
                idx += 1
                diffs.append({"index": idx, "type": "added", "left_text": "", "right_text": r_slice[k]})
                summary["added"] += 1
    return diffs, summary


def compare_catalog_documents(
    *,
    catalog: Any,
    left_document_id: str,
    right_document_id: str,
    tenant_id: str | None = None,
) -> dict[str, Any]:
    """Compare two catalog documents non-destructively (dates, values, legal refs, annexes, and clause-level diff)."""
    cat_tid = tenant_id if (tenant_id is not None and getattr(catalog, "multi_tenant", False)) else None
    left = catalog.get(left_document_id, tenant_id=cat_tid)
    right = catalog.get(right_document_id, tenant_id=cat_tid)
    if not left or not right:
        raise ValueError("Um ou ambos os documentos indicados não existem no catálogo.")
    left_txt = "\n".join(t for _, t in load_document_pages(catalog.path(left, tenant_id=cat_tid), left["extension"]))
    right_txt = "\n".join(t for _, t in load_document_pages(catalog.path(right, tenant_id=cat_tid), right["extension"]))
    l_el = extract_contract_elements(left_txt)
    r_el = extract_contract_elements(right_txt)

    left_refs = set(l_el["references"])
    right_refs = set(r_el["references"])
    left_dates = set(l_el["dates"])
    right_dates = set(r_el["dates"])
    left_vals = set(l_el["values"])
    right_vals = set(r_el["values"])

    differences = []
    if left_refs != right_refs:
        differences.append({
            "dimension": "legal_references",
            "only_in_left": sorted(left_refs - right_refs),
            "only_in_right": sorted(right_refs - left_refs),
        })
    if left_vals != right_vals:
        differences.append({
            "dimension": "monetary_values",
            "only_in_left": sorted(left_vals - right_vals),
            "only_in_right": sorted(right_vals - left_vals),
        })
    if left_dates != right_dates:
        differences.append({
            "dimension": "dates",
            "only_in_left": sorted(left_dates - right_dates),
            "only_in_right": sorted(right_dates - left_dates),
        })

    clause_diffs, diff_summary = compute_clause_diffs(left_txt, right_txt)

    return {
        "left": {"id": left["id"], "name": left["name"], "elements": l_el},
        "right": {"id": right["id"], "name": right["name"], "elements": r_el},
        "differences": differences,
        "clause_diffs": clause_diffs,
        "diff_summary": diff_summary,
        "shared_references": sorted(left_refs & right_refs),
        "identical_text": left_txt.strip() == right_txt.strip(),
        "disclaimer": DISCLAIMER_DOC_INTEL,
    }


def extract_document_xray(
    *,
    catalog: Any,
    tenant_id: str,
    document_id: str,
) -> dict[str, Any]:
    """Fast, zero-LLM structural X-Ray extracting deadlines, amounts, parties, and legal frameworks."""
    cat_tid = tenant_id if getattr(catalog, "multi_tenant", False) else None
    row = catalog.get(document_id, tenant_id=cat_tid)
    if not row:
        raise ValueError("Documento não encontrado no catálogo.")
    file_path = catalog.path(row, tenant_id=cat_tid)
    if not file_path or not file_path.is_file():
        raise FileNotFoundError("Ficheiro do documento ausente em disco.")
    pages = load_document_pages(file_path, row["extension"])
    full_text = "\n".join(t for _, t in pages)
    elements = extract_contract_elements(full_text)
    domain, _ = classify_document_domain(row["name"], full_text)
    compliance = assess_compliance_applicability(full_text, row["name"], domain, [])

    extra_deadlines = [
        m.group(0).strip()
        for m in re.finditer(r"\b(?:prazo\s+(?:máximo|mínimo)?\s*(?:de)?\s*)?[0-9]{1,3}\s+(?:horas?|dias?\s+úteis|dias?|meses|anos?)\b", full_text, re.IGNORECASE)
    ]
    merged_deadlines: list[str] = []
    seen_dl: set[str] = set()
    for item in list(elements.get("deadlines") or []) + extra_deadlines:
        norm = re.sub(r"\s+", " ", item).strip()
        key = norm.lower()
        if norm and key not in seen_dl:
            seen_dl.add(key)
            merged_deadlines.append(norm)

    applicable = [
        {
            "framework_id": fw["framework_id"],
            "name": fw["name"],
            "authority": fw["authority"],
            "status": fw["status"],
        }
        for fw in compliance.get("frameworks", [])
        if fw.get("needs_compliance")
    ]

    return {
        "document_id": row["id"],
        "document_name": row["name"],
        "page_count": len(pages),
        "word_count": len(full_text.split()),
        "parties": (elements.get("parties") or [])[:8],
        "dates": (elements.get("dates") or [])[:12],
        "deadlines": merged_deadlines[:12],
        "values": (elements.get("values") or [])[:12],
        "references": (elements.get("references") or [])[:15],
        "obligations": (elements.get("obligations") or [])[:6],
        "renewal": (elements.get("renewal") or [])[:3],
        "termination": (elements.get("termination") or [])[:3],
        "compliance_summary": {
            "score": compliance.get("score", 0),
            "verdict": compliance.get("verdict", ""),
            "verdict_label": compliance.get("verdict_label", ""),
            "applicable_count": len(applicable),
            "applicable_frameworks": applicable,
        },
        "disclaimer": DISCLAIMER_DOC_INTEL,
    }


_MISSING_CLAUSE_TEMPLATES: dict[str, str] = {
    "Cláusula de Cessação / Rescisão": (
        "O presente contrato pode ser resolvido por incumprimento grave não sanado no prazo de "
        "[PREENCHER: PRAZO DE SANAÇÃO DE INCUMPRIMENTO] após interpelação escrita, ou denunciado mediante "
        "pré-aviso escrito de [PREENCHER: PRAZO DE PRÉ-AVISO]."
    ),
    "Cláusula de Confidencialidade": (
        "As Partes obrigam-se a manter estrita confidencialidade e sigilo sobre toda a informação técnica, "
        "comercial, financeira e documental acedida no âmbito deste instrumento, mantendo-se este dever após "
        "a cessação do contrato pelo período de [PREENCHER: PRAZO PÓS-CONTRATUAL DE CONFIDENCIALIDADE]."
    ),
    "Cláusula RGPD / Subcontratação (Art. 28.º)": (
        "O tratamento de dados pessoais observa integralmente o Regulamento (UE) 2016/679 (RGPD) e a "
        "Lei n.º 58/2019, de 8 de agosto. Existindo subcontratação de dados por conta da Primeira Outorgante, "
        "as Partes celebram Acordo de Tratamento de Dados (DPA) nos termos do Artigo 28.º do RGPD, garantindo "
        "residência na UE/EEE e notificação de violações em prazo não superior a 24 horas (apoio às 72h CNPD)."
    ),
    "Lei Aplicável e Foro": (
        "O presente contrato rege-se pela lei portuguesa, sendo competente o "
        "[PREENCHER: COMARCA DO FORO COMPETENTE], com renúncia expressa a qualquer outro."
    ),
    "Governação e Revisão": (
        "O presente documento fica sujeito a revisão formal periódica ([PREENCHER: VIGÊNCIA E PERIODICIDADE DE REVISÃO]) "
        "sob responsabilidade do proprietário documental identificado e registo auditável de aprovações."
    ),
}

_INLINE_DEPRECATED_REPLACEMENTS: list[tuple[re.Pattern[str], str, str]] = [
    (
        re.compile(r"\bLei\s+n\.?[º°]?\s*67/98\b", re.IGNORECASE),
        "Regulamento (UE) 2016/679 (RGPD) e Lei n.º 58/2019, de 8 de agosto",
        "Substituída referência revogada à Lei n.º 67/98 por RGPD e Lei n.º 58/2019.",
    ),
    (
        re.compile(r"\bDiretiva\s+95/46/CE\b", re.IGNORECASE),
        "Regulamento (UE) 2016/679 (RGPD)",
        "Substituída referência revogada à Diretiva 95/46/CE pelo RGPD.",
    ),
    (
        re.compile(r"\b(?:Decreto-Lei\s+n\.?[º°]?\s*143/2008|Diretiva\s+\(UE\)\s*2016/1148)\b", re.IGNORECASE),
        "Diretiva (UE) 2022/2555 (NIS2)",
        "Atualizada referência NIS1/DL 143/2008 para a Diretiva (UE) 2022/2555 (NIS2).",
    ),
]


def apply_accepted_corrections(
    original_text: str,
    accepted_findings: list[dict[str, Any]],
) -> dict[str, Any]:
    """Deterministically apply ONLY human-ACCEPTED doc_intel findings to document text.

    Raises ValueError if the list is empty or if any finding lacks ACCEPTED status
    and a recorded human reviewer_id.
    """
    if not accepted_findings:
        raise ValueError("Nenhuma correção aceite para aplicar.")

    for f in accepted_findings:
        status = str(f.get("validation_status") or "").upper()
        reviewer = str(f.get("reviewer_id") or "").strip()
        if status != "ACCEPTED" or not reviewer:
            raise ValueError("Nenhuma correção pode ser aplicada sem decisão humana ACCEPTED registada.")

    updated_text = original_text or ""
    applied_records: list[dict[str, Any]] = []

    for f in accepted_findings:
        fid = str(f.get("id") or "")
        sec = str(f.get("section_reference") or "Revisão Documental").strip()
        cat = str(f.get("category") or "")
        orig = str(f.get("original_text") or "").strip()
        corr = str(f.get("proposed_correction") or "").strip()
        expl = str(f.get("explanation") or "").strip()
        note = str(f.get("review_note") or "").strip()
        accepted_by = str(f.get("reviewer_id") or "").strip()
        accepted_at = f.get("reviewed_at")

        applied_mode = ""
        summary_msg = ""

        # 1. Explicit custom human replacement text via review_note="TEXTO: ..."
        if note.startswith("TEXTO:") and orig and not orig.startswith("(") and orig in updated_text:
            custom = note[6:].strip()
            if custom:
                updated_text = updated_text.replace(orig, custom, 1)
                applied_mode = "inline_replace"
                summary_msg = f"Substituição manual aplicada em '{sec}'."

        # 2. Deprecated legal reference replacement
        if not applied_mode and (
            sec == "Referências Normativas"
            or any(rx.search(orig) or rx.search(expl) for rx, _, _ in _INLINE_DEPRECATED_REPLACEMENTS)
        ):
            for rx, repl, msg in _INLINE_DEPRECATED_REPLACEMENTS:
                if (rx.search(orig) or rx.search(expl)) and rx.search(updated_text):
                    updated_text = rx.sub(repl, updated_text)
                    applied_mode = "inline_replace"
                    summary_msg = msg
                    break

        # 3. Technical insecure http:// upgrade (non-localhost)
        if not applied_mode and (sec == "Segurança de Transporte" or "http://" in orig.lower()):
            def _upgrade_http(match: re.Match[str]) -> str:
                return "https://"

            new_text, count = re.subn(
                r"http://(?!localhost\b|127\.0\.0\.1\b)",
                _upgrade_http,
                updated_text,
                flags=re.IGNORECASE,
            )
            if count > 0:
                updated_text = new_text
                applied_mode = "inline_replace"
                summary_msg = f"Atualizado(s) {count} endereço(s) http:// não local(is) para https://."

        # 4. Unlimited liability replacement (no silent cap — uses [PREENCHER])
        if not applied_mode and sec == "Responsabilidade Contratual":
            new_text, count = re.subn(
                r"\b(?:responsabilidade\s+ilimitada|sem\s+limite\s+de\s+responsabilidade)\b",
                "responsabilidade contratual limitada a [PREENCHER: LIMITE DE RESPONSABILIDADE CONTRATUAL] (exceto dolo ou obrigação legal inderrogável)",
                updated_text,
                flags=re.IGNORECASE,
            )
            if count > 0:
                updated_text = new_text
                applied_mode = "inline_replace"
                summary_msg = "Substituída responsabilidade ilimitada por teto explícito [PREENCHER]."

        # 5. Auto-renewal without notice (no silent deadline — uses [PREENCHER])
        if not applied_mode and sec == "Renovação Contratual":
            m_ren = re.search(r"([^\n]*renova[çc][ãa]o\s+autom[áa]tica[^\n]*)", updated_text, re.IGNORECASE)
            if m_ren:
                line = m_ren.group(1)
                addition = " Qualquer das Partes pode opor-se à renovação mediante pré-aviso escrito de [PREENCHER: PRAZO DE PRÉ-AVISO]."
                updated_text = updated_text[: m_ren.end()] + addition + updated_text[m_ren.end() :]
                applied_mode = "inline_replace"
                summary_msg = "Acrescentado mecanismo de oposição à renovação automática com [PREENCHER]."

        # 6. Missing section/clause -> append clean PT-PT clause using Phase 3 placeholders
        if not applied_mode and orig.startswith("("):
            body = _MISSING_CLAUSE_TEMPLATES.get(sec) or corr or expl
            sep = "\n\n" if updated_text.strip() else ""
            updated_text = updated_text.rstrip() + f"{sep}## {sec}\n{body}\n"
            applied_mode = "clause_appended"
            summary_msg = f"Inserida nova secção '{sec}'."

        # 7. Fallback -> append explicit review block (never silently drops an accepted finding)
        if not applied_mode:
            body = corr or expl or "Correção aceite para revisão."
            sep = "\n\n" if updated_text.strip() else ""
            updated_text = updated_text.rstrip() + f"{sep}## Revisão Aplicada — {sec}\n{body}\n"
            applied_mode = "revision_appended"
            summary_msg = f"Registada revisão aceite para '{sec}'."

        applied_records.append({
            "finding_id": fid,
            "section_reference": sec,
            "category": cat,
            "mode": applied_mode,
            "accepted_by": accepted_by,
            "accepted_at": accepted_at,
            "summary": summary_msg,
        })

    clause_diffs, diff_summary = compute_clause_diffs(original_text or "", updated_text)
    return {
        "updated_text": updated_text,
        "applied": applied_records,
        "clause_diffs": clause_diffs,
        "diff_summary": diff_summary,
    }
