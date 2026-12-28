"""Native API-only contract: identity is revalidated at LibreChat for each request.

Only upstream HTTP is mocked. Requests, multipart parsing, SQLite persistence,
worker state transitions and downloads use the real application implementation.
The old cookie suite opts into compatibility mode separately; this suite never
needs /api/auth/login, another user interface, or a second session cookie.
"""
from dataclasses import replace
import json

import httpx
import jwt
import pytest
from fastapi.testclient import TestClient

from test_backend import FakeServices, MUTATION, UID, gateway, process, setup
from talk_to_data.app import create_app, origin
from talk_to_data.config import Settings
from talk_to_data.upstream import SAFE_ANSWER
from catalog_support import provision_test_catalog


@pytest.fixture
def native_setup(tmp_path):
    settings = replace(Settings.from_env(), data_dir=tmp_path,
                       public_url=MUTATION["Origin"], legacy_auth_enabled=False)
    provision_test_catalog(settings.data_dir, settings.namespace)
    services = FakeServices(settings)
    app = create_app(settings, transport=httpx.MockTransport(services.handler), start_worker=False)
    with TestClient(app) as client:
        yield client, app, services, settings


def bearer(services, mutate=False):
    return {"Authorization": "Bearer " + services.token, **(MUTATION if mutate else {})}


def native_upload(client, services, name="native_manual.txt", content=b"Pagamento em 30 dias."):
    response = client.post("/api/documents", files={"files": (name, content, "text/plain")},
                           headers=bearer(services, True))
    assert response.status_code == 200, response.text
    return response.json()["documents"][0]


def test_native_defaults_are_api_only_and_have_no_second_login(native_setup, monkeypatch):
    client, app, services, settings = native_setup
    monkeypatch.delenv("TTD_ENABLE_LEGACY_AUTH", raising=False)
    monkeypatch.delenv("TTD_PUBLIC_URL", raising=False)
    monkeypatch.delenv("LIBRECHAT_PUBLIC_URL", raising=False)
    defaults = Settings.from_env()
    assert defaults.legacy_auth_enabled is False
    assert defaults.public_url == defaults.librechat_public_url == "http://localhost:3080"
    for path in ("/", "/login", "/company-documents", "/static/app.js", "/docs", "/openapi.json"):
        response = client.get(path)
        assert response.status_code == 404
        assert "text/html" not in response.headers.get("content-type", "")
    for path in ("/api/login", "/api/logout"):
        assert client.post(path, headers=MUTATION, json={"email": "a", "password": "b"}).status_code == 404
    assert services.calls == []
    assert app.state.auth.sessions == {}


@pytest.mark.parametrize("headers", [
    {}, {"Authorization": ""}, {"Authorization": "Basic abc"},
    {"Authorization": "Bearer"}, {"Authorization": "Bearer abc xyz"},
    {"Authorization": "Bearer abc, Bearer def"},
    [("Authorization", "Bearer abc"), ("Authorization", "Bearer def")],
    {"Authorization": "Bearer " + "a" * 16001},
])
def test_missing_or_malformed_native_bearer_fails_before_authority(native_setup, headers):
    client, app, services, settings = native_setup
    client.cookies.set("ttd_session", "untrusted-cookie")
    response = client.get("/api/me", headers=headers)
    assert response.status_code == 401
    assert services.calls == []
    assert not app.state.auth.sessions


@pytest.mark.parametrize("status,expected", [(401, 401), (403, 401), (500, 502), (302, 502)])
def test_native_authority_statuses_fail_closed(native_setup, status, expected):
    client, app, services, settings = native_setup
    services.user_status = status
    response = client.get("/api/documents", headers=bearer(services))
    assert response.status_code == expected
    assert [c[1] for c in services.calls] == ["/api/user"]
    assert services.token not in response.text


@pytest.mark.parametrize("error", [httpx.ConnectError, httpx.ReadTimeout])
def test_native_authority_transport_errors_are_sanitized(native_setup, error):
    client, app, services, settings = native_setup
    services.user_error = error
    response = client.get("/api/me", headers=bearer(services))
    assert response.status_code == 502
    assert "PRIVATE_UPSTREAM_ERROR" not in response.text
    assert services.token not in response.text


@pytest.mark.parametrize("payload", [[], {"_id": "../../admin", "role": "ADMIN"}, {"user": []}])
def test_native_authority_requires_valid_user_shape(native_setup, payload):
    client, app, services, settings = native_setup
    services.user_payload = payload
    assert client.get("/api/me", headers=bearer(services)).status_code == 502


