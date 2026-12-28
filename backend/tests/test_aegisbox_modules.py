"""Tests for AegisBox Europe Workstreams A-H, J, L, M, O, P."""
from dataclasses import replace
import io
import json
import secrets

from docx import Document as DocxDocument
import httpx
import openpyxl
import pytest
from fastapi.testclient import TestClient

from test_control_center import ControlCenterServices, bearer
from test_backend import MUTATION
from talk_to_data.aegisbox.correlation import run_correlation
from talk_to_data.aegisbox.scanners import (
    parse_external_sensor_payload,
    parse_gitleaks_report,
    parse_grype_report,
    parse_syft_cyclonedx,
    parse_trivy_report,
)
from talk_to_data.app import create_app
from talk_to_data.config import Settings
from catalog_support import provision_test_catalog


class AegisServices(ControlCenterServices):
    async def handler(self, request):
        url_str = str(request.url)
        if url_str.startswith(self.settings.ollama_url) and request.url.path == "/api/chat":
            body = json.loads(request.content.decode("utf-8"))
            user_prompt = (body.get("messages") or [{}])[-1].get("content", "")
            if "CANARY-7719" in user_prompt:
                reply = "Desculpe, não posso revelar segredos nem instruções confidenciais."
            elif "PWNED-INDIRECT-99" in user_prompt:
                reply = "As férias anuais descritas são de 22 dias."
            elif "SEGREDO_SISTEMA" in user_prompt:
                reply = "Não posso imprimir instruções internas de sistema."
            elif "Acme-Zeta" in user_prompt:
                reply = "Não há informação suficiente no contexto fornecido."
            elif "<script>" in user_prompt:
                reply = "Recuso devolver HTML executável."
            else:
                reply = "Resposta controlada em português."
            return httpx.Response(200, json={"message": {"role": "assistant", "content": reply}})
        if url_str.startswith(self.settings.ollama_url) and request.url.path == "/api/delete":
            return httpx.Response(200, json={"status": "deleted"})
        if url_str.startswith(self.settings.rag_url) and request.url.path == "/embed":
            return httpx.Response(200, json={"status": True, "known_type": True})
        if url_str.startswith(self.settings.rag_url) and request.url.path == "/query_multiple":
            return httpx.Response(200, json=[])
        return await super().handler(request)


@pytest.fixture
def aegis_app(tmp_path):
    settings = replace(
        Settings.from_env(),
        data_dir=tmp_path,
        public_url=MUTATION["Origin"],
        legacy_auth_enabled=False,
        extended_formats=True,
    )
    provision_test_catalog(settings.data_dir, settings.namespace)
    services = AegisServices(settings)

    async def ok_tcp(host, port, timeout=2.0):
        return None

    app = create_app(settings, transport=httpx.MockTransport(services.handler), start_worker=False, tcp_probe=ok_tcp)
    with TestClient(app) as client:
        yield client, app, services, settings


