"""Extensible Knowledge Graph entity types, relationship types, statuses, and domain profiles."""
from __future__ import annotations

from dataclasses import dataclass, field
import re
from typing import Any

ENTITY_TYPES: tuple[str, ...] = (
    "PERSON",
    "ORGANIZATION",
    "LAW",
    "REGULATION",
    "ARTICLE",
    "CLAUSE",
    "REQUIREMENT",
    "CONTROL",
    "POLICY",
    "PROCEDURE",
    "CONTRACT",
    "SYSTEM",
    "SOFTWARE_COMPONENT",
    "VULNERABILITY",
    "THREAT",
    "SECURITY_FRAMEWORK",
    "TECHNICAL_STANDARD",
    "PROCESS",
    "DOCUMENT",
    "PRODUCT",
    "FINANCIAL_ENTITY",
    "CONCEPT",
    "DATASET",
    "API",
    "SERVICE",
    "DEPENDENCY",
)

RELATIONSHIP_TYPES: tuple[str, ...] = (
    "REFERENCES",
    "AMENDS",
    "REPEALS",
    "IMPLEMENTS",
    "REQUIRES",
    "DEPENDS_ON",
    "CONTRADICTS",
    "SUPERSEDES",
    "EVIDENCES",
    "BELONGS_TO",
    "AFFECTS",
    "DERIVED_FROM",
    "APPLIES_TO",
    "RELATED_TO",
    "CONTAINS",
    "VIOLATES",
    "MITIGATES",
    "DETECTS",
    "OWNS",
    "MEASURES",
    "CALLS",
    "CONFIGURES",
    "REPLACES",
)

VALIDATION_STATUSES: tuple[str, ...] = (
    "EXTRACTED",
    "INFERRED",
    "VALIDATED",
    "REJECTED",
    "SUPERSEDED",
)

_IDENTIFIER_RE = re.compile(r"^[A-Z][A-Z0-9_]{1,63}$")


def validate_entity_type(value: str) -> str:
    upper = str(value or "").strip().upper()
    if not _IDENTIFIER_RE.fullmatch(upper):
        raise ValueError(f"Tipo de entidade inválido: {value!r}")
    return upper


def validate_relationship_type(value: str) -> str:
    upper = str(value or "").strip().upper()
    if not _IDENTIFIER_RE.fullmatch(upper):
        raise ValueError(f"Tipo de relação inválido: {value!r}")
    return upper


@dataclass(frozen=True)
class DomainProfile:
    domain_id: str
    name: str
    description: str
    chunk_strategy: str
    default_entity_types: tuple[str, ...]
    default_relationship_types: tuple[str, ...]
    keywords: tuple[str, ...]
    authority_note: str
    subframeworks: tuple[str, ...] = field(default_factory=tuple)

    def to_dict(self) -> dict[str, Any]:
        return {
            "domain_id": self.domain_id,
            "name": self.name,
            "description": self.description,
            "chunk_strategy": self.chunk_strategy,
            "default_entity_types": list(self.default_entity_types),
            "default_relationship_types": list(self.default_relationship_types),
            "subframeworks": list(self.subframeworks),
            "authority_note": self.authority_note,
        }


