"""AegisBox v2.1.3 Independent Multi-Tenant Security Assurance Test Suite."""
from __future__ import annotations

import asyncio
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
import hashlib
import json
from pathlib import Path
from unittest.mock import patch

from fastapi.testclient import TestClient
import httpx
import jwt
import pytest

from catalog_support import provision_test_catalog
from test_backend import MUTATION
from talk_to_data.aegisbox.audit_verifier import (
    verify_audit_chain_rows,
    verify_repository_audit_chain,
)
from talk_to_data.aegisbox.db import SecurityRepository
from talk_to_data.aegisbox.scanner_worker import _configured_default_tenant, process_one_job
from talk_to_data.aegisbox.scanners import TrustedTarget
from talk_to_data.app import create_app
from talk_to_data.catalog import Catalog
from talk_to_data.config import Settings
from talk_to_data.tenancy import TenantIsolationError, redact_internal_tenant_ids
from talk_to_data.upstream import Upstream
from talk_to_data.worker import Worker


TENANT_A = "tenant-assure-a"
TENANT_B = "tenant-assure-b"


def _settings(tmp_path: Path, *, strict_membership: bool = False, multi_tenant: bool = True) -> Settings:
    settings = replace(
        Settings.from_env(),
        data_dir=tmp_path,
        org_id="aaaabbbbccccddddeeeeffff11112222",
        public_url=MUTATION["Origin"],
        legacy_auth_enabled=False,
        extended_formats=True,
        auto_extract_knowledge=False,
        adaptive_ingestion_enabled=False,
        tenancy_mode="multi-tenant" if multi_tenant else "single-tenant",
        strict_tenant_membership=strict_membership,
    )
    provision_test_catalog(settings.data_dir, settings.namespace, multi_tenant=multi_tenant)
    if multi_tenant:
        provision_test_catalog(settings.data_dir, TENANT_A, multi_tenant=multi_tenant)
        provision_test_catalog(settings.data_dir, TENANT_B, multi_tenant=multi_tenant)
    return settings


def _seed_membership(repo: SecurityRepository, user_id: str, tenant_id: str, role: str = "USER", status: str = "active"):
    with repo._cursor(require_tenant=False) as cur:
        cur.execute(
            "INSERT OR REPLACE INTO tenant_memberships(user_id, tenant_id, role, status, created_at) VALUES (?,?,?,?,?)",
            (user_id, tenant_id, role, status, "2026-12-14T00:00:00Z"),
        )


