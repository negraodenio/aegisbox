"""Tests for AegisBox Control Center v1.0 backend routes, LibreChat admin AuthZ,
service aggregation, model separation, RAG read-only stats, security interfaces,
and honest SQLite audit reporting.
"""
from dataclasses import replace
import json

import httpx
import pytest
from fastapi.testclient import TestClient

from test_backend import FakeServices, MUTATION, UID
from talk_to_data.app import create_app
from talk_to_data.config import Settings
from catalog_support import provision_test_catalog

CC_ENDPOINTS = (
    "/api/control-center",
    "/api/control-center/infrastructure",
    "/api/control-center/models",
    "/api/control-center/knowledge",
    "/api/control-center/security",
    "/api/control-center/audit",
)


class ControlCenterServices(FakeServices):
    def __init__(self, settings):
        super().__init__(settings)
        self.librechat_health_status = 200
        self.rag_health_status = 200
        self.rag_health_body = {"status": "UP"}
        self.ollama_tags_status = 200
        self.ollama_tags_body = {
            "models": [
                {
                    "name": "cliente-ia:4b",
                    "size": 2500000000,
                    "modified_at": "2026-11-27T00:17:00Z",
                    "digest": "sha256:32df4ba4b7360000",
                    "details": {"family": "qwen3", "parameter_size": "4B", "quantization_level": "Q4_K_M"},
                },
                {
                    "name": "qwen3:4b-instruct-2507-q4_K_M",
                    "size": 2500000000,
                    "modified_at": "2026-11-27T00:16:00Z",
                    "digest": "sha256:0edcdef345930000",
                    "details": {"family": "qwen3", "parameter_size": "4B", "quantization_level": "Q4_K_M"},
                },
                {
                    "name": "bge-m3:567m",
                    "size": 1200000000,
                    "modified_at": "2026-11-27T00:17:00Z",
                    "digest": "sha256:7907646426070000",
                    "details": {"family": "bert", "parameter_size": "567M", "quantization_level": "F16"},
                },
            ]
        }
        self.ollama_ps_status = 200
        self.ollama_ps_body = {
            "models": [
                {
                    "name": "cliente-ia:4b",
                    "size_vram": 2400000000,
                    "expires_at": "2026-12-08T16:00:00Z",
                }
            ]
        }

    async def handler(self, request):
        url_str = str(request.url)
        if url_str.startswith(self.settings.librechat_url) and request.url.path == "/health":
            self.calls.append((request.method, "/librechat/health", None, dict(request.headers)))
            return httpx.Response(self.librechat_health_status, text="OK")
        if url_str.startswith(self.settings.rag_url) and request.url.path == "/health":
            self.calls.append((request.method, "/rag/health", None, dict(request.headers)))
            return httpx.Response(self.rag_health_status, json=self.rag_health_body)
        if url_str.startswith(self.settings.ollama_url) and request.url.path == "/api/tags":
            self.calls.append((request.method, "/api/tags", None, dict(request.headers)))
            return httpx.Response(self.ollama_tags_status, json=self.ollama_tags_body)
        if url_str.startswith(self.settings.ollama_url) and request.url.path == "/api/ps":
            self.calls.append((request.method, "/api/ps", None, dict(request.headers)))
            return httpx.Response(self.ollama_ps_status, json=self.ollama_ps_body)
        return await super().handler(request)


@pytest.fixture
def cc_setup(tmp_path):
    settings = replace(
        Settings.from_env(),
        data_dir=tmp_path,
        public_url=MUTATION["Origin"],
        legacy_auth_enabled=False,
    )
    provision_test_catalog(settings.data_dir, settings.namespace)
    services = ControlCenterServices(settings)
    tcp_state = {"unreachable": set()}

    async def fake_tcp_probe(host: str, port: int, timeout: float = 2.0):
        if (host, port) in tcp_state["unreachable"]:
            raise OSError("connection refused")

    app = create_app(
        settings,
        transport=httpx.MockTransport(services.handler),
        start_worker=False,
        tcp_probe=fake_tcp_probe,
    )
    with TestClient(app) as client:
        yield client, app, services, settings, tcp_state


def bearer(services, mutate=False):
    return {"Authorization": "Bearer " + services.token, **(MUTATION if mutate else {})}


@pytest.mark.parametrize("path", CC_ENDPOINTS)
def test_control_center_requires_authentication_401(cc_setup, path):
    client, _, services, _, _ = cc_setup
    assert client.get(path).status_code == 401
    assert client.get(path, headers={"Authorization": "Basic abc"}).status_code == 401
    services.user_status = 401
    assert client.get(path, headers=bearer(services)).status_code == 401


