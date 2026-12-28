"""All upstreams are httpx.MockTransport; no network, Docker, or real model calls."""
import asyncio
from dataclasses import replace
from io import BytesIO
import json
import os
from pathlib import Path
import time

# Importing the production app intentionally requires valid configuration.
os.environ.setdefault("JWT_SECRET", "test-jwt-signing-key-never-use-in-production")
os.environ.setdefault("TTD_SERVICE_KEY", "a" * 64)
os.environ.setdefault("TTD_ORG_ID", "b" * 32)
os.environ.setdefault("DATA_DIR", "/tmp/ttd-test-global-unused")

import httpx
import jwt
import pytest
from fastapi.testclient import TestClient
from pypdf import PdfWriter
from talk_to_data.app import create_app
from talk_to_data.catalog import Catalog
from talk_to_data.config import Settings
from catalog_support import provision_test_catalog
from talk_to_data.upstream import SAFE_ANSWER

UID = "0123456789abcdef01234567"
MUTATION = {"X-TTD-Client": "library", "Origin": "http://localhost:3080"}


class FakeServices:
    def __init__(self, settings):
        self.settings = settings
        self.role = "ADMIN"
        self.user_status = 200
        self.user_payload = None
        self.user_error = None
        self.embed_ok = True
        self.known_type = True
        self.delete_ok = True
        self.query_status = 200
        self.ollama_status = 200
        self.hits = None
        self.two_factor = False
        self.calls = []
        self.embedded = []
        self.embed_delay = 0
        self.token = jwt.encode({"id": UID, "exp": int(time.time()) + 900}, settings.jwt_secret, algorithm="HS256")

    async def handler(self, request):
        payload = None
        if request.headers.get("content-type", "").startswith("application/json"):
            payload = json.loads(request.content)
        self.calls.append((request.method, request.url.path, payload, dict(request.headers)))
        path = request.url.path
        if path == "/api/auth/login":
            if self.two_factor:
                return httpx.Response(200, json={"twoFactorRequired": True, "tempToken": "pending"})
            return httpx.Response(200, json={"token": self.token, "user": self.user()})
        if path == "/api/user":
            if self.user_error:
                raise self.user_error("PRIVATE_UPSTREAM_ERROR", request=request)
            if request.headers["authorization"] != "Bearer " + self.token:
                return httpx.Response(401, json={"detail": "Invalid token"})
            return httpx.Response(self.user_status, json=self.user() if self.user_payload is None else self.user_payload)
        if path in ("/documents", "/embed", "/query_multiple"):
            claims = jwt.decode(request.headers["authorization"][7:], self.settings.jwt_secret, algorithms=["HS256"])
            assert claims["id"] == self.settings.namespace
            assert claims["id"] != "public"
            assert "entity_id" not in (payload or {})
        if path == "/documents":
            assert request.method == "DELETE" and isinstance(payload, list)
            return httpx.Response(200 if self.delete_ok else 500, json={"message": "deleted"})
        if path == "/embed":
            assert b'entity_id' not in request.content
            body = request.content.decode("utf-8", errors="replace")
            identifier = body.split('name="file_id"\r\n\r\n')[1].split('\r\n')[0]
            self.embedded.append(identifier)
            if self.embed_delay:
                await asyncio.sleep(self.embed_delay)
            return httpx.Response(200, json={"status": self.embed_ok, "known_type": self.known_type, "file_id": identifier})
        if path == "/query_multiple":
            assert payload["k"] == 4
            hits = self.hits if self.hits is not None else [[{"page_content": "O prazo de pagamento é de 30 dias.", "metadata": {"file_id": payload["file_ids"][0], "page": 0, "source": "untrusted-name"}}, 0.2]]
            return httpx.Response(self.query_status, json=hits)
        if path == "/api/chat":
            assert payload["model"] == "cliente-ia:4b"
            assert payload["stream"] is False
            assert payload["options"] == {"num_ctx": 4096, "num_predict": 512, "temperature": 0.2}
            return httpx.Response(self.ollama_status, json={"message": {"content": "O prazo é de 30 dias [1]."}})
        raise AssertionError("Unexpected upstream: " + str(request.url))

    def user(self):
        return {"_id": UID, "name": "Conta local", "email": "admin@example.test", "role": self.role}