def test_strict_membership_trust_chain_revocation_and_gateway_isolation(tmp_path: Path):
    settings = _settings(tmp_path, strict_membership=True, multi_tenant=True)
    uid_a1 = "6750000000000000000000a1"
    uid_b1 = "6750000000000000000000b1"
    uid_orphan = "6750000000000000000000e1"
    uid_revoked = "6750000000000000000000f1"
    users_by_token = {
        "Bearer tok-a1": {"_id": uid_a1, "role": "ADMIN"},
        "Bearer tok-b1": {"_id": uid_b1, "role": "ADMIN"},
        "Bearer tok-orphan": {"_id": uid_orphan, "role": "ADMIN"},
        "Bearer tok-revoked": {"_id": uid_revoked, "role": "ADMIN"},
    }

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/api/user":
            auth = request.headers.get("authorization", "")
            user = users_by_token.get(auth)
            if not user:
                return httpx.Response(401, json={"message": "Unauthorized"})
            return httpx.Response(200, json=user)
        return httpx.Response(200, json={"status": "UP", "models": []})

    app = create_app(settings, transport=httpx.MockTransport(handler), start_worker=False)
    captured_asks: list[dict] = []

    async def fake_ask(question: str, *, tenant_id: str | None = None, user_id: str | None = None):
        captured_asks.append({"question": question, "tenant_id": tenant_id, "user_id": user_id})
        return {"answer": f"scoped:{tenant_id}", "citations": [], "retrieval_count": 0}

    with TestClient(app) as client:
        repo: SecurityRepository = app.state.repo
        _seed_membership(repo, uid_a1, TENANT_A, "ADMIN", "active")
        _seed_membership(repo, uid_b1, TENANT_B, "ADMIN", "active")
        _seed_membership(repo, uid_revoked, TENANT_A, "ADMIN", "revoked")

        # Unmapped & revoked users fail closed with 403 in strict mode
        assert client.get("/api/control-center", headers={"Authorization": "Bearer tok-orphan"}).status_code == 403
        assert client.get("/api/control-center", headers={"Authorization": "Bearer tok-revoked"}).status_code == 403

        # Forged header/query tenant override fails closed with 403 and does not read Tenant B
        r_forged = client.get(
            f"/api/control-center?tenant_id={TENANT_B}",
            headers={"Authorization": "Bearer tok-a1", "x-tenant-id": TENANT_B},
        )
        assert r_forged.status_code == 403

        # Seed scan job only in Tenant A; verify B cannot see it and response redacts internal IDs
        created_job = repo.create_scan_job("syft", "asset-a1", "src://a", uid_a1, "corr-a1", tenant_id=TENANT_A)
        ov_a = client.get("/api/control-center", headers={"Authorization": "Bearer tok-a1"})
        ov_b = client.get("/api/control-center", headers={"Authorization": "Bearer tok-b1"})
        assert ov_a.status_code == 200 and ov_b.status_code == 200
        dumped_a = json.dumps(ov_a.json())
        assert TENANT_A not in dumped_a and TENANT_B not in dumped_a
        assert settings.org_id not in dumped_a
        sec_a = client.get("/api/control-center/security", headers={"Authorization": "Bearer tok-a1"}).json()
        sec_b = client.get("/api/control-center/security", headers={"Authorization": "Bearer tok-b1"}).json()
        assert any(j["job_id"] == created_job["job_id"] for j in sec_a["jobs"])
        assert not any(j["job_id"] == created_job["job_id"] for j in sec_b["jobs"])

        # Dynamic membership revocation takes effect immediately
        _seed_membership(repo, uid_a1, TENANT_A, "ADMIN", "revoked")
        assert client.get("/api/control-center", headers={"Authorization": "Bearer tok-a1"}).status_code == 403
        _seed_membership(repo, uid_a1, TENANT_A, "ADMIN", "active")

        # /v1/chat/completions uses server-resolved tenant_id from gateway_user (never fallback when strict)
        with patch.object(app.state.upstream, "ask", side_effect=fake_ask):
            gw_resp = client.post(
                "/v1/chat/completions",
                headers={"Authorization": f"Bearer {settings.service_key}", "X-TTD-User-ID": uid_a1},
                json={"model": settings.gateway_model, "messages": [{"role": "user", "content": "Qual o SLA?"}]},
            )
            assert gw_resp.status_code == 200
            assert captured_asks[-1]["tenant_id"] == TENANT_A

            gw_orphan = client.post(
                "/v1/chat/completions",
                headers={"Authorization": f"Bearer {settings.service_key}", "X-TTD-User-ID": uid_orphan},
                json={"model": settings.gateway_model, "messages": [{"role": "user", "content": "Qual o SLA?"}]},
            )
            assert gw_orphan.status_code == 403

        # Export & side-channel path/org_id redaction checks
        exp_cfg = client.get("/api/control-center/export/config", headers={"Authorization": "Bearer tok-a1"})
        assert exp_cfg.status_code == 200
        body_cfg = exp_cfg.text
        assert settings.org_id not in body_cfg
        assert TENANT_A not in body_cfg and TENANT_B not in body_cfg

        redacted_art = redact_internal_tenant_ids(
            {"summary": {"artifact": f"/data/security_artifacts/tenants/ttd-{settings.org_id}/job-1/gitleaks.json"}}
        )
        assert redacted_art["summary"]["artifact"] == "[tenant-storage]/job-1/gitleaks.json"
        assert settings.org_id not in json.dumps(redacted_art)
        assert "/data/security_artifacts" not in json.dumps(redacted_art)


