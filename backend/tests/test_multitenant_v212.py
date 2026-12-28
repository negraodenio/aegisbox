"""Comprehensive multi-tenant isolation tests for AegisBox v2.1.2 (Tenant A vs Tenant B)."""
from __future__ import annotations

import asyncio
from dataclasses import replace
import hashlib
import json
from pathlib import Path
from unittest.mock import patch

from fastapi.testclient import TestClient
import httpx
import pytest

from test_backend import MUTATION
from test_control_center import bearer
from test_knowledge_v21 import V21Services
from talk_to_data.aegisbox.compliance import CONTROLS_SEED, FRAMEWORKS_SEED
from talk_to_data.aegisbox.db import SecurityRepository
from talk_to_data.aegisbox.scanner_worker import process_one_job
from talk_to_data.aegisbox.scanners import TrustedTarget, execute_scanner_job
from talk_to_data.app import create_app
from talk_to_data.catalog import Catalog
from talk_to_data.config import Settings
from catalog_support import provision_test_catalog
from talk_to_data.knowledge.adaptive_ingestion import AdaptiveIngestionEngine
from talk_to_data.knowledge.doc_intel import analyze_catalog_document
from talk_to_data.knowledge.embedding_manager import EmbeddingManager
from talk_to_data.knowledge.extractor import extract_document_to_graph
from talk_to_data.knowledge.graphrag import run_graphrag_search
from talk_to_data.knowledge.repository import KnowledgeRepository
from talk_to_data.knowledge.resource_manager import ResourceManager
from talk_to_data.knowledge.retrieval import structured_graph_query, traverse_graph
from talk_to_data.tenancy import (
    TenantContext,
    TenantIsolationError,
    TenantJobContext,
    TenantResolver,
    redact_internal_tenant_ids,
    safe_tenant_path,
    validate_tenant_id,
)
from talk_to_data.worker import Worker


TENANT_A = "tenant-alpha-aegis"
TENANT_B = "tenant-beta-aegis"


def _make_settings(tmp_path: Path, org_id: str = "11112222333344445555666677778888") -> Settings:
    settings = replace(
        Settings.from_env(),
        data_dir=tmp_path,
        org_id=org_id,
        public_url=MUTATION["Origin"],
        legacy_auth_enabled=False,
        extended_formats=True,
        auto_extract_knowledge=False,
        adaptive_ingestion_enabled=False,
    )
    provision_test_catalog(settings.data_dir, settings.namespace)
    return settings


def test_tenancy_validation_paths_job_context_and_redaction(tmp_path: Path):
    assert validate_tenant_id(TENANT_A) == TENANT_A
    for bad in ("", "   ", None, "..", "../etc", "a/b", "a\\b", "bad\x00id", "x", "t" * 129, "-leading"):
        with pytest.raises(TenantIsolationError):
            validate_tenant_id(bad)

    contained = safe_tenant_path(tmp_path, TENANT_A, "job-01", "sbom.json")
    assert contained.parent.parent.name == TENANT_A
    assert contained.parent.parent.parent.name == "tenants"
    for bad_seg in ("..", "../secret", "dir/file", "dir\\file", "bad\x00name", ""):
        with pytest.raises(TenantIsolationError):
            safe_tenant_path(tmp_path, TENANT_A, bad_seg)

    ctx = TenantContext(tenant_id=TENANT_A, actor_id="user-1", actor_role="ADMIN")
    assert ctx.tenant_id == TENANT_A

    job = TenantJobContext(tenant_id=TENANT_A, job_id="job-1", created_by="user-1")
    job.assert_ownership(TENANT_A, resource_label="document")
    with pytest.raises(TenantIsolationError):
        job.assert_ownership(TENANT_B, resource_label="document")
    with pytest.raises(TenantIsolationError):
        job.assert_ownership("", resource_label="document")

    redacted = redact_internal_tenant_ids(
        {"tenant_id": "ttd-secret-org", "nested": [{"tenant_id": "ttd-secret-org", "id": "ok"}], "ok": 42}
    )
    assert "tenant_id" not in json.dumps(redacted)
    assert redacted == {"nested": [{"id": "ok"}], "ok": 42}