@pytest.fixture
def setup(tmp_path):
    # These original regression tests intentionally exercise the old RAM-only
    # compatibility cookie. Enabling it here must NOT change deployment defaults.
    settings = replace(Settings.from_env(), data_dir=tmp_path, public_url=MUTATION["Origin"], legacy_auth_enabled=True)
    provision_test_catalog(settings.data_dir, settings.namespace)
    services = FakeServices(settings)
    app = create_app(settings, transport=httpx.MockTransport(services.handler), start_worker=False)
    with TestClient(app) as client:
        yield client, app, services, settings


def login(client):
    response = client.post("/api/login", json={"email": "admin@example.test", "password": "super-secret-password"}, headers=MUTATION)
    assert response.status_code == 200, response.text
    return response


def upload(client, name="manual.txt", content=b"O prazo de pagamento e de 30 dias."):
    response = client.post("/api/documents", files=[("files", (name, content, "text/plain"))], headers=MUTATION)
    assert response.status_code == 200, response.text
    return response.json()["documents"][0]


def process(client, app):
    return client.portal.call(app.state.worker.process_once)


def gateway(settings):
    return {"Authorization": "Bearer " + settings.service_key, "X-TTD-User-ID": UID}


def test_health_and_no_auth_unauthorized(setup):
    client, app, services, settings = setup
    assert client.get("/health").json()["ready"] is True
    assert client.get("/api/me").status_code == 401
    assert client.get("/api/documents").status_code == 401
    assert client.post("/api/ask", json={"question": "teste"}, headers=MUTATION).status_code == 401
    assert client.post("/api/documents", files={"files": ("a.txt", b"texto")}, headers=MUTATION).status_code == 401
    assert client.get("/v1/models").status_code == 403
    assert services.calls == []


def test_login_cookie_me_and_logout(setup):
    client, app, services, settings = setup
    response = login(client)
    cookie = response.headers["set-cookie"]
    assert "HttpOnly" in cookie and "SameSite=strict" in cookie and "Secure" not in cookie
    assert services.token not in cookie and services.token not in response.text
    assert response.json()["user"]["id"] == UID
    assert response.json()["company_name"] == "Documentos da empresa"
    before = len([c for c in services.calls if c[1] == "/api/user"])
    assert client.get("/api/me").json()["can_manage"] is True
    assert client.get("/api/documents").status_code == 200
    assert len([c for c in services.calls if c[1] == "/api/user"]) == before + 2
    assert client.post("/api/logout", headers=MUTATION).status_code == 200
    assert not app.state.auth.sessions
    assert client.get("/api/me").status_code == 401


def test_readers_cannot_manage_and_role_changes_apply_immediately(setup):
    client, app, services, settings = setup
    login(client)
    row = upload(client)
    services.role = "USER"
    assert client.get("/api/me").json()["can_manage"] is False
    assert client.get("/api/documents").status_code == 200
    assert client.get(f"/api/documents/{row['id']}/download").status_code == 200
    assert client.post("/api/documents", files={"files": ("no.txt", b"no")}, headers=MUTATION).status_code == 403
    assert client.delete(f"/api/documents/{row['id']}", headers=MUTATION).status_code == 403
    assert client.post(f"/api/documents/{row['id']}/retry", headers=MUTATION).status_code == 403


def test_expired_or_unverifiable_sessions_fail_closed(setup):
    client, app, services, settings = setup
    login(client)
    services.user_status = 500
    assert client.get("/api/me").status_code == 502
    services.user_status = 401
    assert client.get("/api/documents").status_code == 401
    services.user_status = 200
    for session in app.state.auth.sessions.values():
        session.expires = time.time() - 1
    assert client.get("/api/me").status_code == 401


def test_csrf_and_cross_origin(setup):
    client, app, services, settings = setup
    assert client.post("/api/login", json={"email": "a", "password": "b"}).status_code == 403
    assert client.post("/api/login", json={"email": "a", "password": "b"}, headers={"X-TTD-Client": "library", "Origin": "https://evil.example"}).status_code == 403
    assert not services.calls
    response = client.get("/health")
    assert response.headers["x-content-type-options"] == "nosniff"
    assert "script-src 'self'" in response.headers["content-security-policy"]
    assert "access-control-allow-origin" not in response.headers