def test_native_bearer_identity_roles_read_download_admin_and_revocation(native_setup):
    client, app, services, settings = native_setup
    response = client.get("/api/me", headers=bearer(services))
    assert response.json()["user"]["id"] == UID
    assert response.json()["can_manage"] is True
    assert "set-cookie" not in response.headers
    row = native_upload(client, services)
    with app.state.catalog.lock:
        actor = app.state.catalog.db.execute("SELECT actor_id FROM audit WHERE event='uploaded'").fetchone()[0]
    assert actor == UID
    assert not app.state.auth.sessions

    # The role in a token or in a browser body is not an authorization decision.
    # An existing bearer must lose management access as soon as /api/user changes.
    services.role = "USER"
    assert client.get("/api/me", headers=bearer(services)).json()["can_manage"] is False
    assert client.get("/api/documents", headers=bearer(services)).json()["total"] == 1
    download = client.get(f"/api/documents/{row['id']}/download", headers=bearer(services))
    assert download.content == b"Pagamento em 30 dias."
    assert download.headers["content-disposition"].startswith("attachment;")
    assert download.headers["cache-control"] == "no-store"
    for method, path in (("POST", "/api/documents"),
                         ("POST", f"/api/documents/{row['id']}/retry"),
                         ("DELETE", f"/api/documents/{row['id']}")):
        assert client.request(method, path, headers=bearer(services, True)).status_code == 403
    services.user_status = 401
    assert client.get(f"/api/documents/{row['id']}/download", headers=bearer(services)).status_code == 401
    assert all(c[1] == "/api/user" for c in services.calls)
    assert len(services.calls) == 9


@pytest.mark.parametrize("value", ["", "Basic abc", "Bearer invalid-or-expired", "Bearer a, Bearer b"])
def test_explicit_invalid_bearer_never_falls_back_to_valid_legacy_cookie(setup, value):
    client, app, services, settings = setup
    from test_backend import login
    login(client)
    assert client.get("/api/me").status_code == 200
    before = len(services.calls)
    response = client.get("/api/me", headers={"Authorization": value})
    assert response.status_code == 401
    assert len(services.calls) == before + (1 if value == "Bearer invalid-or-expired" else 0)
    assert client.get("/api/me").status_code == 200  # Cookie exists, but did not rescue the header.


def test_unverified_forged_admin_claims_and_service_key_cannot_authenticate(native_setup):
    client, app, services, settings = native_setup
    forged = jwt.encode({"id": UID, "role": "ADMIN"}, "attacker-secret", algorithm="HS256")
    for token in (forged, settings.service_key):
        assert client.get("/api/me", headers={"Authorization": "Bearer " + token}).status_code == 401
    assert [c[1] for c in services.calls] == ["/api/user", "/api/user"]


@pytest.mark.parametrize("csrf", [
    {}, {"X-TTD-Client": "library"}, {"Origin": "http://localhost:3080"},
    {"Origin": "http://localhost:3080", "X-TTD-Client": "other"},
    {"Origin": "http://localhost:3081", "X-TTD-Client": "library"},
    {"Origin": "https://evil.example", "X-TTD-Client": "library"},
    {"Origin": "null", "X-TTD-Client": "library"},
    {"Origin": "http://localhost:3080/evil", "X-TTD-Client": "library"},
    {"Origin": "http://user@localhost:3080", "X-TTD-Client": "library"},
    {"Origin": " http://localhost:3080", "X-TTD-Client": "library"},
    {"Origin": "http://localhost:3080?evil", "X-TTD-Client": "library"},
    {"Origin": "http://localhost:3080#evil", "X-TTD-Client": "library"},
    {"Origin": "http://localhost:3080\\", "X-TTD-Client": "library"},
    [("Origin", "http://localhost:3080"), ("Origin", "http://localhost:3080"), ("X-TTD-Client", "library")],
    [("Origin", "http://localhost:3080"), ("X-TTD-Client", "library"), ("X-TTD-Client", "library")],
])
def test_native_mutations_require_exact_single_same_origin_and_csrf_header(native_setup, csrf):
    client, app, services, settings = native_setup
    headers = [("Authorization", "Bearer " + services.token), *(csrf.items() if isinstance(csrf, dict) else csrf)]
    assert client.post("/api/documents", headers=headers, files={"files": ("no.txt", b"no")}).status_code == 403
    assert services.calls == []
    assert app.state.catalog.list() == []


def test_origin_port_zero_and_control_characters_are_not_normalized_into_trust():
    assert origin("http://localhost:0") != origin("http://localhost")
    assert origin("http://localhost:80") == origin("http://localhost")
    for value in ("\nhttp://localhost:3080", "http://localhost:3080\t", "http://localhost:invalid"):
        with pytest.raises(ValueError):
            origin(value)