def test_upstream_ask_isolates_file_ids_and_minted_rag_jwt(tmp_path: Path):
    settings = _settings(tmp_path, strict_membership=False, multi_tenant=True)
    cat = Catalog(settings.data_dir, settings.namespace, multi_tenant=True)
    captured_requests: list[tuple[str, dict, dict]] = []

    class RecordingClient:
        async def post(self, url, *, json=None, headers=None, timeout=None):
            captured_requests.append((str(url), dict(headers or {}), dict(json or {})))
            if "/query_multiple" in str(url):
                return httpx.Response(
                    200,
                    json=[[{"page_content": "Cláusula SLA 99.95% Alpha.", "metadata": {"file_id": "doc-a"}}, 0.1]],
                    request=httpx.Request("POST", url),
                )
            return httpx.Response(
                200,
                json={"message": {"content": "Resposta isolada"}},
                request=httpx.Request("POST", url),
            )

        async def get(self, url, *, headers=None, timeout=None):
            return httpx.Response(200, json={"models": []}, request=httpx.Request("GET", url))

    try:
        cat.insert("doc-a", "a.txt", ".txt", 10, "a" * 64, "ua", tenant_id=TENANT_A)
        cat.set_status("doc-a", "processing", expected="queued", tenant_id=TENANT_A)
        cat.set_status("doc-a", "ready", expected="processing", tenant_id=TENANT_A)
        cat.insert("doc-b", "b.txt", ".txt", 10, "b" * 64, "ub", tenant_id=TENANT_B)
        cat.set_status("doc-b", "processing", expected="queued", tenant_id=TENANT_B)
        cat.set_status("doc-b", "ready", expected="processing", tenant_id=TENANT_B)

        upstream = Upstream(settings, RecordingClient(), cat)
        res = asyncio.run(upstream.ask("resumo", tenant_id=TENANT_A))
        assert "Resposta" in res["answer"]
        assert len(captured_requests) >= 1
        rag_url, rag_headers, rag_body = captured_requests[0]
        assert "/query_multiple" in rag_url
        token = rag_headers.get("Authorization", "").removeprefix("Bearer ")
        claims = jwt.decode(token, settings.jwt_secret, algorithms=["HS256"])
        assert claims.get("id") == TENANT_A
        assert rag_body["file_ids"] == ["doc-a"]
        assert "doc-b" not in rag_body["file_ids"]
    finally:
        cat.close()


def test_catalog_never_falls_back_to_legacy_in_multitenant_and_rejects_symlinks(tmp_path: Path):
    settings = _settings(tmp_path, strict_membership=False, multi_tenant=True)
    legacy_file = tmp_path / "originals" / "secret-legacy.txt"
    legacy_file.parent.mkdir(parents=True, exist_ok=True)
    legacy_file.write_bytes(b"LEGACY SHARED CONTENT")

    cat = Catalog(settings.data_dir, TENANT_A, multi_tenant=True)
    try:
        resolved = cat.path({"id": "secret-legacy", "namespace": TENANT_A, "extension": ".txt"}, tenant_id=TENANT_A)
        assert resolved != legacy_file
        assert "tenants" in resolved.parts and TENANT_A in resolved.parts
        assert not resolved.exists()

        sym_target = resolved.parent / "sym.txt"
        try:
            sym_target.symlink_to(legacy_file)
        except (OSError, NotImplementedError):
            return  # Windows without SeCreateSymbolicLinkPrivilege skips symlink creation check
        with pytest.raises(TenantIsolationError):
            cat.path({"id": "sym", "namespace": TENANT_A, "extension": ".txt"}, tenant_id=TENANT_A)
    finally:
        cat.close()