def test_2fa_not_bypassed_and_login_rate_limited(setup):
    client, app, services, settings = setup
    services.two_factor = True
    for _ in range(5):
        response = client.post("/api/login", json={"email": "a@test", "password": "x"}, headers=MUTATION)
        assert response.status_code == 401
        assert "dois fatores" in response.json()["detail"]
    assert client.post("/api/login", json={"email": "a@test", "password": "x"}, headers=MUTATION).status_code == 429
    assert not app.state.auth.sessions


def test_successful_ingestion_not_ready_before_confirmed_and_duplicate(setup):
    client, app, services, settings = setup
    login(client)
    row = upload(client)
    assert row["status"] == "queued"
    assert app.state.catalog.get(row["id"])["status"] == "queued"
    assert process(client, app)
    ready = client.get("/api/documents").json()["documents"][0]
    assert ready["status"] == "ready" and ready["error"] is None
    response = client.post("/api/documents", files={"files": ("renamed.md", b"O prazo de pagamento e de 30 dias.")}, headers=MUTATION)
    assert response.json() == {"documents": [], "duplicates": ["renamed.md"]}
    operations = [c[1] for c in services.calls if c[1] in ("/documents", "/embed")]
    assert operations == ["/documents", "/embed"]
    assert client.get(f"/api/documents/{row['id']}/download").content == b"O prazo de pagamento e de 30 dias."
    assert app.state.catalog.path(app.state.catalog.get(row["id"])).name == row["id"] + ".txt"


@pytest.mark.parametrize("failure", ["status", "known_type"])
def test_failed_ingestion_rolls_back_and_retry(setup, failure):
    client, app, services, settings = setup
    login(client)
    row = upload(client)
    if failure == "status":
        services.embed_ok = False
    else:
        services.known_type = False
    process(client, app)
    failed = app.state.catalog.get(row["id"])
    assert failed["status"] == "error" and failed["error"]
    assert app.state.catalog.path(failed).exists()
    assert len([c for c in services.calls if c[1] == "/documents"]) == 2
    response = client.post(f"/api/documents/{row['id']}/retry", headers=MUTATION)
    assert response.json()["document"]["status"] == "queued"
    services.embed_ok = services.known_type = True
    process(client, app)
    assert app.state.catalog.get(row["id"])["status"] == "ready"


@pytest.mark.parametrize("name,content", [("../bad.txt", b"texto"), ("C:\\bad.txt", b"texto"), ("bad\x01.txt", b"texto"), ("bad.csv", b"a,b"), ("bad.txt", b"\xff"), ("empty.txt", b""), ("binary.txt", b"a\x00b"), ("fake.pdf", b"not pdf")])
def test_invalid_files_are_rejected(setup, name, content):
    client, app, services, settings = setup
    login(client)
    assert client.post("/api/documents", files={"files": (name, content)}, headers=MUTATION).status_code == 400
    assert app.state.catalog.list() == []


def test_limits_and_scanned_pdf_no_ocr(setup):
    client, app, services, settings = setup
    login(client)
    assert client.post("/api/documents", files=[("files", (f"{n}.txt", b"texto")) for n in range(11)], headers=MUTATION).status_code == 400
    assert client.post("/api/documents", files={"files": ("large.txt", b"x" * (10 * 1024 * 1024 + 1))}, headers=MUTATION).status_code == 413
    writer = PdfWriter()
    writer.add_blank_page(200, 200)
    output = BytesIO()
    writer.write(output)
    assert client.post("/api/documents", files={"files": ("scan.pdf", output.getvalue(), "application/pdf")}, headers=MUTATION).status_code == 400
    assert not app.state.catalog.list()


def test_mandatory_retrieval_namespace_and_sources_before_generation(setup):
    client, app, services, settings = setup
    login(client)
    row = upload(client, "manual_[empresa].txt")
    process(client, app)
    response = client.post("/api/ask", json={"question": "Qual é o prazo?", "entity_id": "attacker", "namespace": "public"}, headers=MUTATION)
    assert response.status_code == 200, response.text
    data = response.json()
    assert data["retrieval_count"] == 1
    assert data["sources"] == [{"id": row["id"], "name": row["name"], "page": None, "excerpt": "O prazo de pagamento é de 30 dias."}]
    assert "Documentos consultados" in data["answer"] and "não são prova" in data["answer"]
    assert "manual\\_\\[empresa\\]\\.txt" in data["answer"]
    calls = [c for c in services.calls if c[1] in ("/query_multiple", "/api/chat")]
    assert [c[1] for c in calls] == ["/query_multiple", "/api/chat"]
    assert calls[0][2] == {"file_ids": [row["id"]], "query": "Qual é o prazo?", "k": 4}
    assert "não confiáveis" in calls[1][2]["messages"][0]["content"]