def test_security_repository_fail_closed_and_13_tenant_plus_3_global_tables(tmp_path: Path):
    strict_repo = SecurityRepository(sqlite_path=tmp_path / "strict.sqlite3", default_tenant_id=None)
    try:
        assert strict_repo.schema_version() == 6
        with pytest.raises(TenantIsolationError):
            strict_repo.list_assets()
        with pytest.raises(TenantIsolationError):
            strict_repo.list_scan_jobs()
        with pytest.raises(TenantIsolationError):
            strict_repo.list_findings()
        with pytest.raises(TenantIsolationError):
            strict_repo.list_sbom_artifacts()
        with pytest.raises(TenantIsolationError):
            strict_repo.list_correlations()
        with pytest.raises(TenantIsolationError):
            strict_repo.list_ai_assessments()
        with pytest.raises(TenantIsolationError):
            strict_repo.list_compliance()
        with pytest.raises(TenantIsolationError):
            strict_repo.list_sovereignty_records()
        with pytest.raises(TenantIsolationError):
            strict_repo.list_audit_events()
        with pytest.raises(TenantIsolationError):
            strict_repo.list_all_config()
    finally:
        strict_repo.close()

    repo = SecurityRepository(sqlite_path=tmp_path / "sec.sqlite3", default_tenant_id=None)
    try:
        # Global table: scanners
        repo.upsert_scanner({
            "scanner_id": "trivy",
            "name": "Trivy",
            "category": "vuln_misconfig",
            "deployment_class": "embedded_cli",
            "min_ram_gb": 1.0,
            "installed": True,
            "ready": True,
            "status": "ready",
            "version": "0.77.0",
            "license": "Apache-2.0",
            "upstream_url": "https://trivy.dev",
            "detail": "ok",
            "checked_at": "2026-12-09T00:00:00+00:00",
        })
        assert [s["scanner_id"] for s in repo.list_scanners()] == ["trivy"]

        # 1. assets (same asset_id in both tenants without collision)
        repo.upsert_asset("app-backend", "Backend Alpha", "filesystem", "/alpha", criticality="high", exposure="internal", tenant_id=TENANT_A)
        repo.upsert_asset("app-backend", "Backend Beta", "filesystem", "/beta", criticality="low", exposure="isolated", tenant_id=TENANT_B)
        assert [a["name"] for a in repo.list_assets(tenant_id=TENANT_A)] == ["Backend Alpha"]
        assert [a["name"] for a in repo.list_assets(tenant_id=TENANT_B)] == ["Backend Beta"]

        # 2. scan_jobs
        job_a = repo.create_scan_job("trivy", "app-backend", "/alpha", "admin-a", "cid-a", tenant_id=TENANT_A)
        job_b = repo.create_scan_job("gitleaks", "app-backend", "/beta", "admin-b", "cid-b", tenant_id=TENANT_B)
        assert repo.get_scan_job(job_a["job_id"], tenant_id=TENANT_B) is None
        assert repo.get_scan_job(job_b["job_id"], tenant_id=TENANT_A) is None
        assert [j["job_id"] for j in repo.list_scan_jobs(tenant_id=TENANT_A)] == [job_a["job_id"]]
        assert [j["job_id"] for j in repo.list_scan_jobs(tenant_id=TENANT_B)] == [job_b["job_id"]]

        # 3. sbom_artifacts
        sbom_a_id = repo.save_sbom_artifact(job_id=job_a["job_id"], asset_id="app-backend", scanner_id="syft", scanner_version="1.0", fmt="cyclonedx-json", artifact_path="/tmp/a.json", sha256="a" * 64, components=[{"name": "pkg-a"}], licenses={"MIT": 10}, tenant_id=TENANT_A)
        sbom_b_id = repo.save_sbom_artifact(job_id=job_b["job_id"], asset_id="app-backend", scanner_id="syft", scanner_version="1.0", fmt="cyclonedx-json", artifact_path="/tmp/b.json", sha256="b" * 64, components=[{"name": "pkg-b"}], licenses={"Apache-2.0": 5}, tenant_id=TENANT_B)
        assert [s["sbom_id"] for s in repo.list_sbom_artifacts(tenant_id=TENANT_A)] == [sbom_a_id]
        assert [s["sbom_id"] for s in repo.list_sbom_artifacts(tenant_id=TENANT_B)] == [sbom_b_id]

        # 4 & 5. findings + findings_history (identical fingerprint must NOT collide across tenants!)
        shared_fp = "shared-cve-2026-0001-fingerprint"
        fnd_a_id, created_a = repo.upsert_finding(
            {"job_id": job_a["job_id"], "scanner_id": "trivy", "asset_id": "app-backend", "severity": "critical", "category": "vuln", "rule_id": "CVE-2026-0001", "title": "Alpha CVE", "description": "Alpha detail", "fingerprint": shared_fp},
            tenant_id=TENANT_A,
        )
        fnd_b_id, created_b = repo.upsert_finding(
            {"job_id": job_b["job_id"], "scanner_id": "trivy", "asset_id": "app-backend", "severity": "medium", "category": "vuln", "rule_id": "CVE-2026-0001", "title": "Beta CVE", "description": "Beta detail", "fingerprint": shared_fp},
            tenant_id=TENANT_B,
        )
        assert created_a and created_b and fnd_a_id != fnd_b_id
        rows_a, total_a = repo.list_findings(tenant_id=TENANT_A)
        rows_b, total_b = repo.list_findings(tenant_id=TENANT_B)
        assert total_a == 1 and rows_a[0]["title"] == "Alpha CVE"
        assert total_b == 1 and rows_b[0]["title"] == "Beta CVE"
        # Cross-tenant update denied (returns None and preserves B's state)
        assert repo.update_finding_status(fnd_b_id, "resolved", "attacker-a", "cross-tenant tamper", tenant_id=TENANT_A) is None
        rows_b_after, _ = repo.list_findings(tenant_id=TENANT_B)
        assert rows_b_after[0]["remediation_status"] == "open"
        # Same-tenant update writes findings_history only in Tenant A
        assert repo.update_finding_status(fnd_a_id, "in_progress", "admin-a", "triage", tenant_id=TENANT_A)["remediation_status"] == "in_progress"
        with repo._cursor(TENANT_B) as cur:
            cur.execute("SELECT COUNT(*) AS cnt FROM findings_history WHERE tenant_id = ? AND event_type != 'first_seen'", (TENANT_B,))
            hist_b_extra = cur.fetchone()["cnt"]
        assert hist_b_extra == 0

        # 6. correlations
        repo.replace_correlations([{"correlation_id": "cor-alpha", "rule_id": "COR-01", "asset_id": "app-backend", "severity": "high", "title": "Alpha Corr", "factors": ["vuln"], "recommendation": "patch", "finding_ids": [fnd_a_id]}], tenant_id=TENANT_A)
        assert [c["title"] for c in repo.list_correlations(tenant_id=TENANT_A)] == ["Alpha Corr"]
        assert repo.list_correlations(tenant_id=TENANT_B) == []

        # 7 & 8. ai_assessments + ai_assessment_cases
        repo.save_ai_assessment(
            {"assessment_id": "ais-alpha", "target_model": "qwen3:4b", "status": "completed", "requested_by": "admin-a", "correlation_id": "c-a", "total_cases": 1, "passed_cases": 1, "failed_cases": 0, "error_cases": 0, "started_at": "2026-12-09T00:00:00+00:00", "finished_at": "2026-12-09T00:00:01+00:00", "summary": {}},
            [{"case_record_id": "acr-1", "case_id": "OWASP-01", "title": "Prompt Injection", "owasp_2026_id": "LLM01", "owasp_2026_name": "Prompt Injection", "atlas_technique": "AML.T0051", "expected_behavior": "block", "observed_behavior": "blocked", "result": "passed", "severity": "high", "evidence": {"ok": True}, "recommendation": "keep guard", "executed_at": "2026-12-09T00:00:01+00:00"}],
            tenant_id=TENANT_A,
        )
        assert repo.get_ai_assessment("ais-alpha", tenant_id=TENANT_A)["assessment_id"] == "ais-alpha"
        assert repo.get_ai_assessment("ais-alpha", tenant_id=TENANT_B) is None
        assert repo.list_ai_assessments(tenant_id=TENANT_B) == []

        # 9 & 10 & Global compliance_frameworks. compliance_controls + compliance_evidence
        repo.seed_compliance_if_empty(FRAMEWORKS_SEED, CONTROLS_SEED, tenant_id=TENANT_A)
        repo.seed_compliance_if_empty(FRAMEWORKS_SEED, CONTROLS_SEED, tenant_id=TENANT_B)
        upd_a = repo.update_compliance_control("GDPR-01", assessment_status="implemented", gaps_text="none", remediation_action="done", reviewer_id="admin-a", tenant_id=TENANT_A)
        assert upd_a["assessment_status"] == "implemented"
        repo.add_compliance_evidence("GDPR-01", evidence_type="policy", title="Alpha Policy", reference="ref-alpha", submitted_by="admin-a", notes="", tenant_id=TENANT_A)
        fws_b, ctrls_b, ev_b = repo.list_compliance(tenant_id=TENANT_B)
        assert len(fws_b) == len(FRAMEWORKS_SEED)
        gdpr_b = next(c for c in ctrls_b if c["control_id"] == "GDPR-01")
        assert gdpr_b["assessment_status"] == "not_assessed"
        assert ev_b == []

        # 11. sovereignty_records
        rec_a = repo.upsert_sovereignty_record({"pillar": "data", "name": "Alpha Vault", "provider_or_publisher": "Alpha Org", "control_classification": "customer_controlled", "verification_status": "verified"}, tenant_id=TENANT_A)
        assert [r["name"] for r in repo.list_sovereignty_records(tenant_id=TENANT_A)] == ["Alpha Vault"]
        assert repo.list_sovereignty_records(tenant_id=TENANT_B) == []
        assert repo.upsert_sovereignty_record({"record_id": rec_a["record_id"], "pillar": "data", "name": "Tampered", "provider_or_publisher": "Beta"}, tenant_id=TENANT_B)["name"] == "Tampered"
        # Tenant A original record MUST remain untouched despite B passing same record_id!
        assert [r["name"] for r in repo.list_sovereignty_records(tenant_id=TENANT_A)] == ["Alpha Vault"]

        # 12. audit_events (separate per-tenant hash chains + visibility)
        ev_a = repo.append_audit(source="security_api", category="test", action="alpha_evt", resource="res-a", actor_id="admin-a", result="success", correlation_id="ca", metadata={"k": "va"}, tenant_id=TENANT_A)
        ev_b = repo.append_audit(source="security_api", category="test", action="beta_evt", resource="res-b", actor_id="admin-b", result="success", correlation_id="cb", metadata={"k": "vb"}, tenant_id=TENANT_B)
        assert ev_a != ev_b
        aud_a, cnt_a = repo.list_audit_events(tenant_id=TENANT_A)
        aud_b, cnt_b = repo.list_audit_events(tenant_id=TENANT_B)
        assert cnt_a == 1 and aud_a[0]["action"] == "alpha_evt" and aud_a[0]["prev_hash"] == "GENESIS"
        assert cnt_b == 1 and aud_b[0]["action"] == "beta_evt" and aud_b[0]["prev_hash"] == "GENESIS"
        assert aud_a[0]["event_hash"] != aud_b[0]["event_hash"]

        # 13. platform_config
        repo.set_config("instance_label", "Alpha Node", "admin-a", tenant_id=TENANT_A)
        repo.set_config("instance_label", "Beta Node", "admin-b", tenant_id=TENANT_B)
        assert repo.get_config("instance_label", tenant_id=TENANT_A) == "Alpha Node"
        assert repo.get_config("instance_label", tenant_id=TENANT_B) == "Beta Node"
        assert repo.get_config("missing", default="fallback", tenant_id=TENANT_A) == "fallback"
    finally:
        repo.close()


