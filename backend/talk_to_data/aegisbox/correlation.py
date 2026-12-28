"""Deterministic, non-destructive security intelligence correlation engine."""
from __future__ import annotations

from collections import defaultdict
import hashlib
from typing import Any

from .scanners import SEVERITY_ORDER


def _max_severity(items: list[dict[str, Any]]) -> str:
    best = "info"
    best_rank = 0
    for item in items:
        sev = str(item.get("severity") or "unknown").lower()
        rank = SEVERITY_ORDER.get(sev, 0)
        if rank > best_rank:
            best_rank = rank
            best = sev
    return best


def run_correlation(repo, *, tenant_id: str | None = None) -> list[dict[str, Any]]:
    """Compute non-destructive cross-scanner, package, secret, fix, and history correlations."""
    findings, _ = repo.list_findings(limit=200, offset=0, tenant_id=tenant_id)
    open_findings = [f for f in findings if f.get("remediation_status") not in ("resolved", "false_positive")]
    correlations: list[dict[str, Any]] = []

    # 1. Same CVE detected by multiple scanners (e.g. Trivy + Grype) on an asset.
    by_asset_cve: dict[tuple[str, str], list[dict[str, Any]]] = defaultdict(list)
    for f in open_findings:
        if f.get("cve_id"):
            by_asset_cve[(f["asset_id"], f["cve_id"])].append(f)
    for (asset_id, cve_id), group in sorted(by_asset_cve.items()):
        scanners = sorted({g["scanner_id"] for g in group})
        if len(scanners) >= 2:
            cid = "corr-" + hashlib.sha256(f"cross|{asset_id}|{cve_id}".encode()).hexdigest()[:16]
            correlations.append({
                "correlation_id": cid,
                "rule_id": "CORR-CROSS-SCANNER-CVE",
                "title": f"{cve_id} confirmado por múltiplos scanners ({', '.join(scanners)})",
                "severity": _max_severity(group),
                "asset_id": asset_id,
                "finding_ids": [g["finding_id"] for g in group],
                "factors": {"scanners": scanners, "cve_id": cve_id, "count": len(group)},
                "recommendation": f"Priorizar correção de {cve_id} em {asset_id}; confirmado de forma independente por {', '.join(scanners)}.",
            })

    # 2. Multiple vulnerabilities in the same package/component.
    by_asset_pkg: dict[tuple[str, str], list[dict[str, Any]]] = defaultdict(list)
    for f in open_findings:
        if f.get("category") == "vulnerability" and f.get("package_name"):
            by_asset_pkg[(f["asset_id"], f["package_name"])].append(f)
    for (asset_id, pkg), group in sorted(by_asset_pkg.items()):
        cves = sorted({g["cve_id"] or g["rule_id"] for g in group})
        if len(cves) >= 2:
            cid = "corr-" + hashlib.sha256(f"multipkg|{asset_id}|{pkg}".encode()).hexdigest()[:16]
            correlations.append({
                "correlation_id": cid,
                "rule_id": "CORR-MULTI-VULN-COMPONENT",
                "title": f"Múltiplas vulnerabilidades ({len(cves)}) no componente {pkg}",
                "severity": _max_severity(group),
                "asset_id": asset_id,
                "finding_ids": [g["finding_id"] for g in group],
                "factors": {"package": pkg, "cves": cves[:10], "distinct_cves": len(cves)},
                "recommendation": f"Atualizar {pkg} resolve {len(cves)} vulnerabilidades associadas num único passo.",
            })

    # 3. Same vulnerable package across multiple assets.
    by_pkg_assets: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for f in open_findings:
        if f.get("category") == "vulnerability" and f.get("package_name"):
            by_pkg_assets[f["package_name"]].append(f)
    for pkg, group in sorted(by_pkg_assets.items()):
        assets = sorted({g["asset_id"] for g in group})
        if len(assets) >= 2:
            cid = "corr-" + hashlib.sha256(f"sharedpkg|{pkg}".encode()).hexdigest()[:16]
            correlations.append({
                "correlation_id": cid,
                "rule_id": "CORR-SHARED-VULN-PACKAGE",
                "title": f"Pacote vulnerável {pkg} partilhado em {len(assets)} ativos",
                "severity": _max_severity(group),
                "asset_id": None,
                "finding_ids": [g["finding_id"] for g in group],
                "factors": {"package": pkg, "assets": assets},
                "recommendation": f"Padronizar versão segura de {pkg} em todos os ativos ({', '.join(assets)}).",
            })

    # 4. Secret exposure co-occurring with vulnerable dependencies in the same asset.
    secrets_by_asset: dict[str, list[dict[str, Any]]] = defaultdict(list)
    vulns_by_asset: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for f in open_findings:
        if f.get("category") == "secret_exposure":
            secrets_by_asset[f["asset_id"]].append(f)
        elif f.get("category") == "vulnerability":
            vulns_by_asset[f["asset_id"]].append(f)
    for asset_id, sec_group in sorted(secrets_by_asset.items()):
        v_group = vulns_by_asset.get(asset_id, [])
        if v_group:
            cid = "corr-" + hashlib.sha256(f"secvuln|{asset_id}".encode()).hexdigest()[:16]
            correlations.append({
                "correlation_id": cid,
                "rule_id": "CORR-SECRET-PLUS-VULN-ASSET",
                "title": f"Exposição de segredos combinada com dependências vulneráveis em {asset_id}",
                "severity": "critical",
                "asset_id": asset_id,
                "finding_ids": [g["finding_id"] for g in (sec_group + v_group[:5])],
                "factors": {"secret_findings": len(sec_group), "vulnerability_findings": len(v_group)},
                "recommendation": "Rodar/revogar imediatamente credenciais detetadas e atualizar pacotes vulneráveis no mesmo repositório.",
            })

    # 5. Repeated findings across multiple scans.
    repeated = [f for f in open_findings if int(f.get("seen_count") or 1) >= 2]
    if repeated:
        by_asset_rep: dict[str, list[dict[str, Any]]] = defaultdict(list)
        for f in repeated:
            by_asset_rep[f["asset_id"]].append(f)
        for asset_id, group in sorted(by_asset_rep.items()):
            cid = "corr-" + hashlib.sha256(f"repeat|{asset_id}".encode()).hexdigest()[:16]
            correlations.append({
                "correlation_id": cid,
                "rule_id": "CORR-REPEATED-HISTORY",
                "title": f"{len(group)} achado(s) persistente(s) ao longo de múltiplas execuções em {asset_id}",
                "severity": _max_severity(group),
                "asset_id": asset_id,
                "finding_ids": [g["finding_id"] for g in group[:15]],
                "factors": {"repeated_count": len(group), "max_seen_count": max(int(g.get("seen_count") or 1) for g in group)},
                "recommendation": "Estabelecer prazo de remediação formal ou registo de aceitação de risco auditável.",
            })

    repo.replace_correlations(correlations, tenant_id=tenant_id)
    return repo.list_correlations(limit=100, tenant_id=tenant_id)