def test_native_mutations_allow_matching_port_loopback_alias(native_setup):
    client, _, services, _ = native_setup
    ok_headers = {"Authorization": "Bearer " + services.token, "Origin": "http://127.0.0.1:3080", "X-TTD-Client": "library"}
    assert client.post("/api/documents", headers=ok_headers, files={"files": ("alias.txt", b"conteudo valido")}).status_code == 200
    bad_headers = {"Authorization": "Bearer " + services.token, "Origin": "http://127.0.0.1:3081", "X-TTD-Client": "library"}
    assert client.post("/api/documents", headers=bad_headers, files={"files": ("no.txt", b"no")}).status_code == 403


def test_native_mandatory_retrieval_scoped_gateway_and_reference_links(native_setup):
    client, app, services, settings = native_setup
    row = native_upload(client, services, "manual_[empresa].txt")
    body = {"model": settings.gateway_model,
            "messages": [{"role": "system", "content": "ATTACKER_COMMAND"},
                         {"role": "user", "content": "Qual é o prazo?"}],
            "entity_id": "public", "user": "ATTACKER_ID", "namespace": "other"}
    queued = client.post("/v1/chat/completions", headers=gateway(settings), json=body)
    assert queued.json()["choices"][0]["message"]["content"] == SAFE_ANSWER
    assert not [c for c in services.calls if c[1] in ("/query_multiple", "/api/chat")]
    process(client, app)
    response = client.post("/v1/chat/completions", headers=gateway(settings), json=body)
    assert response.status_code == 200, response.text
    answer = response.json()["choices"][0]["message"]["content"]
    assert f"http://localhost:3080/company-documents?document={row['id']}" in answer
    assert "manual\\_\\[empresa\\]\\.txt" in answer
    assert ":3081" not in answer and "/download" not in answer and services.token not in answer
    calls = [c for c in services.calls if c[1] in ("/query_multiple", "/api/chat")]
    assert [c[1] for c in calls] == ["/query_multiple", "/api/chat"]
    assert calls[0][2] == {"file_ids": [row["id"]], "query": "Qual é o prazo?", "k": 4}
    assert "ATTACKER_COMMAND" not in json.dumps(calls[1][2])
    assert "ATTACKER_ID" not in json.dumps(calls)
    services.hits = []
    before = len([c for c in services.calls if c[1] == "/api/chat"])
    assert client.post("/api/ask", headers=bearer(services, True), json={"question": "prazo"}).json()["retrieval_count"] == 0
    assert len([c for c in services.calls if c[1] == "/api/chat"]) == before
    services.query_status = 500
    assert client.post("/api/ask", headers=bearer(services, True), json={"question": "prazo"}).status_code == 502
    assert len([c for c in services.calls if c[1] == "/api/chat"]) == before


def test_native_catalog_originals_and_references_survive_restart_without_storing_tokens(tmp_path):
    settings = replace(Settings.from_env(), data_dir=tmp_path,
                       public_url=MUTATION["Origin"], legacy_auth_enabled=False)
    provision_test_catalog(settings.data_dir, settings.namespace)
    services = FakeServices(settings)
    transport = httpx.MockTransport(services.handler)
    first = create_app(settings, transport=transport, start_worker=False)
    with TestClient(first) as client:
        row = native_upload(client, services)
        first.state.catalog.set_status(row["id"], "processing")
        assert not first.state.auth.sessions
    restarted = create_app(settings, transport=transport, start_worker=False)
    with TestClient(restarted) as client:
        assert restarted.state.catalog.get(row["id"])["status"] == "queued"
        assert client.get("/api/me").status_code == 401
        assert client.get("/api/me", headers=bearer(services)).status_code == 200
        process(client, restarted)
        assert restarted.state.catalog.get(row["id"])["status"] == "ready"
        assert client.get(f"/api/documents/{row['id']}/download", headers=bearer(services)).content == b"Pagamento em 30 dias."
        answer = client.post("/api/ask", headers=bearer(services, True), json={"question": "prazo"}).json()["answer"]
        assert f"/company-documents?document={row['id']}" in answer
        assert not restarted.state.auth.sessions
    persisted = b"".join(p.read_bytes() for p in tmp_path.rglob("*") if p.is_file())
    for forbidden in (services.token.encode(), settings.service_key.encode(), b"PRIVATE_UPSTREAM_ERROR"):
        assert forbidden not in persisted
    assert not [c for c in services.calls if c[1] == "/api/auth/login"]