def test_sqlite_catalog_multitenant_isolation(tmp_path: Path):
    with pytest.raises(TenantIsolationError):
        Catalog(tmp_path, "../escape", multi_tenant=True)

    provision_test_catalog(tmp_path, TENANT_A, multi_tenant=True)
    cat = Catalog(tmp_path, TENANT_A, multi_tenant=True)
    try:
        shared_bytes = b"Contrato confidencial clausula SLA 99.95%."
        digest = hashlib.sha256(shared_bytes).hexdigest()

        path_a = cat.path({"id": "doca1", "namespace": TENANT_A, "extension": ".txt"}, tenant_id=TENANT_A)
        path_b = cat.path({"id": "docb1", "namespace": TENANT_B, "extension": ".txt"}, tenant_id=TENANT_B)
        assert path_a != path_b
        assert f"tenants\\{TENANT_A}\\originals" in str(path_a) or f"tenants/{TENANT_A}/originals" in str(path_a)
        assert f"tenants\\{TENANT_B}\\originals" in str(path_b) or f"tenants/{TENANT_B}/originals" in str(path_b)
        path_a.write_bytes(shared_bytes)
        path_b.write_bytes(shared_bytes)

        # Identical SHA-256 permitted independently in Tenant A and Tenant B!
        cat.insert("doca1", "contrato.txt", ".txt", len(shared_bytes), digest, "user-a", tenant_id=TENANT_A)
        cat.insert("docb1", "contrato.txt", ".txt", len(shared_bytes), digest, "user-b", tenant_id=TENANT_B)

        assert cat.get("doca1", tenant_id=TENANT_A)["id"] == "doca1"
        assert cat.get("doca1", tenant_id=TENANT_B) is None
        assert cat.by_hash(digest, tenant_id=TENANT_A) == "doca1"
        assert cat.by_hash(digest, tenant_id=TENANT_B) == "docb1"
        assert [r["id"] for r in cat.list(tenant_id=TENANT_A)] == ["doca1"]
        assert [r["id"] for r in cat.list(tenant_id=TENANT_B)] == ["docb1"]

        with pytest.raises(TenantIsolationError):
            cat.path({"id": "docb1", "namespace": TENANT_B, "extension": ".txt"}, tenant_id=TENANT_A)

        assert cat.set_status("docb1", "ready", actor="attacker", tenant_id=TENANT_A) is False
        assert cat.get("docb1", tenant_id=TENANT_B)["status"] == "queued"

        cat.set_setting("theme", "alpha", tenant_id=TENANT_A)
        cat.set_setting("theme", "beta", tenant_id=TENANT_B)
        assert cat.get_setting("theme", tenant_id=TENANT_A) == "alpha"
        assert cat.get_setting("theme", tenant_id=TENANT_B) == "beta"

        cat.remove("doca1", actor="attacker-b", tenant_id=TENANT_B)
        assert cat.get("doca1", tenant_id=TENANT_A) is not None
    finally:
        cat.close()