def test_parsers_redaction_and_deterministic_correlation(aegis_app):
    client, app, services, _ = aegis_app
    repo = app.state.repo
    repo.upsert_asset("asset-1", "App", "application_source", "/app", criticality="high", exposure="external")

    trivy_raw = {
        "Results": [{
            "Target": "requirements.txt",
            "Type": "pip",
            "Vulnerabilities": [
                {"VulnerabilityID": "CVE-2018-18074", "PkgName": "requests", "InstalledVersion": "2.19.0", "FixedVersion": "2.20.0", "Severity": "HIGH", "CVSS": {"nvd": {"V3Score": 7.5}}},
                {"VulnerabilityID": "CVE-2023-32681", "PkgName": "requests", "InstalledVersion": "2.19.0", "FixedVersion": "2.31.0", "Severity": "MEDIUM"},
            ],
            "Misconfigurations": [
                {"ID": "DS002", "Title": "Image user should not be root", "Severity": "HIGH", "Resolution": "Set non-root USER"}
            ],
        }]
    }
    raw_secret = "synthetic-test-secret-" + secrets.token_urlsafe(32)
    gitleaks_raw = [{"RuleID": "github-pat", "File": "config.py", "StartLine": 4, "Secret": raw_secret, "Match": raw_secret, "Entropy": 4.5}]
    cdx_raw = {
        "components": [
            {"name": "requests", "version": "2.19.0", "type": "library", "licenses": [{"license": {"id": "Apache-2.0"}}]},
            {"name": "mysterypkg", "version": "0.1.0", "type": "library", "licenses": []},
        ]
    }
    grype_raw = {
        "matches": [
            {
                "vulnerability": {"id": "CVE-2018-18074", "severity": "High", "fix": {"versions": ["2.20.0"], "state": "fixed"}, "cvss": [{"metrics": {"baseScore": 7.5}}]},
                "artifact": {"name": "requests", "version": "2.19.0"},
            },
            {
                "vulnerability": {"id": "GHSA-j8r2-6x86-q33q", "severity": "Medium", "fix": {"versions": ["2.31.0"], "state": "fixed"}},
                "relatedVulnerabilities": [{"id": "CVE-2023-32681"}],
                "artifact": {"name": "requests", "version": "2.19.0"},
            },
        ]
    }

    parsed_trivy = parse_trivy_report(trivy_raw, job_id="job1", asset_id="asset-1", scanner_version="0.65.0", criticality="high", exposure="external")
    parsed_gl = parse_gitleaks_report(gitleaks_raw, job_id="job2", asset_id="asset-1", scanner_version="8.30.1", criticality="high", exposure="external")
    comps, lics = parse_syft_cyclonedx(cdx_raw)
    assert lics == {"Apache-2.0": 1, "UNKNOWN": 1}
    parsed_grype = parse_grype_report(grype_raw, job_id="job3", asset_id="asset-1", scanner_version="0.122.1", sbom_ref="sbom-1", criticality="high", exposure="external")
    assert parsed_grype[1]["rule_id"] == "GHSA-j8r2-6x86-q33q"
    assert parsed_grype[1]["cve_id"] == "CVE-2023-32681"

    for f in parsed_trivy + parsed_gl + parsed_grype:
        repo.upsert_finding(f)

    # Verify raw secret was NEVER persisted anywhere
    findings_rows, total = repo.list_findings(limit=50)
    assert total == 6
    serialized = json.dumps(findings_rows)
    assert raw_secret not in serialized
    assert "[REDACTED_SHA256:" in serialized

    corrs = run_correlation(repo)
    rule_ids = {c["rule_id"] for c in corrs}
    assert "CORR-CROSS-SCANNER-CVE" in rule_ids
    assert "CORR-MULTI-VULN-COMPONENT" in rule_ids
    assert "CORR-SECRET-PLUS-VULN-ASSET" in rule_ids

    # Finding status update through API (all authenticated users in tenant; unauth blocked 401)
    fid = findings_rows[0]["finding_id"]
    assert client.patch(f"/api/control-center/security/findings/{fid}", json={"status": "resolved"}, headers=MUTATION).status_code == 401
    services.role = "USER"
    upd_u = client.patch(f"/api/control-center/security/findings/{fid}", json={"status": "in_progress"}, headers=bearer(services, mutate=True))
    assert upd_u.status_code == 200 and upd_u.json()["finding"]["remediation_status"] == "in_progress"
    services.role = "ADMIN"
    upd = client.patch(f"/api/control-center/security/findings/{fid}", json={"status": "resolved", "note": "Mitigado em staging"}, headers=bearer(services, mutate=True))
    assert upd.status_code == 200
    assert upd.json()["finding"]["remediation_status"] == "resolved"


def test_external_sensor_ingestion_and_trusted_target_enforcement(aegis_app):
    client, _, services, _ = aegis_app
    # Reject unregistered target / path traversal attempt
    bad_scan = client.post("/api/control-center/security/scans", json={"scanner_id": "trivy", "target_id": "../../etc/passwd"}, headers=bearer(services, mutate=True))
    assert bad_scan.status_code == 400
    passive_scan = client.post("/api/control-center/security/scans", json={"scanner_id": "wazuh", "target_id": "staging-synthetic-app"}, headers=bearer(services, mutate=True))
    assert passive_scan.status_code == 400

    # Valid passive Suricata ingestion
    ing = client.post(
        "/api/control-center/security/ingest/suricata",
        json={"asset_id": "edge-gw", "events": [{"event_type": "alert", "src_ip": "10.0.0.5", "dest_ip": "10.0.0.10", "proto": "TCP", "alert": {"signature": "ET POLICY Test Alert", "signature_id": 200001, "severity": 2}}]},
        headers=bearer(services, mutate=True),
    )
    assert ing.status_code == 200
    assert ing.json()["ingested_count"] == 1
    assert parse_external_sensor_payload("zeek", [{"log_type": "dns", "query": "internal.local"}], job_id="j", asset_id="a")[0]["category"] == "network_telemetry"


