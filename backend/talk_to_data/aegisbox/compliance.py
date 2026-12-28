"""European Compliance Intelligence engine (GDPR, NIS2, DORA, EU AI Act, ISO/IEC 27001).

Distinguishes implemented / partially_implemented / not_implemented / not_assessed /
not_applicable / evidence_insufficient. Enforces human review and never describes
automated technical checks as formal certification or reproduces copyrighted ISO text.
"""
from __future__ import annotations

from typing import Any

from ..tenancy import redact_internal_tenant_ids
from .db import utcnow_iso


DISCLAIMER_NOT_CERTIFICATION = (
    "Avaliação assistida por evidências para apoio à governação interna. "
    "Não constitui certificação formal, parecer jurídico nem auditoria acreditada."
)

VALID_ASSESSMENT_STATUSES = (
    "implemented",
    "partially_implemented",
    "not_implemented",
    "not_assessed",
    "not_applicable",
    "evidence_insufficient",
)

FRAMEWORKS_SEED: list[dict[str, str]] = [
    {
        "framework_id": "GDPR",
        "name": "RGPD / GDPR (Regulamento (UE) 2016/679)",
        "version": "2016/679",
        "jurisdiction": "EU / EEA",
        "category": "Proteção de Dados e Privacidade",
        "status": "active",
        "description": "Inventário de tratamentos, minimização, retenção, direitos dos titulares, medidas técnicas e AIPD/DPIA.",
        "disclaimer": DISCLAIMER_NOT_CERTIFICATION,
    },
    {
        "framework_id": "NIS2",
        "name": "Diretiva NIS2 (Diretiva (UE) 2022/2555)",
        "version": "2022/2555",
        "jurisdiction": "EU / Transposição Nacional",
        "category": "Cibersegurança & Resiliência Operacional",
        "status": "active",
        "description": "Gestão de risco, tratamento de incidentes, continuidade, segurança na cadeia de fornecimento e criptografia.",
        "disclaimer": DISCLAIMER_NOT_CERTIFICATION,
    },
    {
        "framework_id": "DORA",
        "name": "Regulamento DORA (Regulamento (UE) 2022/2554)",
        "version": "2022/2554",
        "jurisdiction": "EU (Setor Financeiro)",
        "category": "Resiliência Operacional Digital TIC",
        "status": "active",
        "description": "Gestão de risco TIC, testes de resiliência, dependências de terceiros TIC, inventário e recuperação.",
        "disclaimer": DISCLAIMER_NOT_CERTIFICATION,
    },
    {
        "framework_id": "EU_AI_ACT",
        "name": "Regulamento IA da UE / EU AI Act (Regulamento (UE) 2024/1689)",
        "version": "2024/1689",
        "jurisdiction": "EU",
        "category": "Governação e Risco de Sistemas de IA",
        "status": "active",
        "description": "Inventário de sistemas de IA, finalidade prevista, classificação de risco com revisão humana, logging, supervisão e transparência.",
        "disclaimer": DISCLAIMER_NOT_CERTIFICATION,
    },
    {
        "framework_id": "ISO_27001",
        "name": "ISO/IEC 27001 (Estrutura de Controlo SGSI)",
        "version": "2022-metadata",
        "jurisdiction": "Internacional",
        "category": "Sistema de Gestão de Segurança da Informação",
        "status": "active",
        "description": "Metadados operacionais próprios mapeados a categorias de risco (sem reprodução de texto protegido por direitos de autor).",
        "disclaimer": DISCLAIMER_NOT_CERTIFICATION,
    },
    {"framework_id": "ISO_42001", "name": "ISO/IEC 42001 (AIMS Extension Point)", "version": "extension-hook", "jurisdiction": "Internacional", "category": "AI Management System", "status": "extension_ready", "description": "Ponto de extensão preparado para importação de matriz autorizada de gestão de IA.", "disclaimer": DISCLAIMER_NOT_CERTIFICATION},
    {"framework_id": "CIS_CONTROLS", "name": "CIS Critical Security Controls v8 (Extension Point)", "version": "extension-hook", "jurisdiction": "Internacional", "category": "Hardening Técnico", "status": "extension_ready", "description": "Ponto de extensão preparado para associação de benchmarks técnicos OpenSCAP/DockSec.", "disclaimer": DISCLAIMER_NOT_CERTIFICATION},
    {"framework_id": "NIST_CSF", "name": "NIST Cybersecurity Framework 2.0 (Extension Point)", "version": "extension-hook", "jurisdiction": "Internacional", "category": "Governação Ciber", "status": "extension_ready", "description": "Ponto de extensão preparado para mapeamento Govern/Identify/Protect/Detect/Respond/Recover.", "disclaimer": DISCLAIMER_NOT_CERTIFICATION},
    {"framework_id": "NIST_AI_RMF", "name": "NIST AI Risk Management Framework (Extension Point)", "version": "extension-hook", "jurisdiction": "Internacional", "category": "AI Risk Management", "status": "extension_ready", "description": "Ponto de extensão preparado para alinhamento Map/Measure/Manage.", "disclaimer": DISCLAIMER_NOT_CERTIFICATION},
]