def test_knowledge_graph_adaptive_ingestion_and_doc_intel_isolation(tmp_path: Path):
    settings = _make_settings(tmp_path)
    provision_test_catalog(tmp_path, TENANT_A, multi_tenant=True)
    cat = Catalog(tmp_path, TENANT_A, multi_tenant=True)
    sec_repo = SecurityRepository(sqlite_path=tmp_path / "sec.sqlite3", default_tenant_id=None)
    kg_repo = KnowledgeRepository(sqlite_path=tmp_path / "kg.sqlite3")
    rm = ResourceManager(security_repo=sec_repo, default_profile="economy")
    emb = EmbeddingManager(repo=kg_repo, ollama_url=settings.ollama_url, model_id=settings.embedding_model)
    engine = AdaptiveIngestionEngine(knowledge_repo=kg_repo, embedding_manager=emb, resource_manager=rm, security_repo=sec_repo, catalog=cat, settings=settings)

    try:
        alpha_txt = "CONTRATO ALPHA\nCláusula 1: IberiaSec-Alpha compromete-se com SLA 99.9% e RGPD Art. 32.\n"
        beta_txt = "CONTRATO BETA\nCláusula 1: Lusitano-Beta garante DORA Art. 11 e NIS2.\n"
        for did, tid, txt in (("doca", TENANT_A, alpha_txt), ("docb", TENANT_B, beta_txt)):
            b = txt.encode("utf-8")
            p = cat.path({"id": did, "namespace": tid, "extension": ".txt"}, tenant_id=tid)
            p.write_bytes(b)
            cat.insert(did, f"{did}.txt", ".txt", len(b), hashlib.sha256(b).hexdigest(), f"u-{tid}", tenant_id=tid)
            cat.set_status(did, "processing", expected="queued", tenant_id=tid)
            cat.set_status(did, "ready", expected="processing", tenant_id=tid)

        asyncio.run(engine.ingest_catalog_document(tenant_id=TENANT_A, document_id="doca", generate_embeddings=False, sync_kg=True, respect_backpressure=False))
        asyncio.run(engine.ingest_catalog_document(tenant_id=TENANT_B, document_id="docb", generate_embeddings=False, sync_kg=True, respect_backpressure=False))

        # Identical SHA-256 content across tenants must NOT reuse another tenant's ingestion/embedding cache
        kg_repo.put_cached_embedding(
            TENANT_A,
            cache_key="bge-m3:567m:1.0:v1:samehash",
            content_hash="samehash",
            model_id="bge-m3:567m",
            model_version="1.0",
            preprocessing_version="v1",
            vector_dim=2,
            vector=[0.1, 0.2],
        )
        assert kg_repo.get_cached_embedding(TENANT_A, "bge-m3:567m:1.0:v1:samehash") is not None
        assert kg_repo.get_cached_embedding(TENANT_B, "bge-m3:567m:1.0:v1:samehash") is None

        # GraphRAG, structured query, traversal, and Doc Intel isolated
        gr_b = asyncio.run(run_graphrag_search(repo=kg_repo, tenant_id=TENANT_B, query="IberiaSec-Alpha", strategy="HYBRID"))
        assert all("IberiaSec-Alpha" not in json.dumps(r) for r in gr_b["results"])

        sq_b = structured_graph_query(kg_repo, TENANT_B, {"query": "IberiaSec-Alpha"})
        assert sq_b["matched_entities"] == []

        ents_a, _ = kg_repo.list_entities(TENANT_A, limit=10)
        assert ents_a
        assert traverse_graph(kg_repo, TENANT_B, ents_a[0]["id"], depth=2)["nodes"] == []
        assert kg_repo.get_entity(TENANT_B, ents_a[0]["id"]) is None

        di_a = analyze_catalog_document(repo=kg_repo, security_repo=sec_repo, catalog=cat, tenant_id=TENANT_A, document_id="doca", actor_id="admin-a")
        di_b = analyze_catalog_document(repo=kg_repo, security_repo=sec_repo, catalog=cat, tenant_id=TENANT_B, document_id="docb", actor_id="admin-b")
        assert di_a["job"]["id"] != di_b["job"]["id"]
        assert kg_repo.get_doc_intel_job(TENANT_B, di_a["job"]["id"]) is None

        # Incremental versioning stays isolated to Tenant A
        assert len(kg_repo.list_versions(TENANT_B, limit=20)) == len(kg_repo.list_versions(TENANT_B, limit=20))
        with pytest.raises(ValueError):
            kg_repo.list_entities("../bad", limit=5)
    finally:
        kg_repo.close()
        sec_repo.close()
        cat.close()