def test_scanner_worker_fail_closed_and_toctou_abort(tmp_path: Path):
    with patch.dict("os.environ", {"TTD_ORG_ID": "", "AEGISBOX_DEFAULT_TENANT_ID": ""}, clear=False):
        assert _configured_default_tenant(tenancy_mode="multi-tenant") is None
        assert _configured_default_tenant(tenancy_mode="single-tenant") == "default"

    repo = SecurityRepository(sqlite_path=tmp_path / "sec.sqlite3", default_tenant_id=None)
    try:
        target_dir = tmp_path / "scan_target"
        target_dir.mkdir(parents=True, exist_ok=True)
        (target_dir / "package.json").write_text('{"name":"demo"}', encoding="utf-8")
        job = repo.create_scan_job("syft", "target-a", str(target_dir), "user-a", "corr-toctou", tenant_id=TENANT_A)
        job_id = job["job_id"]
        targets = {
            "target-a": TrustedTarget("target-a", "Target A", "application_source", target_dir, "Assurance target", allowed_tenants=(TENANT_A,)),
        }

        real_get = repo.get_scan_job
        calls = {"n": 0}

        def mutated_get(jid: str, *, tenant_id: str | None = None):
            calls["n"] += 1
            res = real_get(jid, tenant_id=tenant_id)
            if res and calls["n"] >= 2:
                corrupted = dict(res)
                corrupted["tenant_id"] = TENANT_B
                return corrupted
            return res

        with patch("talk_to_data.aegisbox.scanner_worker.execute_scanner_job", return_value={"findings_total": 0}):
            with patch.object(repo, "get_scan_job", side_effect=mutated_get):
                assert process_one_job(repo, tmp_path / "artifacts", targets, tenant_id=TENANT_A) is True
        stored = real_get(job_id, tenant_id=TENANT_A)
        assert stored["status"] == "failed"
        events, _ = repo.list_audit_events(tenant_id=TENANT_A)
        assert any(e["category"] == "tenant_isolation" and e["result"] == "denied" for e in events)
    finally:
        repo.close()


def test_worker_passes_tenant_id_on_cleanup_and_rechecks_ownership(tmp_path: Path):
    settings = _settings(tmp_path, strict_membership=False, multi_tenant=True)
    cat = Catalog(settings.data_dir, TENANT_A, multi_tenant=True)
    cleanups: list[tuple[str, str | None]] = []

    class DummyUpstream:
        async def cleanup(self, identifier: str, *, tenant_id: str | None = None):
            cleanups.append((identifier, tenant_id))

        async def embed(self, row):
            # Simulate tenant tampering right before final ready state
            with cat.lock:
                cat.db.execute("UPDATE documents SET namespace = ? WHERE id = ?", (TENANT_B, row["id"]))
                cat.db.commit()

    try:
        content = b"teste worker"
        p = cat.path({"id": "wdoc1", "namespace": TENANT_A, "extension": ".txt"}, tenant_id=TENANT_A)
        p.write_bytes(content)
        cat.insert("wdoc1", "wdoc1.txt", ".txt", len(content), hashlib.sha256(content).hexdigest(), "u-a", tenant_id=TENANT_A)
        w = Worker(cat, DummyUpstream(), settings=settings)
        assert asyncio.run(w.process_once()) is True
        assert ("wdoc1", TENANT_A) in cleanups
        row = cat.db.execute("SELECT namespace, status FROM documents WHERE id='wdoc1'").fetchone()
        assert row["status"] != "ready"
    finally:
        cat.close()


def test_audit_hash_chain_verifier_tamper_delete_reorder_and_concurrency(tmp_path: Path):
    repo = SecurityRepository(sqlite_path=tmp_path / "audit.sqlite3", default_tenant_id=None)
    try:
        def write_worker(i: int):
            repo.append_audit(
                source="security",
                category="assure",
                action=f"evt_{i}",
                resource="res-a",
                actor_id="user-a",
                result="success",
                correlation_id=f"c-{i}",
                metadata={"n": i},
                tenant_id=TENANT_A,
            )

        with ThreadPoolExecutor(max_workers=4) as pool:
            list(pool.map(write_worker, range(12)))
        repo.append_audit(
            source="security",
            category="assure",
            action="evt_b",
            resource="res-b",
            actor_id="user-b",
            result="success",
            correlation_id="cb-1",
            tenant_id=TENANT_B,
        )

        rep_a = verify_repository_audit_chain(repo, TENANT_A)
        rep_b = verify_repository_audit_chain(repo, TENANT_B)
        assert rep_a["valid"] is True and rep_a["events_checked"] == 12 and rep_a["head_seq"] == 12
        assert rep_b["valid"] is True and rep_b["events_checked"] == 1 and rep_b["head_seq"] == 1

        with repo._cursor(TENANT_A) as cur:
            cur.execute(
                "SELECT event_id, tenant_id, source, category, action, resource, actor_id, result, "
                "correlation_id, metadata_json, prev_hash, event_hash, chain_seq, created_at "
                "FROM audit_events WHERE tenant_id = ? ORDER BY chain_seq ASC",
                (TENANT_A,),
            )
            rows = repo._fetchall(cur)

        # 1. Tamper older event
        tampered = [dict(r) for r in rows]
        tampered[2]["action"] = "forged_action"
        assert verify_audit_chain_rows(tampered, expected_tenant_id=TENANT_A)["valid"] is False

        # 2. Delete middle event
        deleted = [dict(r) for r in rows if r["chain_seq"] != 5]
        res_del = verify_audit_chain_rows(deleted, expected_tenant_id=TENANT_A)
        assert res_del["valid"] is False
        assert any(a["reason"] == "non_monotonic_or_gap_chain_seq" for a in res_del["anomalies"])

        # 3. Reorder events
        reordered = [dict(r) for r in rows]
        reordered[3], reordered[4] = reordered[4], reordered[3]
        assert verify_audit_chain_rows(reordered, expected_tenant_id=TENANT_A)["valid"] is False

        # 4. Cross-tenant injection
        mixed = [dict(r) for r in rows]
        with repo._cursor(TENANT_B) as cur:
            b_row = repo._fetchone(cur.execute("SELECT * FROM audit_events WHERE tenant_id = ?", (TENANT_B,)))
        mixed.append(b_row)
        res_mix = verify_audit_chain_rows(mixed, expected_tenant_id=TENANT_A)
        assert res_mix["valid"] is False
        assert any(a["reason"] == "cross_tenant_contamination" for a in res_mix["anomalies"])
    finally:
        repo.close()