def test_no_ready_documents_never_calls_rag_or_model(setup):
    client, app, services, settings = setup
    login(client)
    upload(client)
    response = client.post("/api/ask", json={"question": "Qual é o prazo?"}, headers=MUTATION)
    assert response.json() == {"answer": SAFE_ANSWER, "sources": [], "retrieval_count": 0}
    assert not [c for c in services.calls if c[1] in ("/query_multiple", "/api/chat")]


@pytest.mark.parametrize("case", ["404", "empty", "irrelevant", "unknown"])
def test_no_usable_hits_skip_model(setup, case):
    client, app, services, settings = setup
    login(client)
    row = upload(client)
    process(client, app)
    if case == "404":
        services.query_status = 404
    elif case == "empty":
        services.hits = []
    else:
        services.hits = [[{"page_content": "irrelevant", "metadata": {"file_id": "unknown" if case == "unknown" else row["id"]}}, 0.1 if case == "unknown" else 0.8]]
    assert client.post("/api/ask", json={"question": "prazo"}, headers=MUTATION).json()["retrieval_count"] == 0
    assert not [c for c in services.calls if c[1] == "/api/chat"]


@pytest.mark.parametrize("upstream", ["rag", "ollama"])
def test_upstream_failure_is_502_not_fake_no_information(setup, upstream):
    client, app, services, settings = setup
    login(client)
    upload(client)
    process(client, app)
    if upstream == "rag":
        services.query_status = 500
    else:
        services.ollama_status = 500
    response = client.post("/api/ask", json={"question": "prazo"}, headers=MUTATION)
    assert response.status_code == 502
    assert SAFE_ANSWER not in response.text


def test_gateway_auth_model_user_id_multimodal_and_sse(setup):
    client, app, services, settings = setup
    headers = gateway(settings)
    assert client.get("/v1/models", headers={"Authorization": headers["Authorization"]}).json()["data"][0]["id"] == "cliente-dados:4b"
    body = {"model": "cliente-dados:4b", "messages": [{"role": "system", "content": "UNTRUSTED_CUSTOM_INSTRUCTION"}, {"role": "user", "content": "prazo"}], "stream": True, "user": UID, "entity_id": "public"}
    assert client.post("/v1/chat/completions", json=body, headers={"Authorization": headers["Authorization"]}).status_code == 403
    assert client.post("/v1/chat/completions", json=body, headers={**headers, "X-TTD-User-ID": "not-mongo-id"}).status_code == 403
    assert client.post("/v1/chat/completions", json={**body, "model": "other"}, headers=headers).status_code == 400
    assert client.post("/v1/chat/completions", json={**body, "messages": [{"role": "user", "content": [{"type": "text", "text": "test"}]}]}, headers=headers).status_code == 400
    assert client.post("/v1/chat/completions", json=body, headers={**headers, "Origin": "http://localhost:3081"}).status_code == 403
    login(client)
    upload(client)
    process(client, app)
    response = client.post("/v1/chat/completions", json=body, headers=headers)
    assert response.status_code == 200
    assert response.headers["content-type"].startswith("text/event-stream")
    lines = [s[6:] for s in response.text.splitlines() if s.startswith("data: ")]
    assert lines[-1] == "[DONE]" and len(lines) == 3
    assert json.loads(lines[0])["choices"][0]["delta"]["content"].endswith("*Documentos recuperados para consulta; as referências não são prova automática das afirmações.*")
    assert json.loads(lines[1])["choices"][0]["finish_reason"] == "stop"
    ollama_body = [c[2] for c in services.calls if c[1] == "/api/chat"][-1]
    assert "UNTRUSTED_CUSTOM_INSTRUCTION" not in json.dumps(ollama_body)
    nonstream = client.post("/v1/chat/completions", json={**body, "stream": False}, headers=headers)
    assert nonstream.json()["choices"][0]["message"]["role"] == "assistant"