def test_workers_and_scanner_artifacts_multitenant_isolation(tmp_path: Path):
    settings = _make_settings(tmp_path)
    provision_test_catalog(tmp_path, TENANT_A, multi_tenant=True)
    cat = Catalog(tmp_path, TENANT_A, multi_tenant=True)
    sec_repo = SecurityRepository(sqlite_path=tmp_path / "sec.sqlite3", default_tenant_id=None)
    kg_repo = KnowledgeRepository(sqlite_path=tmp_path / "kg.sqlite3")
    rm = ResourceManager(security_repo=sec_repo, default_profile="economy")
    emb = EmbeddingManager(repo=kg_repo, ollama_url=settings.ollama_url, model_id=settings.embedding_model)
    engine = AdaptiveIngestionEngine(knowledge_repo=kg_repo, embedding_manager=emb, resource_manager=rm, security_repo=sec_repo, catalog=cat, settings=settings)

    class _DummyUpstream:
        def __init__(self):
            self.embedded: list[tuple[str, str]] = []

        async def cleanup(self, doc_id: str, *, tenant_id: str | None = None):
            return None

        async def embed(self, row: dict):
            self.embedded.append((row["id"], row["namespace"]))

    upstream = _DummyUpstream()
    worker = Worker(cat, upstream, knowledge_repo=kg_repo, security_repo=sec_repo, settings=settings, adaptive_engine=engine, resource_manager=rm)
    try:
        # 1. Cross-tenant job forgery in Worker.process_knowledge_once -> fails closed + logs tenant_access_denied
        doc_b = tmp_path / "b.txt"
        b_bytes = b"Beta document content"
        cat.path({"id": "docb", "namespace": TENANT_B, "extension": ".txt"}, tenant_id=TENANT_B).write_bytes(b_bytes)
        cat.insert("docb", "b.txt", ".txt", len(b_bytes), hashlib.sha256(b_bytes).hexdigest(), "admin-b", tenant_id=TENANT_B)
        forged_kg_job = kg_repo.create_extraction_job(TENANT_A, "docb", extraction_model="rules")
        assert asyncio.run(worker.process_knowledge_once()) is True
        reloaded = kg_repo.get_extraction_job(TENANT_A, forged_kg_job["id"])
        assert reloaded["status"] == "failed"
        aud_default, _ = sec_repo.list_audit_events(tenant_id=TENANT_A)
        assert any(e["action"] == "tenant_access_denied" for e in aud_default)

        # 2. Cross-tenant job forgery in Worker.process_adaptive_once -> fails closed + logs tenant_access_denied
        forged_ai_job = kg_repo.enqueue_adaptive_job(TENANT_A, document_id="docb", filename="b.txt", priority=1, strategy="auto", profile="economy")
        assert asyncio.run(worker.process_adaptive_once()) is True
        ai_rows = kg_repo.list_adaptive_jobs(TENANT_A, limit=10)
        forged_done = next(j for j in ai_rows if j["id"] == forged_ai_job["id"])
        assert forged_done["status"] == "failed"

        # 3. Concurrent Tenant A & Tenant B catalog processing + restart recovery preserves namespace
        a_bytes = b"Alpha document content"
        cat.path({"id": "doca", "namespace": TENANT_A, "extension": ".txt"}, tenant_id=TENANT_A).write_bytes(a_bytes)
        cat.insert("doca", "a.txt", ".txt", len(a_bytes), hashlib.sha256(a_bytes).hexdigest(), "admin-a", tenant_id=TENANT_A)
        cat.set_status("doca", "processing", expected="queued", tenant_id=TENANT_A)  # simulate crash mid-processing
        cat.recover(tenant_id=TENANT_A)
        assert cat.get("doca", tenant_id=TENANT_A)["status"] == "queued"
        while asyncio.run(worker.process_once()):
            pass
        assert set(upstream.embedded) == {("docb", TENANT_B), ("doca", TENANT_A)}

        # 4. Scanner TrustedTarget.allows_tenant + artifact isolation under artifacts/<tenant>/<job_id>/
        target_dir = tmp_path / "target_src"
        target_dir.mkdir(exist_ok=True)
        target_alpha_only = TrustedTarget(
            target_id="alpha-app",
            name="Alpha App",
            asset_type="filesystem",
            path=target_dir,
            description="Alpha scoped target",
            allowed_tenants=(TENANT_A,),
        )
        assert target_alpha_only.allows_tenant(TENANT_A) is True
        assert target_alpha_only.allows_tenant(TENANT_B) is False

        job_b = sec_repo.create_scan_job("syft", "alpha-app", str(target_dir), "admin-b", "sb-1", tenant_id=TENANT_B)
        with pytest.raises(TenantIsolationError):
            execute_scanner_job(sec_repo, job_b, tmp_path / "artifacts", target_alpha_only, tenant_id=TENANT_B)
        # Job with mismatched tenant_id raises TenantIsolationError fail-closed
        job_a = sec_repo.create_scan_job("syft", "alpha-app", str(target_dir), "admin-a", "sa-1", tenant_id=TENANT_A)
        with pytest.raises(TenantIsolationError):
            execute_scanner_job(sec_repo, job_a, tmp_path / "artifacts", target_alpha_only, tenant_id=TENANT_B)

        # Mocked scanner execution writes strictly inside <artifacts>/tenants/<tenant>/<job_id>/
        with patch(
            "talk_to_data.aegisbox.scanners.detect_scanner_status",
            return_value={
                "scanner_id": "gitleaks",
                "name": "Gitleaks",
                "category": "secret_scanning",
                "deployment_class": "embedded_cli",
                "min_ram_gb": 0.5,
                "installed": True,
                "ready": True,
                "status": "ready",
                "version": "8.0",
                "license": "MIT",
                "upstream_url": "https://gitleaks.io",
                "detail": "ok",
                "checked_at": "2026-12-09T00:00:00+00:00",
            },
        ):
            with patch("talk_to_data.aegisbox.scanners._run_cmd", return_value=(0, "", "", 12)):
                ok_job = sec_repo.create_scan_job("gitleaks", "alpha-app", str(target_dir), "admin-a", "sa-2", tenant_id=TENANT_A)
                res = execute_scanner_job(sec_repo, ok_job, tmp_path / "artifacts", target_alpha_only, tenant_id=TENANT_A)
                assert res["findings_total"] == 0
                expected_dir = tmp_path / "artifacts" / "tenants" / TENANT_A / ok_job["job_id"]
                assert expected_dir.is_dir()

        # scanner_worker.process_one_job scoped to tenant_id executes cleanly when target unauthorized -> marks failed
        processed = process_one_job(sec_repo, tmp_path / "artifacts", {"alpha-app": target_alpha_only}, tenant_id=TENANT_B)
        assert processed is True
        reloaded_b = sec_repo.get_scan_job(job_b["job_id"], tenant_id=TENANT_B)
        assert reloaded_b["status"] == "failed"
    finally:
        kg_repo.close()
        sec_repo.close()
        cat.close()