@pytest.mark.parametrize("path", CC_ENDPOINTS)
def test_control_center_enforces_librechat_auth_and_tracks_can_manage(cc_setup, path):
    client, _, services, _, _ = cc_setup
    assert client.get(path).status_code == 401

    services.role = "USER"
    resp = client.get(path, headers=bearer(services))
    assert resp.status_code == 200
    if path == "/api/control-center":
        assert resp.json()["identity"]["can_manage"] is False

    # Promote via LibreChat /api/user -> immediately can_manage=True
    services.role = "ADMIN"
    resp_adm = client.get(path, headers=bearer(services))
    assert resp_adm.status_code == 200
    if path == "/api/control-center":
        assert resp_adm.json()["identity"]["can_manage"] is True

    # Invalid token fails closed with 401
    assert client.get(path, headers={"Authorization": "Bearer expired-token"}).status_code == 401


def test_control_center_allows_ttd_admin_user_id_override(tmp_path):
    settings = replace(
        Settings.from_env(),
        data_dir=tmp_path,
        public_url=MUTATION["Origin"],
        legacy_auth_enabled=False,
        admin_ids=frozenset({UID}),
    )
    provision_test_catalog(settings.data_dir, settings.namespace)
    services = ControlCenterServices(settings)
    services.role = "USER"

    async def fake_tcp_probe(host, port, timeout=2.0):
        return None

    app = create_app(
        settings,
        transport=httpx.MockTransport(services.handler),
        start_worker=False,
        tcp_probe=fake_tcp_probe,
    )
    with TestClient(app) as client:
        resp = client.get("/api/control-center", headers=bearer(services))
        assert resp.status_code == 200
        assert resp.json()["identity"]["can_manage"] is True


def test_control_center_snapshot_sections_models_knowledge_security_audit(cc_setup):
    client, app, services, settings, _ = cc_setup
    upload_resp = client.post(
        "/api/documents",
        files={"files": ("politica.txt", b"Documento corporativo de seguranca.", "text/plain")},
        headers=bearer(services, mutate=True),
    )
    assert upload_resp.status_code == 200

    resp = client.get("/api/control-center", headers=bearer(services))
    assert resp.status_code == 200
    body = resp.json()
    assert body["version"] == "2.1.3"

    # A. Overview
    assert body["overview"]["platform_status"] == "operational"
    assert body["overview"]["services_healthy"] == 6
    assert body["overview"]["services_total"] == 6
    assert body["overview"]["database_connectivity"] == "healthy"
    assert body["overview"]["rag_availability"] == "healthy"
    assert body["overview"]["active_llm_runtime"]["active_models"] == ["cliente-ia:4b"]

    # B. Infrastructure
    svc_ids = [s["id"] for s in body["infrastructure"]["services"]]
    assert svc_ids == ["api", "talk_data", "mongodb", "postgresql", "ollama", "rag_api"]
    resources = body["infrastructure"]["resources"]
    assert resources["docker_socket_exposed"] is False
    assert resources["container_status_source"] == "http_and_tcp_probes_no_docker_socket"
    assert resources["disk_total_bytes"] > 0
    assert "host_metrics_supported" in resources

    # C. AI Models (chat vs embedding separated, existing models preserved)
    llm_names = [m["name"] for m in body["models"]["llm_models"]]
    embed_names = [m["name"] for m in body["models"]["embedding_models"]]
    assert "cliente-ia:4b" in llm_names
    assert "qwen3:4b-instruct-2507-q4_K_M" in llm_names
    assert embed_names == ["bge-m3:567m"]
    active_flags = {m["name"]: m["is_active"] for m in body["models"]["llm_models"]}
    assert active_flags["cliente-ia:4b"] is True
    assert active_flags["qwen3:4b-instruct-2507-q4_K_M"] is False
    assert body["models"]["mistral_readiness"]["preferred_family"] == "mistral"

    # D. Knowledge & RAG (read-only)
    assert body["knowledge"]["documents_total"] == 1
    assert body["knowledge"]["postgresql_status"] == "healthy"
    assert body["knowledge"]["chunks_stats"]["available"] is False
    assert body["knowledge"]["chunks_stats"]["count"] is None
    assert body["knowledge"]["embedding_model"] == "bge-m3:567m"
    assert body["knowledge"]["collection_name"] == "ia_box_bgem3_v1"
    assert body["knowledge"]["recent_documents"][0]["name"] == "politica.txt"

    # E. Security Intelligence (worker queue enabled, real scanner readiness, 9-tool matrix + domains)
    assert body["security"]["worker_queue_enabled"] is True
    assert body["overview"]["security_module_status"] == body["security"]["status"]
    assert body["overview"]["last_updated_at"]
    scanner_ids = [s["id"] for s in body["security"]["scanners"]]
    assert scanner_ids == [
        "trivy",
        "gitleaks",
        "syft",
        "grype",
        "docksec",
        "openscap",
        "wazuh",
        "suricata",
        "zeek",
    ]
    assert all(
        s["execution_mode"] == "external_scanner_worker"
        and s["findings"] is None
        for s in body["security"]["scanners"]
    )
    domain_ids = [d["id"] for d in body["security"]["domains"]]
    assert domain_ids == ["ai_security", "compliance_intelligence", "digital_sovereignty"]
    assert body["security"]["correlation_engine"]["execution_enabled"] is True
    assert body["security"]["correlation_engine"]["active_alerts_count"] == 0

    # F. Audit (real SQLite audit row + unified audit coverage)
    assert body["audit"]["total_count"] == 1
    assert body["audit"]["total_returned"] == 1
    assert body["audit"]["limit"] == 50
    assert body["audit"]["offset"] == 0
    assert body["audit"]["has_more"] is False
    assert body["audit"]["events"][0]["event"] == "uploaded"
    assert body["audit"]["events"][0]["actor_id"] == UID
    assert body["audit"]["coverage"]["knowledge_events"] == "active"
    assert body["audit"]["coverage"]["security_scan_events"] == "active"

    # Zero secret leakage
    serialized = json.dumps(body)
    for secret in (settings.jwt_secret, settings.service_key, settings.org_id, services.token):
        assert secret not in serialized