CONTROLS_SEED: list[dict[str, str]] = [
    # GDPR (6)
    {"control_id": "GDPR-01", "framework_id": "GDPR", "code": "Art. 30", "title": "Inventário de Atividades de Tratamento e Dados", "domain": "Inventário & Dados", "requirement_summary": "Registo de finalidades, categorias de dados, titulares, prazos e localização de armazenamento."},
    {"control_id": "GDPR-02", "framework_id": "GDPR", "code": "Art. 5(1)(c)", "title": "Minimização e Limitação da Retenção", "domain": "Ciclo de Vida", "requirement_summary": "Políticas de retenção definidas para histórico de conversação, uploads documentais e logs de auditoria."},
    {"control_id": "GDPR-03", "framework_id": "GDPR", "code": "Art. 32", "title": "Medidas Técnicas de Segurança e Controlo de Acesso", "domain": "Segurança Técnica", "requirement_summary": "Cifra em trânsito/repouso, autenticação forte, controlo RBAC administrativo e testes periódicos."},
    {"control_id": "GDPR-04", "framework_id": "GDPR", "code": "Art. 15-17", "title": "Direitos dos Titulares e Eliminação Documental", "domain": "Direitos", "requirement_summary": "Procedimento operacional e limpeza confirmada em armazenamento original e índice vetorial."},
    {"control_id": "GDPR-05", "framework_id": "GDPR", "code": "Art. 28 & 44", "title": "Subcontratantes e Transferências Internacionais", "domain": "Terceiros", "requirement_summary": "Garantia de processamento local on-premises ou contratos e base legal para terceiros externos."},
    {"control_id": "GDPR-06", "framework_id": "GDPR", "code": "Art. 33 & 35", "title": "Gestão de Incidentes e Avaliação de Impacto (DPIA)", "domain": "Governação", "requirement_summary": "Fluxo de notificação em 72h e DPIA documentada quando aplicável a tratamento de IA."},
    # NIS2 (6)
    {"control_id": "NIS2-01", "framework_id": "NIS2", "code": "Art. 21(2)(a)", "title": "Políticas de Análise de Risco e Segurança de Sistemas", "domain": "Gestão de Risco", "requirement_summary": "Política formal aprovada e inventário de ativos críticos e dependências."},
    {"control_id": "NIS2-02", "framework_id": "NIS2", "code": "Art. 21(2)(b)", "title": "Tratamento de Incidentes e Evidência de Auditoria", "domain": "Incidentes", "requirement_summary": "Registo cronológico de eventos de segurança, alertas correlacionados e reporte atempado."},
    {"control_id": "NIS2-03", "framework_id": "NIS2", "code": "Art. 21(2)(c)", "title": "Continuidade de Negócio, Backups e Recuperação", "domain": "Resiliência", "requirement_summary": "Backups verificados por hash SHA-256 (MongoDB, PostgreSQL, SQLite, modelos) e exercícios de restauro."},
    {"control_id": "NIS2-04", "framework_id": "NIS2", "code": "Art. 21(2)(d)", "title": "Segurança da Cadeia de Fornecimento e SBOM", "domain": "Supply Chain", "requirement_summary": "Inventário SBOM (Syft) de bibliotecas/contentores e monitorização contínua de CVEs."},
    {"control_id": "NIS2-05", "framework_id": "NIS2", "code": "Art. 21(2)(e)", "title": "Gestão e Divulgação de Vulnerabilidades", "domain": "Vulnerabilidades", "requirement_summary": "Ciclo documentado de deteção (Trivy/Grype), priorização por risco e remediação rastreada."},
    {"control_id": "NIS2-06", "framework_id": "NIS2", "code": "Art. 21(2)(h-j)", "title": "Criptografia, Segredos e Controlo de Acesso", "domain": "Hardening", "requirement_summary": "Zero credenciais expostas (Gitleaks), segredos segregados por ambiente e princípio do menor privilégio."},
    # DORA (6)
    {"control_id": "DORA-01", "framework_id": "DORA", "code": "Cap. II Art. 6", "title": "Quadro de Gestão de Risco de TIC", "domain": "Risco TIC", "requirement_summary": "Inventário de ativos TIC, dependências críticas e governação documentada pela administração."},
    {"control_id": "DORA-02", "framework_id": "DORA", "code": "Cap. III Art. 17", "title": "Classificação e Gestão de Incidentes Relacionados com TIC", "domain": "Incidentes TIC", "requirement_summary": "Mecanismo de registo, classificação de severidade e preservação de evidências."},
    {"control_id": "DORA-03", "framework_id": "DORA", "code": "Cap. IV Art. 24", "title": "Programa de Testes de Resiliência Operacional Digital", "domain": "Testes", "requirement_summary": "Testes periódicos de vulnerabilidades, recuperação de serviços e segurança de IA."},
    {"control_id": "DORA-04", "framework_id": "DORA", "code": "Cap. V Art. 28", "title": "Gestão de Risco de Terceiros Prestadores TIC", "domain": "Terceiros TIC", "requirement_summary": "Mapeamento de dependências externas de software, modelos e registos de pacotes."},
    {"control_id": "DORA-05", "framework_id": "DORA", "code": "Cap. II Art. 11", "title": "Resposta, Continuidade e Políticas de Backup/Restore", "domain": "Continuidade", "requirement_summary": "Objetivos RPO/RTO definidos, procedimentos testados em staging antes de promoção."},
    {"control_id": "DORA-06", "framework_id": "DORA", "code": "Cap. II Art. 13", "title": "Aprendizagem, Evolução e Trilhos de Auditoria", "domain": "Auditoria", "requirement_summary": "Registo pós-incidente, acompanhamento de ações corretivas e trilha cronológica verificável."},
    # EU AI Act (6)
    {"control_id": "AIACT-01", "framework_id": "EU_AI_ACT", "code": "Inventário & Finalidade", "title": "Inventário de Sistemas de IA e Finalidade Prevista", "domain": "Governação IA", "requirement_summary": "Registo explícito do modelo, caso de uso empresarial, limitações e âmbito operacional."},
    {"control_id": "AIACT-02", "framework_id": "EU_AI_ACT", "code": "Classificação de Risco", "title": "Fluxo de Classificação de Risco (Revisão Humana Obrigatória)", "domain": "Risco IA", "requirement_summary": "Avaliação fundamentada do risco do caso de uso; proibida auto-classificação sem validação humana."},
    {"control_id": "AIACT-03", "framework_id": "EU_AI_ACT", "code": "Papel Operador/Fornecedor", "title": "Definição de Papéis (Deployer vs Provider)", "domain": "Responsabilidade", "requirement_summary": "Documentação da responsabilidade contratual e origem dos pesos/modelos integrados."},
    {"control_id": "AIACT-04", "framework_id": "EU_AI_ACT", "code": "Documentação & Logging", "title": "Documentação Técnica e Registo de Eventos", "domain": "Rastreabilidade", "requirement_summary": "Registo técnico de configurações de modelo, corpus RAG e eventos administrativos auditáveis."},
    {"control_id": "AIACT-05", "framework_id": "EU_AI_ACT", "code": "Supervisão & Transparência", "title": "Supervisão Humana e Transparência ao Utilizador", "domain": "Supervisão", "requirement_summary": "Aviso claro de que respostas vêm de IA privada, citações verificáveis e revisão humana em decisões críticas."},
    {"control_id": "AIACT-06", "framework_id": "EU_AI_ACT", "code": "Robustez & Cibersegurança", "title": "Governação de Dados e Testes de Segurança de IA", "domain": "AI Security", "requirement_summary": "Validação periódica contra prompt injection, envenenamento RAG e uso indevido de ferramentas."},
    # ISO 27001 metadata (6)
    {"control_id": "ISO-01", "framework_id": "ISO_27001", "code": "Domínio Organizacional", "title": "Políticas, Papéis, Inventário de Ativos e Declaração de Aplicabilidade (SoA)", "domain": "Organizacional", "requirement_summary": "Evidência própria mantida pela organização; não reproduz texto normativo protegido."},
    {"control_id": "ISO-02", "framework_id": "ISO_27001", "code": "Domínio Pessoas", "title": "Responsabilidades de Segurança e Formação de Administradores", "domain": "Pessoas", "requirement_summary": "Registos internos de atribuição de perfis ADMIN/USER no LibreChat e sensibilização."},
    {"control_id": "ISO-03", "framework_id": "ISO_27001", "code": "Domínio Físico", "title": "Proteção Física do Micro-PC / Servidor On-Premises", "domain": "Físico", "requirement_summary": "Controlo de acesso ao hardware local, BIOS/UEFI e suporte cifrado LUKS2."},
    {"control_id": "ISO-04", "framework_id": "ISO_27001", "code": "Domínio Tecnológico — Acessos", "title": "Gestão de Identidades, Privilégios e Segregação de Redes", "domain": "Tecnológico", "requirement_summary": "Autenticação única via LibreChat, firewall nftables/UFW e isolamento da rede de dados."},
    {"control_id": "ISO-05", "framework_id": "ISO_27001", "code": "Domínio Tecnológico — Vulnerabilidades", "title": "Gestão de Vulnerabilidades Técnicas, Segredos e Backups", "domain": "Tecnológico", "requirement_summary": "Registos de scans (Trivy/Gitleaks/Syft/Grype), cópias de segurança testadas e logging."},
    {"control_id": "ISO-06", "framework_id": "ISO_27001", "code": "Melhoria Contínua", "title": "Monitorização, Revisão pela Gestão e Ações Corretivas", "domain": "Melhoria", "requirement_summary": "Ciclos documentados de revisão de lacunas e verificação de encerramento de não conformidades."},
]