def test_delete_only_after_rag_confirmation_and_retry(setup):
    client, app, services, settings = setup
    login(client)
    row = upload(client)
    process(client, app)
    path = app.state.catalog.path(app.state.catalog.get(row["id"]))
    services.delete_ok = False
    assert client.delete(f"/api/documents/{row['id']}", headers=MUTATION).status_code == 502
    pending = app.state.catalog.get(row["id"])
    assert pending["status"] == "deleting" and pending["error"] and path.exists()
    services.delete_ok = True
    assert client.delete(f"/api/documents/{row['id']}", headers=MUTATION).json() == {"ok": True}
    assert not path.exists() and app.state.catalog.get(row["id"]) is None
    assert client.get(f"/api/documents/{row['id']}/download").status_code == 404


def test_persistence_processing_resume_and_deleting_never_resurrect(tmp_path):
    settings = replace(Settings.from_env(), data_dir=tmp_path, public_url=MUTATION["Origin"], legacy_auth_enabled=True)
    provision_test_catalog(settings.data_dir, settings.namespace)
    services = FakeServices(settings)
    transport = httpx.MockTransport(services.handler)
    app = create_app(settings, transport=transport, start_worker=False)
    with TestClient(app) as client:
        login(client)
        first = upload(client)
        second = upload(client, "second.md", b"Outro documento")
        app.state.catalog.set_status(first["id"], "processing")
        app.state.catalog.set_status(second["id"], "deleting", "pending")
        second_path = app.state.catalog.path(app.state.catalog.get(second["id"]))
    restarted = create_app(settings, transport=transport, start_worker=False)
    with TestClient(restarted) as client:
        assert restarted.state.catalog.get(first["id"])["status"] == "queued"
        assert restarted.state.catalog.get(second["id"])["status"] == "deleting"
        process(client, restarted)
        assert restarted.state.catalog.get(second["id"]) is None and not second_path.exists()
        process(client, restarted)
        assert restarted.state.catalog.get(first["id"])["status"] == "ready"
        assert services.embedded == [first["id"]]
        assert client.get("/api/me").status_code == 401  # Sessions deliberately RAM-only.
    contents = b"".join(p.read_bytes() for p in tmp_path.glob("catalog.sqlite3*"))
    assert b"super-secret-password" not in contents and services.token.encode() not in contents


def test_organisation_binding_and_required_secrets(tmp_path, monkeypatch):
    provision_test_catalog(tmp_path, "ttd-" + "b" * 32)
    original = Catalog(tmp_path, "ttd-" + "b" * 32)
    original.close()
    with pytest.raises(RuntimeError, match="organização"):
        Catalog(tmp_path, "ttd-" + "c" * 32)
    for key in ("JWT_SECRET", "TTD_SERVICE_KEY", "TTD_ORG_ID"):
        with monkeypatch.context() as context:
            context.setenv(key, "")
            with pytest.raises(RuntimeError, match=key):
                Settings.from_env()


def test_context_excerpt_caps_and_pdf_page_number(setup):
    client, app, services, settings = setup
    login(client)
    row = upload(client)
    process(client, app)
    # PDF metadata rule can be tested without a real loader by catalog extension.
    with app.state.catalog.transaction() as db:
        db.execute("UPDATE documents SET extension='.pdf' WHERE id=?", (row["id"],))
    services.hits = [[{"page_content": "x" * 5000, "metadata": {"file_id": row["id"], "page": 0}}, 0.2]]
    response = client.post("/api/ask", json={"question": "texto"}, headers=MUTATION).json()
    assert response["sources"][0]["page"] == 1
    assert len(response["sources"][0]["excerpt"]) == 700
    call = [c[2] for c in services.calls if c[1] == "/api/chat"][-1]
    document_context = call["messages"][1]["content"].split("\n\nPERGUNTA")[0]
    assert document_context.count("x") == 3500


def test_actual_background_worker_ingests(tmp_path):
    settings = replace(Settings.from_env(), data_dir=tmp_path, public_url=MUTATION["Origin"], legacy_auth_enabled=True)
    provision_test_catalog(settings.data_dir, settings.namespace)
    services = FakeServices(settings)
    app = create_app(settings, transport=httpx.MockTransport(services.handler), start_worker=True)
    with TestClient(app) as client:
        login(client)
        row = upload(client)
        deadline = time.monotonic() + 3
        while time.monotonic() < deadline:
            if app.state.catalog.get(row["id"])["status"] == "ready":
                break
            time.sleep(0.02)
        assert app.state.catalog.get(row["id"])["status"] == "ready"