def test_control_center_handles_degraded_and_empty_states(cc_setup):
    client, _, services, _, tcp_state = cc_setup
    tcp_state["unreachable"].add(("mongodb", 27017))
    services.rag_health_body = {"status": "DOWN"}
    services.ollama_tags_status = 502

    resp = client.get("/api/control-center", headers=bearer(services))
    assert resp.status_code == 200
    body = resp.json()

    assert body["overview"]["platform_status"] == "degraded"
    assert body["overview"]["database_connectivity"] == "degraded"
    assert body["overview"]["rag_availability"] == "degraded"
    by_id = {s["id"]: s for s in body["infrastructure"]["services"]}
    assert by_id["mongodb"]["status"] == "unavailable"
    assert by_id["postgresql"]["status"] == "healthy"
    assert by_id["rag_api"]["status"] == "degraded"
    assert by_id["ollama"]["status"] == "error"
    assert body["audit"]["events"] == []
    assert body["audit"]["total_returned"] == 0


def test_control_center_audit_limit_and_offset_validation_and_pagination(cc_setup):
    client, _, services, _, _ = cc_setup
    upload_resp = client.post(
        "/api/documents",
        files=[
            ("files", ("a.txt", b"doc a", "text/plain")),
            ("files", ("b.txt", b"doc b", "text/plain")),
        ],
        headers=bearer(services, mutate=True),
    )
    assert upload_resp.status_code == 200

    page1 = client.get("/api/control-center/audit?limit=1&offset=0", headers=bearer(services))
    assert page1.status_code == 200
    body1 = page1.json()
    assert body1["total_count"] == 2
    assert body1["total_returned"] == 1
    assert body1["limit"] == 1
    assert body1["offset"] == 0
    assert body1["has_more"] is True

    page2 = client.get("/api/control-center/audit?limit=1&offset=1", headers=bearer(services))
    assert page2.status_code == 200
    body2 = page2.json()
    assert body2["total_count"] == 2
    assert body2["total_returned"] == 1
    assert body2["offset"] == 1
    assert body2["has_more"] is False
    assert body1["events"][0]["seq"] != body2["events"][0]["seq"]

    assert client.get("/api/control-center/audit?limit=0", headers=bearer(services)).status_code == 400
    assert client.get("/api/control-center/audit?limit=201", headers=bearer(services)).status_code == 400
    assert client.get("/api/control-center/audit?limit=abc", headers=bearer(services)).status_code == 400
    assert client.get("/api/control-center/audit?offset=-1", headers=bearer(services)).status_code == 400
    assert client.get("/api/control-center/audit?offset=100001", headers=bearer(services)).status_code == 400
    assert client.get("/api/control-center/audit?offset=abc", headers=bearer(services)).status_code == 400