def ensure_compliance_seeded(repo, *, tenant_id: str | None = None):
    repo.seed_compliance_if_empty(FRAMEWORKS_SEED, CONTROLS_SEED, tenant_id=tenant_id)


def build_compliance_snapshot(repo, *, tenant_id: str | None = None) -> dict[str, Any]:
    ensure_compliance_seeded(repo, tenant_id=tenant_id)
    frameworks, controls, evidence = repo.list_compliance(tenant_id=tenant_id)
    ev_by_ctrl: dict[str, list[dict]] = {}
    for ev in evidence:
        ev_by_ctrl.setdefault(ev["control_id"], []).append(ev)

    status_counts = {s: 0 for s in VALID_ASSESSMENT_STATUSES}
    by_fw: dict[str, dict[str, Any]] = {
        fw["framework_id"]: {**fw, "total_controls": 0, "status_counts": {s: 0 for s in VALID_ASSESSMENT_STATUSES}}
        for fw in frameworks
    }
    enriched_controls = []
    for c in controls:
        st = c["assessment_status"]
        status_counts[st] = status_counts.get(st, 0) + 1
        if c["framework_id"] in by_fw:
            by_fw[c["framework_id"]]["total_controls"] += 1
            by_fw[c["framework_id"]]["status_counts"][st] = by_fw[c["framework_id"]]["status_counts"].get(st, 0) + 1
        enriched_controls.append({**c, "evidence": ev_by_ctrl.get(c["control_id"], [])})

    return redact_internal_tenant_ids({
        "disclaimer": DISCLAIMER_NOT_CERTIFICATION,
        "valid_statuses": list(VALID_ASSESSMENT_STATUSES),
        "summary": {
            "frameworks_active": sum(1 for f in frameworks if f["status"] == "active"),
            "frameworks_extension_ready": sum(1 for f in frameworks if f["status"] == "extension_ready"),
            "controls_total": len(controls),
            "evidence_total": len(evidence),
            "status_counts": status_counts,
        },
        "frameworks": list(by_fw.values()),
        "controls": enriched_controls,
    })


