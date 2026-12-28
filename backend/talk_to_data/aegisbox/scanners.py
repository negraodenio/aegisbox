"""Real scanner adapters, trusted target registry, and external sensor parsers.

No arbitrary shell execution (`shell=False` always).
No arbitrary filesystem paths (only explicit entries in trusted target registry).
Raw secrets discovered by secret scanners are redacted before persistence or artifact retention.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import time
from typing import Any

from ..tenancy import TenantIsolationError, safe_tenant_path, validate_tenant_id


SEVERITY_ORDER = {"critical": 4, "high": 3, "medium": 2, "low": 1, "info": 0, "unknown": 0}


def normalize_severity(raw: str | None) -> str:
    val = str(raw or "unknown").strip().lower()
    if val in ("critical", "crit"):
        return "critical"
    if val in ("high", "err", "error"):
        return "high"
    if val in ("medium", "moderate", "warn", "warning"):
        return "medium"
    if val in ("low",):
        return "low"
    if val in ("info", "informational", "negligible"):
        return "info"
    return "unknown"


def redact_secret(value: str | None) -> str:
    if not value:
        return "[REDACTED_EMPTY]"
    digest = hashlib.sha256(value.encode("utf-8", errors="replace")).hexdigest()[:8]
    return f"[REDACTED_SHA256:{digest}]"


def file_sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def compute_risk_score(
    severity: str,
    *,
    cvss_score: float | None = None,
    kev_known: str = "unknown",
    fix_available: bool = False,
    criticality: str = "unconfigured",
    exposure: str = "unknown",
) -> tuple[float, dict[str, Any]]:
    base_map = {"critical": 9.0, "high": 7.0, "medium": 4.5, "low": 2.0, "info": 0.5, "unknown": 1.0}
    base = float(cvss_score) if (isinstance(cvss_score, (int, float)) and 0.0 <= cvss_score <= 10.0) else base_map.get(severity, 1.0)
    kev_bonus = 2.0 if kev_known == "known_exploited" else 0.0
    fix_bonus = 0.5 if fix_available else 0.0
    crit_bonus = 1.0 if criticality == "high" else (0.5 if criticality == "medium" else 0.0)
    exp_bonus = 1.0 if exposure == "external" else 0.0
    score = round(min(10.0, base + kev_bonus + fix_bonus + crit_bonus + exp_bonus), 2)
    factors = {
        "severity": severity,
        "cvss_score": cvss_score,
        "kev_known": kev_known,
        "fix_available": fix_available,
        "asset_criticality": criticality,
        "external_exposure": exposure,
        "formula": "bounded_cvss_or_severity_plus_verified_kev_fix_criticality_exposure",
    }
    return score, factors


@dataclass(frozen=True)
class TrustedTarget:
    target_id: str
    name: str
    asset_type: str
    path: Path
    description: str
    criticality: str = "unconfigured"
    exposure: str = "unknown"
    allowed_tenants: tuple[str, ...] = ()

    def allows_tenant(self, tenant_id: str) -> bool:
        tid = validate_tenant_id(tenant_id)
        return not self.allowed_tenants or tid in self.allowed_tenants

    def to_public(self) -> dict[str, Any]:
        return {
            "target_id": self.target_id,
            "name": self.name,
            "asset_type": self.asset_type,
            "path": str(self.path),
            "exists": self.path.exists(),
            "description": self.description,
            "criticality": self.criticality,
            "exposure": self.exposure,
        }


def load_target_registry() -> dict[str, TrustedTarget]:
    """Load strictly allowlisted local scan targets from config JSON or staging defaults."""
    raw_json = os.environ.get("AEGISBOX_TARGETS_JSON", "").strip()
    multi_tenant = os.environ.get("AEGISBOX_TENANCY_MODE", "single-tenant").strip().lower() == "multi-tenant"
    targets: dict[str, TrustedTarget] = {}
    if raw_json:
        try:
            items = json.loads(raw_json)
            if isinstance(items, list):
                for item in items:
                    raw_tid = item.get("target_id") or item.get("id") if isinstance(item, dict) else None
                    if not isinstance(item, dict) or not raw_tid or not item.get("path"):
                        continue
                    tid = str(raw_tid)
                    if not re.fullmatch(r"[a-z0-9][a-z0-9_-]{1,47}", tid):
                        continue
                    p = Path(str(item["path"])).resolve()
                    allowed_raw = item.get("allowed_tenants")
                    allowed_tuple = tuple(str(x).strip() for x in allowed_raw if str(x).strip()) if isinstance(allowed_raw, list) else ()
                    targets[tid] = TrustedTarget(
                        target_id=tid,
                        name=str(item.get("name") or tid),
                        asset_type=str(item.get("asset_type") or "filesystem"),
                        path=p,
                        description=str(item.get("description") or "Registered trusted scan target"),
                        criticality=str(item.get("criticality") or "unconfigured"),
                        exposure=str(item.get("exposure") or "unknown"),
                        allowed_tenants=allowed_tuple,
                    )
                return targets
        except (ValueError, OSError):
            pass

    candidates = [
        ("app-backend", "Talk to Data / AegisBox Backend", "application_source", Path("/app/talk_to_data"), "Backend Python runtime codebase inside container"),
        ("staging-synthetic-app", "Synthetic Validation Target", "application_source", Path("/scan-targets/synthetic-app"), "Controlled synthetic target for scanner & redaction validation"),
    ]
    for tid, name, atype, path, desc in candidates:
        targets[tid] = TrustedTarget(target_id=tid, name=name, asset_type=atype, path=path, description=desc)
    return targets


def _run_cmd(argv: list[str], *, timeout: int = 180, env_extra: dict[str, str] | None = None) -> tuple[int, str, str, int]:
    started = time.perf_counter()
    env = os.environ.copy()
    if env_extra:
        env.update(env_extra)
    proc = subprocess.run(
        argv,
        shell=False,
        capture_output=True,
        text=True,
        timeout=timeout,
        env=env,
    )
    elapsed_ms = max(1, round((time.perf_counter() - started) * 1000))
    return proc.returncode, proc.stdout or "", proc.stderr or "", elapsed_ms


SCANNER_CATALOG_META = {
    "trivy": {
        "name": "Trivy",
        "category": "Container, Filesystem & IaC Vulnerability Scanner",
        "deployment_class": "on_demand_worker",
        "min_ram_gb": 0.5,
        "license": "Apache-2.0",
        "upstream_url": "https://github.com/aquasecurity/trivy",
        "binary": "trivy",
        "version_args": ["--version"],
    },
    "gitleaks": {
        "name": "Gitleaks",
        "category": "Secret Detection",
        "deployment_class": "on_demand_worker",
        "min_ram_gb": 0.2,
        "license": "MIT",
        "upstream_url": "https://github.com/gitleaks/gitleaks",
        "binary": "gitleaks",
        "version_args": ["version"],
    },
    "syft": {
        "name": "Syft",
        "category": "SBOM Generator (SPDX / CycloneDX)",
        "deployment_class": "on_demand_worker",
        "min_ram_gb": 0.3,
        "license": "Apache-2.0",
        "upstream_url": "https://github.com/anchore/syft",
        "binary": "syft",
        "version_args": ["version"],
    },
    "grype": {
        "name": "Grype",
        "category": "SBOM Vulnerability Matching",
        "deployment_class": "on_demand_worker",
        "min_ram_gb": 0.5,
        "license": "Apache-2.0",
        "upstream_url": "https://github.com/anchore/grype",
        "binary": "grype",
        "version_args": ["version"],
    },
    "docksec": {
        "name": "DockSec (OWASP)",
        "category": "Docker & Compose Security Analyzer",
        "deployment_class": "on_demand_worker",
        "min_ram_gb": 0.2,
        "license": "MIT",
        "upstream_url": "https://github.com/OWASP/DockSec",
        "binary": "docksec",
        "version_args": ["--version"],
    },
    "openscap": {
        "name": "OpenSCAP",
        "category": "Linux OS Security Configuration Assessment",
        "deployment_class": "host_scheduled_scan",
        "min_ram_gb": 0.5,
        "license": "LGPL-2.1",
        "upstream_url": "https://github.com/OpenSCAP/openscap",
        "binary": "oscap",
        "version_args": ["--version"],
    },
    "wazuh": {
        "name": "Wazuh",
        "category": "Host Intrusion Detection & SIEM",
        "deployment_class": "optional_external_or_64gb",
        "min_ram_gb": 4.0,
        "license": "GPL-2.0",
        "upstream_url": "https://github.com/wazuh/wazuh",
        "binary": "wazuh-control",
        "version_args": ["info"],
    },
    "suricata": {
        "name": "Suricata",
        "category": "Network IDS / IPS (EVE JSON)",
        "deployment_class": "optional_network_sensor",
        "min_ram_gb": 2.0,
        "license": "GPL-2.0",
        "upstream_url": "https://github.com/OISF/suricata",
        "binary": "suricata",
        "version_args": ["-V"],
    },
    "zeek": {
        "name": "Zeek",
        "category": "Network Security Monitoring",
        "deployment_class": "optional_network_sensor",
        "min_ram_gb": 2.0,
        "license": "BSD-3-Clause",
        "upstream_url": "https://github.com/zeek/zeek",
        "binary": "zeek",
        "version_args": ["--version"],
    },
}


def detect_scanner_status(scanner_id: str) -> dict[str, Any]:
    meta = SCANNER_CATALOG_META[scanner_id]
    now = datetime.now(timezone.utc).isoformat()
    bin_path = shutil.which(meta["binary"])
    installed = bin_path is not None
    version = None
    ready = False
    status = "not_installed"
    detail = f"Binário `{meta['binary']}` não detetado neste contentor/host."

    if installed and bin_path:
        try:
            rc, out, err, _ = _run_cmd([bin_path, *meta["version_args"]], timeout=10)
            combined = (out or err).strip()
            if rc == 0 and combined:
                first_line = combined.splitlines()[0].strip()
                m = re.search(r"(\d+\.\d+\.\d+(?:-[A-Za-z0-9.]+)?)", combined)
                version = m.group(1) if m else first_line[:64]
                ready = True
                status = "ready"
                detail = f"Instalado ({bin_path}) · versão {version}"
            else:
                status = "degraded"
                detail = f"Binário presente mas verificação de versão devolveu código {rc}"
        except Exception as exc:
            status = "error"
            detail = f"Erro ao verificar versão: {type(exc).__name__}"

    if scanner_id in ("wazuh", "suricata", "zeek") and not installed:
        status = "disabled_by_default"
        detail = "Sensor opcional pesado/rede: desativado por omissão (usar integração externa ou perfil >= 32/64 GB)."

    return {
        "scanner_id": scanner_id,
        "name": meta["name"],
        "category": meta["category"],
        "deployment_class": meta["deployment_class"],
        "min_ram_gb": meta["min_ram_gb"],
        "installed": installed,
        "version": version,
        "ready": ready,
        "status": status,
        "license": meta["license"],
        "upstream_url": meta["upstream_url"],
        "detail": detail,
        "checked_at": now,
    }


def parse_trivy_report(report: dict[str, Any], *, job_id: str, asset_id: str, scanner_version: str | None, criticality: str, exposure: str) -> list[dict[str, Any]]:
    findings: list[dict[str, Any]] = []
    for result in report.get("Results") or []:
        target_file = str(result.get("Target") or asset_id)
        for v in result.get("Vulnerabilities") or []:
            cve_id = str(v.get("VulnerabilityID") or "UNKNOWN")
            pkg = str(v.get("PkgName") or "unknown")
            inst = str(v.get("InstalledVersion") or "")
            fixed = str(v.get("FixedVersion") or "") or None
            sev = normalize_severity(v.get("Severity"))
            cvss_score = None
            for src_data in (v.get("CVSS") or {}).values():
                if isinstance(src_data, dict) and isinstance(src_data.get("V3Score"), (int, float)):
                    cvss_score = float(src_data["V3Score"])
                    break
            fix_avail = bool(fixed)
            score, factors = compute_risk_score(sev, cvss_score=cvss_score, fix_available=fix_avail, criticality=criticality, exposure=exposure)
            fp = hashlib.sha256(f"trivy|{asset_id}|{target_file}|{cve_id}|{pkg}|{inst}".encode()).hexdigest()
            findings.append({
                "fingerprint": fp,
                "asset_id": asset_id,
                "scanner_id": "trivy",
                "scanner_version": scanner_version,
                "job_id": job_id,
                "category": "vulnerability",
                "rule_id": cve_id,
                "cve_id": cve_id if cve_id.startswith("CVE-") else None,
                "package_name": pkg,
                "installed_version": inst,
                "fixed_version": fixed,
                "title": f"{cve_id} em {pkg} ({inst})",
                "description": str(v.get("Title") or v.get("Description") or f"Vulnerabilidade {cve_id} em {pkg}")[:1000],
                "severity": sev,
                "cvss_score": cvss_score,
                "kev_known": "unknown",
                "fix_available": fix_avail,
                "priority_score": score,
                "risk_factors": factors,
                "evidence": {"target_file": target_file, "primary_url": v.get("PrimaryURL"), "pkg_type": result.get("Type")},
            })
        for m in result.get("Misconfigurations") or []:
            rule_id = str(m.get("ID") or m.get("AVDID") or "MISCONFIG")
            sev = normalize_severity(m.get("Severity"))
            score, factors = compute_risk_score(sev, fix_available=bool(m.get("Resolution")), criticality=criticality, exposure=exposure)
            fp = hashlib.sha256(f"trivy-misconfig|{asset_id}|{target_file}|{rule_id}".encode()).hexdigest()
            findings.append({
                "fingerprint": fp,
                "asset_id": asset_id,
                "scanner_id": "trivy",
                "scanner_version": scanner_version,
                "job_id": job_id,
                "category": "misconfiguration",
                "rule_id": rule_id,
                "cve_id": None,
                "package_name": target_file,
                "installed_version": None,
                "fixed_version": str(m.get("Resolution") or "")[:200] or None,
                "title": str(m.get("Title") or rule_id)[:240],
                "description": str(m.get("Description") or m.get("Message") or "")[:1000],
                "severity": sev,
                "cvss_score": None,
                "kev_known": "unknown",
                "fix_available": bool(m.get("Resolution")),
                "priority_score": score,
                "risk_factors": factors,
                "evidence": {"target_file": target_file, "cause": m.get("CauseMetadata")},
            })
    return findings


def parse_gitleaks_report(items: list[dict[str, Any]], *, job_id: str, asset_id: str, scanner_version: str | None, criticality: str, exposure: str) -> list[dict[str, Any]]:
    findings: list[dict[str, Any]] = []
    for item in items or []:
        if not isinstance(item, dict):
            continue
        rule_id = str(item.get("RuleID") or "secret-rule")
        file_rel = str(item.get("File") or asset_id)
        line = item.get("StartLine")
        redacted = redact_secret(str(item.get("Secret") or item.get("Match") or ""))
        sev = "high"
        score, factors = compute_risk_score(sev, fix_available=True, criticality=criticality, exposure=exposure)
        fp = hashlib.sha256(f"gitleaks|{asset_id}|{file_rel}|{rule_id}|{line}|{redacted}".encode()).hexdigest()
        findings.append({
            "fingerprint": fp,
            "asset_id": asset_id,
            "scanner_id": "gitleaks",
            "scanner_version": scanner_version,
            "job_id": job_id,
            "category": "secret_exposure",
            "rule_id": rule_id,
            "cve_id": None,
            "package_name": file_rel,
            "installed_version": f"line:{line}" if line is not None else None,
            "fixed_version": "Remover/rodar credencial e mover para gestor de segredos",
            "title": f"Segredo potencial ({rule_id}) em {Path(file_rel).name}:{line}",
            "description": str(item.get("Description") or f"Regra Gitleaks {rule_id} acionada (valor redigido).")[:500],
            "severity": sev,
            "cvss_score": None,
            "kev_known": "unknown",
            "fix_available": True,
            "priority_score": score,
            "risk_factors": factors,
            "evidence": {
                "file": file_rel,
                "start_line": line,
                "redacted_secret": redacted,
                "entropy": item.get("Entropy"),
            },
        })
    return findings


def parse_syft_cyclonedx(cdx: dict[str, Any]) -> tuple[list[dict[str, Any]], dict[str, int]]:
    components: list[dict[str, Any]] = []
    licenses_count: dict[str, int] = {}
    for comp in cdx.get("components") or []:
        if not isinstance(comp, dict):
            continue
        lic_names: list[str] = []
        for entry in comp.get("licenses") or []:
            if isinstance(entry, dict):
                lic = entry.get("license") or {}
                if isinstance(lic, dict) and (lic.get("id") or lic.get("name")):
                    lic_names.append(str(lic.get("id") or lic.get("name")))
                elif entry.get("expression"):
                    lic_names.append(str(entry["expression"]))
        if not lic_names:
            lic_names = ["UNKNOWN"]
        for ln in lic_names:
            licenses_count[ln] = licenses_count.get(ln, 0) + 1
        components.append({
            "name": str(comp.get("name") or "unknown"),
            "version": str(comp.get("version") or "unknown"),
            "type": str(comp.get("type") or "library"),
            "purl": comp.get("purl"),
            "licenses": lic_names,
        })
    return components, licenses_count


def parse_grype_report(report: dict[str, Any], *, job_id: str, asset_id: str, scanner_version: str | None, sbom_ref: str, criticality: str, exposure: str) -> list[dict[str, Any]]:
    findings: list[dict[str, Any]] = []
    for match in report.get("matches") or []:
        if not isinstance(match, dict):
            continue
        vuln = match.get("vulnerability") or {}
        art = match.get("artifact") or {}
        raw_id = str(vuln.get("id") or "UNKNOWN")
        related_cves = [
            str(rv.get("id"))
            for rv in (match.get("relatedVulnerabilities") or [])
            if isinstance(rv, dict) and str(rv.get("id") or "").startswith("CVE-")
        ]
        resolved_cve = raw_id if raw_id.startswith("CVE-") else (related_cves[0] if related_cves else None)
        cve_id = resolved_cve or raw_id
        pkg = str(art.get("name") or "unknown")
        inst = str(art.get("version") or "")
        fix_versions = (vuln.get("fix") or {}).get("versions") or []
        fixed = ", ".join(str(x) for x in fix_versions[:3]) if fix_versions else None
        sev = normalize_severity(vuln.get("severity"))
        cvss_score = None
        for c in vuln.get("cvss") or []:
            metrics = c.get("metrics") if isinstance(c, dict) else None
            if isinstance(metrics, dict) and isinstance(metrics.get("baseScore"), (int, float)):
                cvss_score = float(metrics["baseScore"])
                break
        kev_entries = vuln.get("knownExploited") or []
        kev_known = "known_exploited" if kev_entries else "unknown"
        fix_avail = bool(fixed) or (vuln.get("fix") or {}).get("state") == "fixed"
        score, factors = compute_risk_score(sev, cvss_score=cvss_score, kev_known=kev_known, fix_available=fix_avail, criticality=criticality, exposure=exposure)
        fp = hashlib.sha256(f"grype|{asset_id}|{raw_id}|{pkg}|{inst}".encode()).hexdigest()
        findings.append({
            "fingerprint": fp,
            "asset_id": asset_id,
            "scanner_id": "grype",
            "scanner_version": scanner_version,
            "job_id": job_id,
            "category": "vulnerability",
            "rule_id": raw_id,
            "cve_id": resolved_cve,
            "package_name": pkg,
            "installed_version": inst,
            "fixed_version": fixed,
            "title": f"{resolved_cve} ({raw_id}) em {pkg} ({inst}) [SBOM]" if (resolved_cve and resolved_cve != raw_id) else f"{raw_id} em {pkg} ({inst}) [SBOM]",
            "description": str(vuln.get("description") or f"CVE {cve_id} detetado sobre SBOM")[:1000],
            "severity": sev,
            "cvss_score": cvss_score,
            "kev_known": kev_known,
            "fix_available": fix_avail,
            "priority_score": score,
            "risk_factors": factors,
            "evidence": {"sbom_ref": sbom_ref, "purl": art.get("purl"), "data_source": vuln.get("dataSource"), "related_cves": related_cves},
        })
    return findings


def parse_external_sensor_payload(sensor_id: str, events: list[dict[str, Any]], *, job_id: str, asset_id: str) -> list[dict[str, Any]]:
    """Normalize Wazuh alerts, Suricata EVE JSON, or Zeek JSON into AegisBox findings."""
    findings: list[dict[str, Any]] = []
    for idx, evt in enumerate(events[:200]):
        if not isinstance(evt, dict):
            continue
        if sensor_id == "suricata":
            alert = evt.get("alert") or {}
            sig = str(alert.get("signature") or evt.get("event_type") or f"suricata-{idx}")
            sev_num = alert.get("severity")
            sev = "high" if sev_num == 1 else ("medium" if sev_num == 2 else "low")
            rule_id = str(alert.get("signature_id") or evt.get("event_type") or "suricata")
            src = evt.get("src_ip")
            dst = evt.get("dest_ip")
            desc = f"Suricata {evt.get('event_type', 'event')}: {sig} ({src} -> {dst})"
            cat = "network_ids"
        elif sensor_id == "zeek":
            log_type = str(evt.get("log_type") or "conn")
            rule_id = f"zeek-{log_type}"
            sig = str(evt.get("query") or evt.get("host") or evt.get("uri") or evt.get("id.resp_h") or log_type)
            sev = "info"
            desc = f"Zeek {log_type} metadata observada para {sig}"
            cat = "network_telemetry"
        elif sensor_id == "wazuh":
            rule = evt.get("rule") or {}
            rule_id = str(rule.get("id") or "wazuh-rule")
            level = int(rule.get("level") or 3)
            sev = "critical" if level >= 12 else ("high" if level >= 8 else ("medium" if level >= 5 else "low"))
            sig = str(rule.get("description") or f"Wazuh rule {rule_id}")
            desc = f"Wazuh agent {(evt.get('agent') or {}).get('name', asset_id)}: {sig}"
            cat = "host_ids"
        else:
            continue
        score, factors = compute_risk_score(sev)
        fp = hashlib.sha256(f"{sensor_id}|{asset_id}|{rule_id}|{sig}|{evt.get('timestamp', idx)}".encode()).hexdigest()
        findings.append({
            "fingerprint": fp,
            "asset_id": asset_id,
            "scanner_id": sensor_id,
            "scanner_version": str(evt.get("sensor_version") or "external-ingest"),
            "job_id": job_id,
            "category": cat,
            "rule_id": rule_id,
            "cve_id": None,
            "package_name": str(evt.get("proto") or sensor_id),
            "installed_version": None,
            "fixed_version": None,
            "title": sig[:240],
            "description": desc[:1000],
            "severity": sev,
            "cvss_score": None,
            "kev_known": "unknown",
            "fix_available": False,
            "priority_score": score,
            "risk_factors": factors,
            "evidence": {"ingested_from": sensor_id, "timestamp": evt.get("timestamp")},
        })
    return findings


def execute_scanner_job(
    repo,
    job: dict[str, Any],
    artifacts_dir: Path,
    target: TrustedTarget,
    *,
    tenant_id: str | None = None,
) -> dict[str, Any]:
    """Execute one trusted scanner job outside the web server with strict tenant artifact & ownership isolation."""
    tid = validate_tenant_id(tenant_id if tenant_id is not None else job.get("tenant_id"))
    if job.get("tenant_id") and validate_tenant_id(job.get("tenant_id")) != tid:
        raise TenantIsolationError("Violação de isolamento: tenant_id do job de scan não corresponde ao contexto.")
    if not target.allows_tenant(tid):
        raise TenantIsolationError(f"Alvo '{target.target_id}' não está autorizado para o tenant '{tid}'.")
    scanner_id = job["scanner_id"]
    job_id = str(job["job_id"])
    asset_id = target.target_id
    job_dir = safe_tenant_path(artifacts_dir, tid, job_id)
    job_dir.mkdir(parents=True, exist_ok=True)
    status_info = detect_scanner_status(scanner_id)
    repo.upsert_scanner(status_info)
    repo.upsert_asset(asset_id, target.name, target.asset_type, str(target.path), criticality=target.criticality, exposure=target.exposure, tenant_id=tid)

    if not target.path.exists():
        raise RuntimeError(f"Alvo fidedigno inexistente em disco: {target.path}")

    if not status_info["installed"]:
        raise RuntimeError(status_info["detail"])

    version = status_info["version"]
    findings: list[dict[str, Any]] = []
    summary: dict[str, Any] = {"scanner_id": scanner_id, "target_id": asset_id}

    if scanner_id == "trivy":
        out_path = job_dir / "trivy-fs.json"
        cache_dir = artifacts_dir / "trivy-cache"
        cache_dir.mkdir(parents=True, exist_ok=True)
        cmd = ["trivy", "fs", "--scanners", "vuln,misconfig", "--cache-dir", str(cache_dir), "--format", "json", "--output", str(out_path)]
        if os.environ.get("AEGISBOX_TRIVY_OFFLINE", "").lower() == "true":
            cmd.append("--offline-scan")
        cmd.append(str(target.path))
        rc, _, err, dur = _run_cmd(cmd, timeout=480)
        if rc != 0 or not out_path.is_file():
            raise RuntimeError(f"Trivy falhou (exit {rc}): {err[:400]}")
        report = json.loads(out_path.read_text(encoding="utf-8"))
        findings = parse_trivy_report(report, job_id=job_id, asset_id=asset_id, scanner_version=version, criticality=target.criticality, exposure=target.exposure)
        summary["artifact"] = str(out_path)
        summary["duration_ms"] = dur

    elif scanner_id == "gitleaks":
        out_path = job_dir / "gitleaks.json"
        cmd = ["gitleaks", "dir", str(target.path), "--report-format", "json", "--report-path", str(out_path), "--no-banner"]
        rc, _, err, dur = _run_cmd(cmd, timeout=180)
        if rc not in (0, 1):
            raise RuntimeError(f"Gitleaks falhou (exit {rc}): {err[:400]}")
        raw_items = json.loads(out_path.read_text(encoding="utf-8")) if out_path.is_file() and out_path.stat().st_size > 0 else []
        findings = parse_gitleaks_report(raw_items, job_id=job_id, asset_id=asset_id, scanner_version=version, criticality=target.criticality, exposure=target.exposure)
        # Immediately scrub raw credentials from the persisted artifact file too.
        sanitized_items = []
        for item in raw_items:
            if isinstance(item, dict):
                copy = dict(item)
                for secret_key in ("Secret", "Match"):
                    if secret_key in copy:
                        copy[secret_key] = redact_secret(str(copy[secret_key]))
                sanitized_items.append(copy)
        out_path.write_text(json.dumps(sanitized_items, indent=2, ensure_ascii=False), encoding="utf-8")
        summary["artifact"] = str(out_path)
        summary["duration_ms"] = dur

    elif scanner_id == "syft":
        spdx_path = job_dir / "sbom-spdx.json"
        cdx_path = job_dir / "sbom-cyclonedx.json"
        cmd = ["syft", f"dir:{target.path}", "-o", f"spdx-json={spdx_path}", "-o", f"cyclonedx-json={cdx_path}"]
        rc, _, err, dur = _run_cmd(cmd, timeout=180)
        if rc != 0 or not cdx_path.is_file() or not spdx_path.is_file():
            raise RuntimeError(f"Syft falhou (exit {rc}): {err[:400]}")
        cdx_data = json.loads(cdx_path.read_text(encoding="utf-8"))
        fresh_job = repo.get_scan_job(job_id, tenant_id=tid)
        if not fresh_job or validate_tenant_id(fresh_job.get("tenant_id")) != tid:
            raise TenantIsolationError("Violação de isolamento antes de persistir artefactos SBOM.")
        components, licenses = parse_syft_cyclonedx(cdx_data)
        cdx_id = repo.save_sbom_artifact(
            job_id=job_id, asset_id=asset_id, scanner_id="syft", scanner_version=version,
            fmt="cyclonedx-json", artifact_path=str(cdx_path), sha256=file_sha256(cdx_path),
            components=components, licenses=licenses, tenant_id=tid,
        )
        spdx_id = repo.save_sbom_artifact(
            job_id=job_id, asset_id=asset_id, scanner_id="syft", scanner_version=version,
            fmt="spdx-json", artifact_path=str(spdx_path), sha256=file_sha256(spdx_path),
            components=components, licenses=licenses, tenant_id=tid,
        )
        summary.update({"cdx_id": cdx_id, "spdx_id": spdx_id, "components": len(components), "licenses": licenses, "duration_ms": dur})

    elif scanner_id == "grype":
        sboms = repo.list_sbom_artifacts(asset_id=asset_id, fmt="cyclonedx-json", limit=1, tenant_id=tid)
        if not sboms:
            raise RuntimeError("Nenhum SBOM CycloneDX gerado pelo Syft para este alvo. Execute o Syft primeiro.")
        sbom_path = Path(sboms[0]["artifact_path"])
        if not sbom_path.is_file():
            raise RuntimeError(f"Artefacto SBOM indisponível em disco: {sbom_path}")
        out_path = job_dir / "grype.json"
        cache_dir = artifacts_dir / "grype-cache"
        cache_dir.mkdir(parents=True, exist_ok=True)
        cmd = ["grype", f"sbom:{sbom_path}", "-o", "json", "--file", str(out_path)]
        rc, _, err, dur = _run_cmd(cmd, timeout=480, env_extra={"GRYPE_DB_CACHE_DIR": str(cache_dir)})
        if rc != 0 or not out_path.is_file():
            raise RuntimeError(f"Grype falhou (exit {rc}): {err[:400]}")
        report = json.loads(out_path.read_text(encoding="utf-8"))
        findings = parse_grype_report(report, job_id=job_id, asset_id=asset_id, scanner_version=version, sbom_ref=sboms[0]["sbom_id"], criticality=target.criticality, exposure=target.exposure)
        summary["artifact"] = str(out_path)
        summary["sbom_id"] = sboms[0]["sbom_id"]
        summary["duration_ms"] = dur

    elif scanner_id == "docksec":
        dockerfile = target.path / "Dockerfile"
        scan_arg = str(dockerfile) if dockerfile.is_file() else str(target.path)
        out_path = job_dir / "docksec.json"
        cmd = ["docksec", scan_arg, "--offline", "--format", "json", "--output", str(out_path)]
        rc, out, err, dur = _run_cmd(cmd, timeout=120)
        if rc not in (0, 1):
            raise RuntimeError(f"DockSec CLI falhou (exit {rc}): {(err or out)[:400]}")
        summary["artifact"] = str(out_path) if out_path.is_file() else None
        summary["duration_ms"] = dur
        summary["note"] = "Execução offline OWASP DockSec concluída sem exposição do Docker socket."

    elif scanner_id == "openscap":
        scap_dir = Path("/usr/share/xml/scap/ssg/content")
        ds_files = sorted(scap_dir.glob("*-ds*.xml")) if scap_dir.is_dir() else []
        if not ds_files:
            # Verify real oscap binary readiness and return honest SCAP content limitation.
            _, out, _, dur = _run_cmd(["oscap", "--version"], timeout=10)
            summary.update({
                "oscap_installed": True,
                "oscap_version": version,
                "scap_content_available": False,
                "cis_compliance_claimed": False,
                "duration_ms": dur,
                "note": "oscap CLI instalado, mas nenhum datastream SCAP (/usr/share/xml/scap/ssg/content) foi encontrado neste contentor. Avaliação de conformidade CIS requer conteúdo SCAP licenciado no host Linux.",
            })
        else:
            ds_path = ds_files[0]
            _, info_out, _, dur = _run_cmd(["oscap", "info", str(ds_path)], timeout=20)
            out_path = job_dir / "openscap-info.txt"
            out_path.write_text(info_out[:32000], encoding="utf-8")
            summary.update({
                "oscap_installed": True,
                "oscap_version": version,
                "scap_content_available": True,
                "datastream": str(ds_path),
                "cis_compliance_claimed": False,
                "duration_ms": dur,
                "note": "Inventário SCAP recolhido; execução completa de perfil CIS requer privilégios de host Linux e revisão explícita.",
            })
    else:
        raise RuntimeError(f"Scanner '{scanner_id}' requer ingestão passiva/agente externo e não corre por execução direta web.")

    fresh_job = repo.get_scan_job(job_id, tenant_id=tid)
    if not fresh_job or validate_tenant_id(fresh_job.get("tenant_id")) != tid:
        raise TenantIsolationError("Violação de isolamento antes de persistir findings do job.")
    new_count = 0
    for f in findings:
        _, created = repo.upsert_finding(f, tenant_id=tid)
        if created:
            new_count += 1
    summary["findings_total"] = len(findings)
    summary["new_findings"] = new_count
    return summary