def test_hybrid_corporate_and_personal_documents_rag_isolation(tmp_path: Path):
    settings = _settings(tmp_path, strict_membership=False, multi_tenant=False)
    uid_admin = "6750000000000000000000a1"
    uid_user1 = "6750000000000000000000b1"
    uid_user2 = "6750000000000000000000c1"
    users = {
        "Bearer tok-admin": {"_id": uid_admin, "role": "ADMIN"},
        "Bearer tok-u1": {"_id": uid_user1, "role": "USER"},
        "Bearer tok-u2": {"_id": uid_user2, "role": "USER"},
    }
    captured_rag_bodies: list[dict] = []

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/api/user":
            u = users.get(request.headers.get("authorization", ""))
            return httpx.Response(200, json=u) if u else httpx.Response(401, json={"message": "Unauthorized"})
        if request.url.path.endswith("/query_multiple"):
            body = json.loads(request.content.decode("utf-8"))
            captured_rag_bodies.append(body)
            hits = [
                [{"page_content": "Regra corporativa global.", "metadata": {"file_id": body["file_ids"][0]}}, 0.1],
            ]
            return httpx.Response(200, json=hits)
        if request.url.path.endswith("/api/chat"):
            return httpx.Response(200, json={"message": {"content": "Resposta híbrida."}})
        if request.url.path.endswith("/documents"):
            return httpx.Response(200, json={"deleted": True})
        return httpx.Response(200, json={"status": "UP", "models": []})

    app = create_app(settings, transport=httpx.MockTransport(handler), start_worker=False)
    with TestClient(app) as client:
        # USER cannot upload corporate doc (403)
        r_corp_denied = client.post(
            "/api/documents",
            headers={"Authorization": "Bearer tok-u1", **MUTATION},
            files={"files": ("corp.txt", b"Base empresa", "text/plain")},
            data={"scope": "corporate"},
        )
        assert r_corp_denied.status_code == 403

        # ADMIN uploads corporate doc -> scope=corporate
        r_corp = client.post(
            "/api/documents",
            headers={"Authorization": "Bearer tok-admin", **MUTATION},
            files={"files": ("norma_empresa.txt", b"Politica global da empresa", "text/plain")},
            data={"scope": "corporate"},
        )
        assert r_corp.status_code == 200
        corp_id = r_corp.json()["documents"][0]["id"]
        assert r_corp.json()["documents"][0]["scope"] == "corporate"

        # USER 1 uploads personal complement -> allowed (200)
        r_u1 = client.post(
            "/api/documents",
            headers={"Authorization": "Bearer tok-u1", **MUTATION},
            files={"files": ("nota_antiga_u1.txt", b"Complemento pessoal U1", "text/plain")},
            data={"scope": "personal"},
        )
        assert r_u1.status_code == 200
        u1_id = r_u1.json()["documents"][0]["id"]
        assert r_u1.json()["documents"][0]["scope"] == "personal"
        assert r_u1.json()["documents"][0]["is_owner"] is True

        # Mark both ready
        app.state.catalog.set_status(corp_id, "ready", actor="worker")
        app.state.catalog.set_status(u1_id, "ready", actor="worker")

        # Listing scopes: User 1 sees Corporate + Own Personal; User 2 sees ONLY Corporate
        list_u1 = client.get("/api/documents", headers={"Authorization": "Bearer tok-u1"}).json()
        list_u2 = client.get("/api/documents", headers={"Authorization": "Bearer tok-u2"}).json()
        assert {d["id"] for d in list_u1["documents"]} == {corp_id, u1_id}
        assert list_u1["corporate_total"] == 1 and list_u1["personal_total"] == 1
        assert {d["id"] for d in list_u2["documents"]} == {corp_id}
        assert list_u2["personal_total"] == 0

        # User 2 cannot download or delete User 1's personal doc (404), nor delete corporate doc (403)
        assert client.get(f"/api/documents/{u1_id}/download", headers={"Authorization": "Bearer tok-u2"}).status_code == 404
        assert client.delete(f"/api/documents/{u1_id}", headers={"Authorization": "Bearer tok-u2", **MUTATION}).status_code == 404
        assert client.delete(f"/api/documents/{corp_id}", headers={"Authorization": "Bearer tok-u1", **MUTATION}).status_code == 403

        # RAG Ask: User 1 queries both [corp_id, u1_id]; User 2 queries ONLY [corp_id]
        r_ask_u1 = client.post("/api/ask", headers={"Authorization": "Bearer tok-u1", **MUTATION}, json={"question": "Resumo?"})
        assert r_ask_u1.status_code == 200
        assert set(captured_rag_bodies[-1]["file_ids"]) == {corp_id, u1_id}
        assert "FIM DO TRECHO" not in r_ask_u1.json()["answer"]

        r_ask_u2 = client.post("/api/ask", headers={"Authorization": "Bearer tok-u2", **MUTATION}, json={"question": "Resumo?"})
        assert r_ask_u2.status_code == 200
        assert captured_rag_bodies[-1]["file_ids"] == [corp_id]

        # User 1 CAN delete their own personal doc
        assert client.delete(f"/api/documents/{u1_id}", headers={"Authorization": "Bearer tok-u1", **MUTATION}).status_code == 200
        assert app.state.catalog.get(u1_id) is None


