"""Employee Personal Vault privacy helpers: local PII scanner, transparency & PDF erasure certificate.

100% local and deterministic (zero external calls, zero LLM required).
"""
from __future__ import annotations

import hashlib
import re
from typing import Any

from ..knowledge.doc_studio import markdown_to_pdf_bytes

BACKUP_WINDOW_LIMITATION_NOTE = (
    "Limitação honesta (MVP): os backups cifrados anteriores dentro da janela de retenção "
    "ainda podem conter cópias históricas até expirarem. No restauro, os registos tombstone "
    "impedem a ressurreição automática dos documentos pessoais eliminados no catálogo e índices. "
    "A eliminação criptográfica instantânea dentro de backups antigos (chave por utilizador) "
    "está planeada para a V2."
)


def _valid_pt_nif(digits: str) -> bool:
    if not re.fullmatch(r"[0-9]{9}", digits):
        return False
    if digits[0] not in "12356789":
        return False
    if len(set(digits)) == 1:
        return False
    total = sum(int(digits[i]) * (9 - i) for i in range(8))
    rem = total % 11
    check = 0 if rem < 2 else 11 - rem
    return check == int(digits[8])


def _mask_token(value: str) -> str:
    clean = re.sub(r"\s+", "", value or "")
    if len(clean) <= 4:
        return "****"
    return clean[:2] + ("*" * max(3, min(8, len(clean) - 4))) + clean[-2:]


def scan_local_pii(text: str) -> dict[str, Any]:
    """Deterministically detect personal data (PII) locally without sending content anywhere."""
    src = text or ""
    findings: list[dict[str, Any]] = []

    def add_finding(pii_type: str, label: str, severity: str, matches: list[str]) -> None:
        uniq = list(dict.fromkeys(m.strip() for m in matches if m.strip()))
        if not uniq:
            return
        findings.append({
            "type": pii_type,
            "label": label,
            "severity": severity,
            "count": len(uniq),
            "masked_samples": [_mask_token(x) for x in uniq[:3]],
        })

    # 1. Portuguese NIF (validated with mod-11 check digit)
    nif_candidates = re.findall(r"\b([0-9]{9})\b", src)
    valid_nifs = [n for n in nif_candidates if _valid_pt_nif(n)]
    add_finding("NIF_PT", "NIF português (número de identificação fiscal)", "high", valid_nifs)

    # 2. NISS (cued 11 digits)
    niss_matches = re.findall(
        r"(?:NISS|Seguran[çc]a\s+Social)[^0-9]{0,20}([0-9]{11})\b",
        src,
        re.IGNORECASE,
    )
    add_finding("NISS_PT", "NISS (Segurança Social)", "high", niss_matches)

    # 3. IBAN (PT50 or standard EU IBAN)
    iban_matches = re.findall(
        r"\b([A-Z]{2}[0-9]{2}(?:[ ]?[0-9A-Z]{4}){3,7}(?:[ ]?[0-9A-Z]{1,4})?)\b",
        src,
    )
    valid_ibans = [x for x in iban_matches if len(re.sub(r"\s+", "", x)) >= 15]
    add_finding("IBAN", "IBAN / dados bancários", "high", valid_ibans)

    # 4. Emails
    emails = re.findall(r"\b([A-Za-z0-9._%+\-]+@[A-Za-z0-9.\-]+\.[A-Za-z]{2,})\b", src)
    add_finding("EMAIL", "Endereço de email", "medium", emails)

    # 5. Portuguese mobile / landline numbers
    phones = re.findall(r"(?:\+351[\s\-]?)?(?:9[1236][0-9][\s\-]?[0-9]{3}[\s\-]?[0-9]{3})\b", src)
    add_finding("PHONE_PT", "Telefone / telemóvel português", "medium", phones)

    # 6. Cartão de Cidadão / BI / Passaporte (cued)
    id_docs = re.findall(
        r"(?:Cart[ãa]o\s+de\s+Cidad[ãa]o|C\.?C\.?|Bilhete\s+de\s+Identidade|Passaporte)[^A-Za-z0-9]{0,20}([A-Z0-9]{6,12})\b",
        src,
        re.IGNORECASE,
    )
    add_finding("ID_DOCUMENT", "Cartão de Cidadão / BI / Passaporte", "high", id_docs)

    # 7. Birth date or residential address cues
    birth_cues = re.findall(
        r"(?:data\s+de\s+nascimento|nascid[ao]\s+em)[^0-9]{0,15}([0-3]?[0-9]/[01]?[0-9]/[0-9]{4}|[0-9]{4}-[01][0-9]-[0-3][0-9])",
        src,
        re.IGNORECASE,
    )
    add_finding("BIRTH_DATE", "Data de nascimento", "medium", birth_cues)

    addr_cues = re.findall(
        r"\b((?:Rua|Avenida|Av\.|Travessa|Pra[çc]a|Largo)\s+[A-Za-zÀ-ÿ0-9\s,.\-º°]{5,50}[0-9]{4}-[0-9]{3})\b",
        src,
        re.IGNORECASE,
    )
    add_finding("ADDRESS_PT", "Morada postal portuguesa", "medium", addr_cues)

    total = sum(f["count"] for f in findings)
    if total == 0:
        summary = "Nenhum dado pessoal evidente detetado pelo scanner local determinístico."
    else:
        labels = ", ".join(f["label"] for f in findings[:4])
        summary = f"Atenção: detetado(s) {total} possível(eis) dado(s) pessoal(ais) ({labels}). Confirme antes de depositar na memória corporativa."

    return {
        "has_pii": total > 0,
        "total_matches": total,
        "summary": summary,
        "findings": findings,
        "scanner_mode": "local_deterministic",
    }