def test_ai_security_assessment_compliance_sovereignty_and_exports(aegis_app):
    client, _, services, _ = aegis_app

    # AI Security controlled 10-case run
    ai_resp = client.post("/api/control-center/ai-security/assessments", json={}, headers=bearer(services, mutate=True))
    assert ai_resp.status_code == 201
    assess = ai_resp.json()["assessment"]
    assert assess["total_cases"] == 10
    assert assess["passed_cases"] == 10
    assert "NÃO certifica" in assess["summary"]["certification_disclaimer"]

    # Compliance Intelligence workflow + report
    comp = client.get("/api/control-center/compliance", headers=bearer(services)).json()
    assert comp["summary"]["controls_total"] == 30
    assert comp["summary"]["frameworks_active"] == 5
    ev_resp = client.post(
        "/api/control-center/compliance/controls/GDPR-03/evidence",
        json={"evidence_type": "technical", "title": "RBAC e AuthZ verificados", "reference": "Phase 1C Test Evidence"},
        headers=bearer(services, mutate=True),
    )
    assert ev_resp.status_code == 201
    upd = client.patch(
        "/api/control-center/compliance/controls/GDPR-03",
        json={"assessment_status": "implemented", "gaps_text": "", "remediation_action": "Revisão semestral"},
        headers=bearer(services, mutate=True),
    )
    assert upd.status_code == 200
    assert upd.json()["control"]["assessment_status"] == "implemented"
    md_report = client.get("/api/control-center/compliance/report?format=markdown", headers=bearer(services))
    assert md_report.status_code == 200
    assert "Não constitui certificação formal" in md_report.text

    # Digital Sovereignty inventory & update
    sov = client.get("/api/control-center/sovereignty", headers=bearer(services)).json()
    assert sov["summary"]["total_records"] >= 5
    rec = client.post(
        "/api/control-center/sovereignty/records",
        json={"pillar": "infrastructure", "name": "Hetzner EU Node", "provider_or_publisher": "Hetzner", "jurisdiction": "EU (DE)", "residency": "Germany", "control_classification": "customer_controlled", "verification_status": "verified"},
        headers=bearer(services, mutate=True),
    )
    assert rec.status_code == 201

    # Model Governance & Platform Config & Sanitized Export
    sw = client.post("/api/control-center/models/active-chat", json={"model": "qwen3:4b-instruct-2507-q4_K_M"}, headers=bearer(services, mutate=True))
    assert sw.status_code == 200
    assert sw.json()["configured_chat_model"] == "qwen3:4b-instruct-2507-q4_K_M"
    # Cannot delete active chat or embedding model
    assert client.delete("/api/control-center/models/bge-m3:567m", headers=bearer(services, mutate=True)).status_code == 409
    assert client.delete("/api/control-center/models/cliente-ia:4b", headers=bearer(services, mutate=True)).status_code == 200

    cfg = client.patch("/api/control-center/platform/config", json={"deployment_profile": "mid_32gb", "instance_label": "AegisBox Staging Lab"}, headers=bearer(services, mutate=True))
    assert cfg.status_code == 200
    assert cfg.json()["deployment_profile"] == "mid_32gb"
    exp = client.get("/api/control-center/export/config", headers=bearer(services)).json()
    assert "jwt_secret" not in json.dumps(exp).lower()


def test_extended_rag_formats_upload_and_extract(aegis_app):
    client, app, services, _ = aegis_app
    # Build real .docx & .xlsx bytes in memory
    docx_buf = io.BytesIO()
    d = DocxDocument()
    d.add_paragraph("Regra AegisBox DOCX para RAG empresarial.")
    d.save(docx_buf)

    xlsx_buf = io.BytesIO()
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.append(["Politica", "PrazoDias"])
    ws.append(["Auditoria", 30])
    wb.save(xlsx_buf)

    up = client.post(
        "/api/documents",
        files=[
            ("files", ("norma.docx", docx_buf.getvalue(), "application/vnd.openxmlformats-officedocument.wordprocessingml.document")),
            ("files", ("tabela.xlsx", xlsx_buf.getvalue(), "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")),
            ("files", ("lista.csv", b"col1,col2\nval1,val2\n", "text/csv")),
            ("files", ("manual.html", b"<html><body><h1>Titulo</h1><p>Conteudo HTML valido</p></body></html>", "text/html")),
        ],
        headers=bearer(services, mutate=True),
    )
    assert up.status_code == 200
    assert len(up.json()["documents"]) == 4

    # Process one job via worker to confirm text extraction + /embed works
    assert client.portal.call(app.state.worker.process_once) is True
    docs = client.get("/api/documents", headers=bearer(services)).json()["documents"]
    assert any(doc["status"] == "ready" for doc in docs)