def test_mistral_model_family_recognition():
    from talk_to_data.control_center import _classify_model_origin, _is_mistral_model

    assert _is_mistral_model("ministral-3:3b") is True
    assert _is_mistral_model("mistral:7b") is True
    assert _is_mistral_model("mistral:7b-instruct-q4_0") is True
    assert _is_mistral_model("mixtral:8x7b") is True
    assert _is_mistral_model("qwen2.5:0.5b") is False

    assert _classify_model_origin("ministral-3:3b")["eu_sovereign"] is True
    assert _classify_model_origin("ministral-3:3b")["commercial_approved"] is True
    assert _classify_model_origin("amalia-9b")["region"] == "UE · Portugal"
    assert _classify_model_origin("amalia-9b")["commercial_approved"] is True
    assert _classify_model_origin("teuken-7b-commercial-v0.4")["commercial_approved"] is True
    assert _classify_model_origin("teuken-7b-instruct-v0.6")["commercial_approved"] is False
    assert _classify_model_origin("qwen2.5:0.5b")["eu_sovereign"] is False


def test_reference_layer_curated_importer_and_readonly_rag(tmp_path: Path):
    import asyncio
    from talk_to_data.knowledge.adaptive_ingestion import AdaptiveIngestionEngine
    from talk_to_data.knowledge.embedding_manager import EmbeddingManager
    from talk_to_data.knowledge.kb_reference_importer import curate_kb, ingest_curated_reference_pack
    from talk_to_data.knowledge.repository import KnowledgeRepository
    from talk_to_data.knowledge.resource_manager import ResourceManager

    # 1. Build synthetic curated KB folder checking governance & license exclusions
    kb_root = tmp_path / "kb"
    (kb_root / "00_GOVERNANCE_AND_METADATA").mkdir(parents=True)
    (kb_root / "99_QUARANTINE_UNVERIFIED_OR_LICENSE_REVIEW").mkdir(parents=True)
    (kb_root / "04_CYBERSECURITY_AND_INFORMATION_SECURITY").mkdir(parents=True)
    (kb_root / "90_CROSS_SECTOR_TEMPLATES_AND_BEST_PRACTICES").mkdir(parents=True)

    valid_bytes = b"%PDF-1.4\nArtigo 23. Notificacao NIS2 em 24 horas.\n"
    quarantine_bytes = b"%PDF-1.4\nQuarantined document.\n"
    ocr_bytes = b"%PDF-1.4\nScanned OCR document.\n"
    (kb_root / "04_CYBERSECURITY_AND_INFORMATION_SECURITY" / "CNCS__Guia_NIS2.pdf").write_bytes(valid_bytes)
    (kb_root / "04_CYBERSECURITY_AND_INFORMATION_SECURITY" / "CNCS__Scan_OCR.pdf").write_bytes(ocr_bytes)
    (kb_root / "99_QUARANTINE_UNVERIFIED_OR_LICENSE_REVIEW" / "Q__Blocked.pdf").write_bytes(quarantine_bytes)
    (kb_root / "90_CROSS_SECTOR_TEMPLATES_AND_BEST_PRACTICES" / "Politica_Modelo.md").write_text(
        "# Politica Interna\nPrazo de revisao anual obrigatoria.\n", encoding="utf-8"
    )

    import hashlib

    sha_valid = hashlib.sha256(valid_bytes).hexdigest()
    sha_ocr = hashlib.sha256(ocr_bytes).hexdigest()
    (kb_root / "00_GOVERNANCE_AND_METADATA" / "FASE6_Metadata_Documentos.jsonl").write_text(
        json.dumps({"SHA256": sha_valid, "source_url": "https://www.cncs.gov.pt/guia.pdf", "language": "pt"})
        + "\n"
        + json.dumps({"SHA256": sha_ocr, "source_url": "https://www.cncs.gov.pt/ocr.pdf", "language": "pt"})
        + "\n",
        encoding="utf-8",
    )
    (kb_root / "00_GOVERNANCE_AND_METADATA" / "FASE7_Qualidade_Documentos.csv").write_text(
        "ficheiro,pasta,quarentena,bytes,header_ok,legivel,paginas,texto_chars,tem_texto,provavel_ocr,erro\n"
        f"CNCS__Guia_NIS2.pdf,04_CYBERSECURITY_AND_INFORMATION_SECURITY,False,{len(valid_bytes)},True,True,2,100,True,False,\n"
        f"CNCS__Scan_OCR.pdf,04_CYBERSECURITY_AND_INFORMATION_SECURITY,False,{len(ocr_bytes)},True,True,2,0,False,True,\n"
        f"Q__Blocked.pdf,99_QUARANTINE_UNVERIFIED_OR_LICENSE_REVIEW,True,{len(quarantine_bytes)},True,True,1,20,True,False,\n",
        encoding="utf-8",
    )

    curated = curate_kb(kb_root, pack="cyber_privacy")
    names = {item["name"]: item for item in curated["selected"]}
    assert set(names.keys()) == {"CNCS__Guia_NIS2.pdf", "Politica_Modelo.md"}
    assert names["CNCS__Guia_NIS2.pdf"]["classification"] == "OFICIAL_PT_UE"
    assert names["Politica_Modelo.md"]["classification"] == "REFERENCIA_INTERNA"
    assert curated["excluded_counts"]["needs_ocr"] == 1
    assert curated["excluded_counts"]["quarantine_or_governance"] == 3

    # 2. Verify reference ingestion uses AdaptiveIngestionEngine (without rag_api) and enforces USER read-only
    data_dir = tmp_path / "data"
    settings = replace(
        _settings(data_dir, strict_membership=False, multi_tenant=False),
        embedding_model="all-minilm:22m",
        adaptive_ingestion_enabled=True,
    )
    uid_admin = "6750000000000000000000a1"
    uid_user = "6750000000000000000000b1"
    users = {
        "Bearer tok-admin": {"_id": uid_admin, "role": "ADMIN"},
        "Bearer tok-user": {"_id": uid_user, "role": "USER"},
    }
    captured_urls: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        captured_urls.append(str(request.url))
        if request.url.path == "/api/user":
            return httpx.Response(200, json=users[request.headers["authorization"]])
        if request.url.path == "/api/chat":
            return httpx.Response(200, json={"message": {"content": "Resposta baseada em [1]."}})
        if request.url.path == "/api/embed":
            inputs = json.loads(request.content.decode()).get("input", [])
            return httpx.Response(200, json={"embeddings": [[0.25] * 384 for _ in inputs]})
        return httpx.Response(404, json={})

    app = create_app(settings, transport=httpx.MockTransport(handler), start_worker=False)
    with TestClient(app) as client:
        engine = app.state.adaptive_engine
        # Replace valid pdf with plain markdown for chunk text extraction without pypdf binary PDF stream
        md_legal = kb_root / "04_CYBERSECURITY_AND_INFORMATION_SECURITY" / "CNCS__Guia_NIS2.md"
        md_legal.write_text("# Guia NIS2\nArtigo 23 exige alerta precoce em 24 horas.\n", encoding="utf-8")
        curated_test = {
            "selected_count": 1,
            "selected": [
                {
                    "path": str(md_legal),
                    "relative_path": "04_CYBERSECURITY_AND_INFORMATION_SECURITY/CNCS__Guia_NIS2.md",
                    "name": "CNCS__Guia_NIS2.md",
                    "extension": ".md",
                    "size": md_legal.stat().st_size,
                    "sha256": hashlib.sha256(md_legal.read_bytes()).hexdigest(),
                    "sector": "04_CYBERSECURITY_AND_INFORMATION_SECURITY",
                    "classification": "OFICIAL_PT_UE",
                    "source_url": "https://www.cncs.gov.pt/guia.pdf",
                }
            ],
        }
        res_ingest = asyncio.run(
            ingest_curated_reference_pack(
                catalog=app.state.catalog,
                adaptive_engine=engine,
                tenant_id=settings.namespace,
                curated=curated_test,
                http_client=app.state.upstream.client,
            )
        )
        assert res_ingest["inserted_new"] == 1 and res_ingest["failed_count"] == 0
        # Confirm zero rag_api calls occurred during reference ingestion
        assert not any("/query_multiple" in u or "/embed" in u and ":800" in u for u in captured_urls)

        # Idempotent second run skips cleanly with cache reuse
        res_second = asyncio.run(
            ingest_curated_reference_pack(
                catalog=app.state.catalog,
                adaptive_engine=engine,
                tenant_id=settings.namespace,
                curated=curated_test,
                http_client=app.state.upstream.client,
            )
        )
        assert res_second["idempotent_skips"] == 1 and res_second["embeddings_generated"] == 0

        # USER reads reference doc (reference_total == 1) but cannot upload/delete reference docs
        list_u = client.get("/api/documents?scope=reference", headers={"Authorization": "Bearer tok-user"}).json()
        assert list_u["total"] == 1 and list_u["reference_total"] == 1
        ref_id = list_u["documents"][0]["id"]
        assert client.delete(f"/api/documents/{ref_id}", headers={"Authorization": "Bearer tok-user", **MUTATION}).status_code == 403
        assert client.post(
            "/api/documents",
            headers={"Authorization": "Bearer tok-user", **MUTATION},
            data={"scope": "reference"},
            files={"files": ("norma.txt", b"teste", "text/plain")},
        ).status_code == 403

        # RAG Ask with ONLY reference doc retrieves from Adaptive chunks (zero rag_api /query_multiple calls!)
        pre_cnt = len(captured_urls)
        ask_resp = client.post(
            "/api/ask",
            headers={"Authorization": "Bearer tok-user", **MUTATION},
            json={"question": "Qual o prazo do alerta precoce na NIS2?"},
        )
        assert ask_resp.status_code == 200
        new_urls = captured_urls[pre_cnt:]
        assert not any("/query_multiple" in u for u in new_urls)
        assert "*(Base Legal PT/UE)*" in ask_resp.json()["answer"]