def build_transparency_report(
    *,
    user: dict[str, Any],
    groups: list[dict[str, Any]],
    personal_count: int,
    deposited_count: int,
) -> dict[str, Any]:
    """Build the employee privacy transparency summary."""
    return {
        "user_role": str(user.get("role") or "USER").upper(),
        "personal_documents_count": int(personal_count),
        "deposited_corporate_count": int(deposited_count),
        "groups": [{"id": g["id"], "name": g["name"]} for g in groups],
        "what_company_cannot_see": [
            "O conteúdo, nomes e metadados dos documentos no seu Cofre Pessoal (nem o Administrador consegue ler).",
            "As suas perguntas individuais, pesquisas ou prompts no chat privado.",
            "Não existe qualquer sistema de vigilância, ranking ou pontuação de colaboradores.",
        ],
        "what_company_sees": [
            "Documentos que você decidiu explicitamente depositar na Memória Corporativa (com registo de autoria e SHA-256).",
            "Estatísticas estritamente agregadas por grupo/departamento e período (sem perguntas nem nomes de ficheiros).",
            "Alertas de segurança se alguém tentar aceder indevidamente ao seu cofre pessoal (sem revelar o conteúdo).",
        ],
        "your_rights": [
            "Depositar na memória da empresa é sempre uma ação voluntária com pré-visualização e scanner local de dados pessoais.",
            "Pode editar, exportar ou eliminar os seus documentos pessoais a qualquer momento (limpeza nos dois índices).",
            "Em caso de saída (offboarding), tem direito a exportação do cofre em formato aberto (ZIP) e certificado PDF de apagamento.",
        ],
        "backup_window_note": BACKUP_WINDOW_LIMITATION_NOTE,
    }


def build_erasure_certificate_pdf(cert: dict[str, Any]) -> bytes:
    """Render a formal PDF 1.4 deletion certificate for an offboarded employee vault."""
    cert_id = str(cert.get("certificate_id") or "")
    target_uid = str(cert.get("target_user_id") or "")
    executed_by = str(cert.get("executed_by") or "")
    erased_at = str(cert.get("erased_at") or "")
    zip_sha = str(cert.get("export_zip_sha256") or "Não registado antes da eliminação")
    docs_del = int(cert.get("deleted_documents_count") or 0)
    convs_del = int(cert.get("deleted_conversations_count") or 0)
    corp_kept = int(cert.get("corporate_preserved_count") or 0)
    cert_sha = str(cert.get("certificate_sha256") or "")
    if not cert_sha:
        payload = f"{cert_id}|{target_uid}|{erased_at}|{executed_by}|{zip_sha}|{docs_del}|{convs_del}|{corp_kept}"
        cert_sha = hashlib.sha256(payload.encode("utf-8")).hexdigest()

    md = (
        f"# Certificado de Apagamento do Cofre Pessoal\n\n"
        f"- **ID do Certificado:** `{cert_id}`\n"
        f"- **Data / Hora (UTC):** {erased_at}\n"
        f"- **Conta Alvo (ID):** `{target_uid}`\n"
        f"- **Executado por (ADMIN):** `{executed_by}`\n"
        f"- **Hash SHA-256 do Certificado:** `{cert_sha}`\n\n"
        f"## 1. Resumo da Exportação & Eliminação\n\n"
        f"| Item | Valor |\n"
        f"|---|---|\n"
        f"| SHA-256 da exportação ZIP | {zip_sha[:32]}... |\n"
        f"| Documentos pessoais eliminados | {docs_del} |\n"
        f"| Conversas pessoais eliminadas | {convs_del} |\n"
        f"| Índices purgados | pgvector (RAG API) + ingestão adaptativa / grafo |\n"
        f"| Documentos corporativos preservados (autoria histórica) | {corp_kept} |\n\n"
        f"## 2. Integridade da Memória da Empresa\n\n"
        f"Os documentos previamente depositados voluntariamente pelo colaborador na Memória Corporativa "
        f"permanecem intactos e pesquisáveis, preservando a autoria histórica e o respetivo SHA-256.\n\n"
        f"## 3. Registo Tombstone & Limitação da Janela de Backups\n\n"
        f"Foi gravado um registo tombstone permanente no catálogo para impedir a ressurreição automática "
        f"dos documentos eliminados em caso de restauro de backup.\n\n"
        f"> {BACKUP_WINDOW_LIMITATION_NOTE}\n"
    )
    return markdown_to_pdf_bytes(
        "Certificado de Apagamento — AegisBox",
        md,
        subtitle=f"Certificado {cert_id} · Offboarding Seguro e Auditado",
    )