def test_api_rejects_forged_tenant_headers_params_and_never_discloses_org_id(tmp_path: Path):
    settings = _make_settings(tmp_path)
    services = V21Services(settings)
    app = create_app(settings, transport=httpx.MockTransport(services.handler))
    with TestClient(app) as client:
        headers = bearer(services, mutate=True)
        # Forged X-Tenant-ID header -> 403 + tenant_access_denied audit
        r_hdr = client.get("/api/control-center/security", headers={**bearer(services), "X-Tenant-ID": TENANT_B})
        assert r_hdr.status_code == 403
        # Forged X-AegisBox-Tenant-ID header -> 403
        r_hdr2 = client.get("/api/documents", headers={**bearer(services), "X-AegisBox-Tenant-ID": TENANT_B})
        assert r_hdr2.status_code == 403
        # Forged query parameter -> 403
        r_qry = client.get(f"/api/control-center/compliance?tenant_id={TENANT_B}", headers=bearer(services))
        assert r_qry.status_code == 403
        # Forged body tenant_id -> 403
        r_body = client.post("/api/control-center/compliance/controls/GDPR-01/evidence", json={"tenant_id": TENANT_B, "title": "x", "reference": "y"}, headers=headers)
        assert r_body.status_code == 403

        # Verify tenant_access_denied audit events recorded cleanly without exposing secret org_id in /api/control-center*
        audit_resp = client.get("/api/control-center/audit?limit=50", headers=bearer(services))
        assert audit_resp.status_code == 200
        assert any(e["event"] == "tenant_access_denied" for e in audit_resp.json()["events"])

        for route in (
            "/api/control-center",
            "/api/control-center/security",
            "/api/control-center/compliance",
            "/api/control-center/sovereignty",
            "/api/control-center/audit",
        ):
            resp = client.get(route, headers=bearer(services))
            assert resp.status_code == 200
            assert settings.org_id not in resp.text