def render_compliance_report_markdown(snapshot: dict[str, Any]) -> str:
    now = utcnow_iso()
    s = snapshot["summary"]
    lines = [
        "# AEGISBOX — Relatório de Avaliação de Conformidade Europeia",
        "",
        f"**Gerado em:** {now}  ",
        f"**Aviso Legal:** {snapshot['disclaimer']}",
        "",
        "## Resumo Executivo",
        f"- Enquadramentos ativos: **{s['frameworks_active']}** (+ **{s['frameworks_extension_ready']}** pontos de extensão)",
        f"- Total de controlos catalogados: **{s['controls_total']}**",
        f"- Evidências registadas: **{s['evidence_total']}**",
        f"- Distribuição de estados: `{s['status_counts']}`",
        "",
        "## Lacunas, Evidências e Ações Abertas por Controlo",
        "",
        "| Framework | Código | Controlo | Estado | Revisão Humana | Lacunas / Ações | Evidências |",
        "|---|---|---|---|---|---|---|",
    ]
    for c in snapshot["controls"]:
        rev = f"Revisto ({c['reviewer_id']})" if c.get("reviewed_at") else "Pendente de revisão humana"
        gap_note = (c.get("gaps_text") or c.get("remediation_action") or "—").replace("\n", " ")[:120]
        lines.append(
            f"| {c['framework_id']} | {c['code']} | {c['title']} | `{c['assessment_status']}` | {rev} | {gap_note} | {len(c.get('evidence', []))} |"
        )
    lines.append("")
    return "\n".join(lines)