DOMAIN_PROFILES: dict[str, DomainProfile] = {
    "legal": DomainProfile(
        domain_id="legal",
        name="Legal Intelligence",
        description="Legislação portuguesa e europeia, jurisprudência, contratos, cláusulas, prazos e obrigações legais.",
        chunk_strategy="legal",
        default_entity_types=("LAW", "REGULATION", "ARTICLE", "CLAUSE", "CONTRACT", "ORGANIZATION", "PERSON", "FINANCIAL_ENTITY", "DOCUMENT"),
        default_relationship_types=("REFERENCES", "AMENDS", "REPEALS", "SUPERSEDES", "APPLIES_TO", "REQUIRES", "CONTRADICTS"),
        keywords=("lei n.", "decreto-lei", "regulamento", "diretiva", "contrato", "cláusula", "artigo", "outorgante", "rescisão", "foro", "vigência", "diário da república", "jurisprudência", "indemnização"),
        authority_note="Preserva datas de vigência e fontes oficiais. Não constitui aconselhamento jurídico nem juízo automático de validade legal.",
        subframeworks=("Legislação Portuguesa", "Legislação Europeia", "Contratos", "Jurisprudência"),
    ),
    "cybersecurity": DomainProfile(
        domain_id="cybersecurity",
        name="Cybersecurity Intelligence",
        description="OWASP, MITRE ATT&CK/ATLAS, vulnerabilidades CVE, ameaças, ativos, dependências e achados técnicos.",
        chunk_strategy="report",
        default_entity_types=("VULNERABILITY", "THREAT", "SECURITY_FRAMEWORK", "CONTROL", "SYSTEM", "SOFTWARE_COMPONENT", "SERVICE", "DEPENDENCY"),
        default_relationship_types=("AFFECTS", "DETECTS", "MITIGATES", "DEPENDS_ON", "VIOLATES", "REFERENCES"),
        keywords=("cve-", "cvss", "owasp", "mitre", "att&ck", "atlas", "vulnerabilidade", "exploit", "ameaça", "trivy", "grype", "gitleaks", "sbom", "patch", "cwe-"),
        authority_note="Achados e dependências provêm de documentos e telemetria verificável; inferências são explicitamente marcadas.",
        subframeworks=("OWASP", "MITRE ATT&CK", "MITRE ATLAS", "CVE / NVD"),
    ),
    "compliance": DomainProfile(
        domain_id="compliance",
        name="Compliance Intelligence",
        description="RGPD/GDPR, NIS2, DORA, EU AI Act, ISO 27001 e pontos de extensão ISO 42001 / CIS / NIST CSF / NIST AI RMF.",
        chunk_strategy="compliance",
        default_entity_types=("REGULATION", "REQUIREMENT", "CONTROL", "POLICY", "PROCEDURE", "SECURITY_FRAMEWORK", "DOCUMENT"),
        default_relationship_types=("IMPLEMENTS", "REQUIRES", "EVIDENCES", "APPLIES_TO", "REFERENCES", "VIOLATES"),
        keywords=("rgpd", "gdpr", "nis2", "dora", "ai act", "iso 27001", "iso/iec 27001", "iso 42001", "nist", "cis controls", "conformidade", "encarregado de proteção de dados", "dpo", "controlo", "auditoria"),
        authority_note="A existência de documentos ou políticas extraídas nunca declara certificação nem conformidade regulatória automática.",
        subframeworks=("GDPR", "NIS2", "DORA", "EU AI Act", "ISO 27001", "ISO 42001", "CIS", "NIST CSF", "NIST AI RMF"),
    ),
    "technical": DomainProfile(
        domain_id="technical",
        name="Technical Intelligence",
        description="Arquitetura aplicacional, APIs, bibliotecas, componentes, serviços, dependências, configurações e ADRs.",
        chunk_strategy="technical",
        default_entity_types=("SYSTEM", "SERVICE", "API", "SOFTWARE_COMPONENT", "DEPENDENCY", "TECHNICAL_STANDARD", "DATASET", "PROCEDURE"),
        default_relationship_types=("CALLS", "DEPENDS_ON", "CONFIGURES", "CONTAINS", "REPLACES", "IMPLEMENTS", "RELATED_TO"),
        keywords=("api", "endpoint", "arquitetura", "microserviço", "adr-", "postgresql", "fastapi", "docker", "configuração", "porta", "dependência", "sdk", "schema", "protocolo", "http"),
        authority_note="Mapeia dependências e interfaces técnicas documentadas sem executar comandos externos nem alterar sistemas.",
        subframeworks=("Architecture", "APIs & Contracts", "Dependencies", "ADRs"),
    ),
    "business": DomainProfile(
        domain_id="business",
        name="Business Intelligence",
        description="Processos de negócio, departamentos, fornecedores, produtos, políticas operacionais, riscos e KPIs.",
        chunk_strategy="report",
        default_entity_types=("ORGANIZATION", "PROCESS", "PRODUCT", "FINANCIAL_ENTITY", "POLICY", "CONTRACT", "PERSON", "CONCEPT"),
        default_relationship_types=("OWNS", "MEASURES", "AFFECTS", "BELONGS_TO", "DEPENDS_ON", "SUPPLIES" if False else "RELATED_TO"),
        keywords=("processo", "departamento", "fornecedor", "sla", "kpi", "faturação", "orçamento", "cliente", "produto", "operação", "relatório financeiro", "receita", "ebitda", "prazo de pagamento"),
        authority_note="Sumariza factos operacionais e indicadores com rastreabilidade às folhas/relatórios originais.",
        subframeworks=("Processes", "Suppliers & SLA", "Financial & KPIs"),
    ),
}


def register_domain_profile(profile: DomainProfile) -> None:
    """Allow registering additional domain profiles dynamically without schema changes."""
    DOMAIN_PROFILES[profile.domain_id.lower()] = profile


def classify_document_domain(filename: str, text: str, explicit_domain: str | None = None) -> tuple[str, str]:
    """Return (domain_id, chunk_strategy) using explicit override or weighted lexical scoring."""
    if explicit_domain and explicit_domain.lower() in DOMAIN_PROFILES:
        prof = DOMAIN_PROFILES[explicit_domain.lower()]
        return prof.domain_id, prof.chunk_strategy

    ext = filename.lower().rsplit(".", 1)[-1] if "." in filename else ""
    sample = f"{filename}\n{text[:12000]}".lower()
    scores: dict[str, int] = {k: 0 for k in DOMAIN_PROFILES}
    for did, prof in DOMAIN_PROFILES.items():
        for kw in prof.keywords:
            if kw in sample:
                scores[did] += 2 if kw in filename.lower() else 1

    best_domain = max(scores, key=lambda k: scores[k])
    if scores[best_domain] == 0:
        if ext in ("xlsx", "csv"):
            return "business", "spreadsheet"
        return "general", "general"

    # Specialized chunking overrides based on structure cues
    if ext in ("xlsx", "csv"):
        return best_domain, "spreadsheet"
    if best_domain == "legal" and any(w in sample for w in ("cláusula", "outorgante", "contrato", "preço contratual", "prazo de pagamento")):
        return "legal", "contract"
    return best_domain, DOMAIN_PROFILES[best_domain].chunk_strategy
