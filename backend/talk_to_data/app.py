"""Run: uvicorn talk_to_data.app:app --host 0.0.0.0 --port 8000 --workers 1."""
import asyncio
from contextlib import asynccontextmanager, suppress
import hashlib
from io import BytesIO
import json
import os
from pathlib import Path
import re
import time
import unicodedata
from urllib.parse import unquote, urlsplit
import uuid

import httpx
from fastapi import FastAPI, HTTPException, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import FileResponse, JSONResponse, PlainTextResponse, Response, StreamingResponse
from pypdf import PdfReader
from starlette.datastructures import UploadFile
from starlette.exceptions import HTTPException as StarletteHTTPException

from .aegisbox.ai_security import run_ai_security_assessment
from .aegisbox.compliance import (
    VALID_ASSESSMENT_STATUSES,
    build_compliance_snapshot,
    render_compliance_report_markdown,
)
from .aegisbox.correlation import run_correlation
from .aegisbox.db import SecurityRepository, utcnow_iso
from .aegisbox.scanners import (
    SCANNER_CATALOG_META,
    detect_scanner_status,
    load_target_registry,
    parse_external_sensor_payload,
)
from .aegisbox.sovereignty import (
    CLASSIFICATION_VALUES,
    VERIFICATION_VALUES,
    collect_sovereignty_snapshot,
)
from .auth import Auth, COOKIE
from .catalog import Catalog, public_document
from .config import Settings
from .control_center import ControlCenterService
from .knowledge.adaptive_eval import default_benchmark_corpus, run_reproducible_benchmark
from .knowledge.adaptive_ingestion import AdaptiveIngestionEngine, AdaptiveIngestionPausedError
from .knowledge.chunking import load_document_pages
from .knowledge.doc_intel import (
    HUMAN_DECISIONS,
    analyze_catalog_document,
    analyze_document_content,
    build_validation_report_markdown,
    compare_catalog_documents,
    extract_document_xray,
)
from .knowledge.doc_studio import (
    build_redline_docx_bytes,
    build_validation_redline_docx_bytes,
    extract_docx_placeholders,
    fill_docx_template_bytes,
    generate_document_draft,
    list_studio_catalog,
    markdown_to_docx_bytes,
    markdown_to_pdf_bytes,
)
from .knowledge.domains import DOMAIN_PROFILES, VALIDATION_STATUSES
from .knowledge.embedding_manager import EmbeddingManager, EmbeddingProviderError
from .knowledge.extractor import extract_document_to_graph, resolve_tenant_id
from .knowledge.graphrag import run_graphrag_search
from .knowledge.impact import analyze_impact
from .knowledge.repository import KnowledgeRepository, public_kg_row, tenant_scope_hash
from .knowledge.resource_manager import ResourceManager
from .knowledge.retrieval import find_shortest_path, structured_graph_query, traverse_graph
from .tenancy import TenantResolver, redact_internal_tenant_ids
from .upstream import Upstream, extract_extended_text
from .worker import Worker


class BodyTooLarge(Exception):
    pass


class BodyLimitMiddleware:
    """Bound chunked bodies as well as Content-Length, before multipart buffering."""
    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            return await self.app(scope, receive, send)
        path = scope["path"]
        method = scope["method"]
        if path == "/api/documents" and method == "POST":
            limit = 105 * 1024 * 1024
        elif (
            (path in ("/api/documents/generate", "/api/documents/export-docx", "/api/documents/export-pdf") and method == "POST")
            or (re.fullmatch(r"/api/documents/[a-fA-F0-9]{32}/content", path) and method == "PUT")
            or (re.fullmatch(r"/api/documents/[a-fA-F0-9]{32}/fill-template", path) and method == "POST")
        ):
            limit = 512 * 1024
        else:
            limit = 128 * 1024
        headers = dict(scope["headers"])
        try:
            length = int(headers.get(b"content-length", b"0"))
        except ValueError:
            length = limit + 1
        if length < 0 or length > limit:
            return await JSONResponse({"detail": "Pedido demasiado grande."}, 413)(scope, receive, send)
        total = 0
        async def bounded_receive():
            nonlocal total
            message = await receive()
            if message["type"] == "http.request":
                total += len(message.get("body", b""))
                if total > limit:
                    raise BodyTooLarge()
            return message
        try:
            await self.app(scope, bounded_receive, send)
        except BodyTooLarge:
            await JSONResponse({"detail": "Pedido demasiado grande."}, 413)(scope, receive, send)


def origin(url):
    # urlsplit strips some leading whitespace/control characters. Check the
    # original spelling first so malformed Origins cannot normalize into trust.
    if not isinstance(url, str) or not re.fullmatch(r"https?://[^/?#\\\s]+/?", url, re.IGNORECASE):
        raise ValueError("Invalid origin")
    parsed = urlsplit(url)
    # Origin is an HTTP origin, not a URL prefix. Reject credentials, paths,
    # opaque "null", multiple origins, and invalid ports instead of normalizing
    # an attacker-controlled URL into our trusted localhost origin.
    if parsed.scheme.lower() not in ("http", "https") or not parsed.hostname or parsed.username or parsed.password or parsed.path not in ("", "/") or parsed.query or parsed.fragment:
        raise ValueError("Invalid origin")
    port = parsed.port if parsed.port is not None else (443 if parsed.scheme == "https" else 80)
    return (parsed.scheme.lower(), parsed.hostname, port)


def allowed_origins(public_url, extra_raw=""):
    """Return trusted origins plus exact same-scheme/port localhost <-> 127.0.0.1 sibling."""
    allowed = set()

    def _add(raw):
        scheme, host, port = origin(raw)
        allowed.add((scheme, host, port))
        if host == "localhost":
            allowed.add((scheme, "127.0.0.1", port))
        elif host == "127.0.0.1":
            allowed.add((scheme, "localhost", port))

    _add(public_url)
    for part in str(extra_raw or "").split(","):
        cleaned = part.strip()
        if cleaned:
            _add(cleaned)
    return allowed


def validate_file(name, content, *, extended_formats: bool = False):
    name = unicodedata.normalize("NFC", name or "")
    decoded_name = unquote(name)
    if not name or len(name) > 180 or len(name.encode("utf-8")) > 512 or any(unicodedata.category(c).startswith("C") for c in decoded_name) or any(c in decoded_name for c in ("/", "\\", ":")):
        raise HTTPException(400, "Nome de ficheiro inválido. Use apenas o nome, sem caminhos ou caracteres de controlo.")
    extension = Path(name).suffix.lower()
    allowed = (".txt", ".md", ".pdf", ".docx", ".xlsx", ".csv", ".html", ".htm") if extended_formats else (".txt", ".md", ".pdf")
    if extension not in allowed:
        msg = (
            "Formato não suportado. Use TXT, Markdown, PDF com texto, DOCX, XLSX, CSV ou HTML."
            if extended_formats
            else "Apenas TXT UTF-8, Markdown e PDF com texto são suportados."
        )
        raise HTTPException(400, msg)
    if not content:
        raise HTTPException(400, "Não é possível adicionar um ficheiro vazio.")
    if extension in (".txt", ".md", ".csv", ".html", ".htm"):
        try:
            text = content.decode("utf-8-sig")
        except UnicodeDecodeError:
            raise HTTPException(400, "O texto deve estar codificado em UTF-8.") from None
        if not text.strip() or "\x00" in text:
            raise HTTPException(400, "O ficheiro não contém texto UTF-8 válido para consulta.")
        if extension in (".csv", ".html", ".htm") and not extract_extended_text(extension, content).strip():
            raise HTTPException(400, "O ficheiro não contém texto extraível para indexação.")
    elif extension in (".docx", ".xlsx"):
        try:
            extracted = extract_extended_text(extension, content)
            if not extracted.strip():
                raise ValueError("Empty document")
        except Exception:
            raise HTTPException(400, f"O ficheiro {extension} não pôde ser lido ou não contém texto extraível.") from None
    else:
        if not content.startswith(b"%PDF-"):
            raise HTTPException(400, "O ficheiro não é um PDF válido.")
        try:
            reader = PdfReader(BytesIO(content), strict=False)
            if reader.is_encrypted or len(reader.pages) > 2000:
                raise ValueError("Unsupported PDF")
            if not any((page.extract_text() or "").strip() for page in reader.pages):
                raise ValueError("No text")
        except Exception:
            raise HTTPException(400, "O PDF deve conter texto extraível, não estar protegido e ter até 2000 páginas. Não há OCR.") from None
    return name, extension


async def json_body(request):
    try:
        data = await request.json()
    except (ValueError, UnicodeDecodeError):
        raise HTTPException(400, "JSON inválido.") from None
    if not isinstance(data, dict):
        raise HTTPException(400, "O pedido deve conter um objeto JSON.")
    return data


def question_text(value):
    if not isinstance(value, str) or not value.strip():
        raise HTTPException(400, "Escreva uma pergunta em texto. Conteúdo multimodal não é suportado.")
    if len(value) > 4000:
        raise HTTPException(400, "A pergunta pode ter no máximo 4000 caracteres.")
    return value.strip()


def create_app(settings=None, *, transport=None, start_worker=None, tcp_probe=None):
    settings = settings or Settings.from_env()  # Fail immediately on empty signing/namespace secrets.
    read_only_mode = bool(getattr(settings, "read_only_mode", False))
    worker_requested = bool(getattr(settings, "start_worker", True) if start_worker is None else start_worker)
    @asynccontextmanager
    async def lifespan(application):
        if read_only_mode and not settings.aegisbox_db_dsn:
            raise RuntimeError("O modo read-only exige PostgreSQL runtime; SQLite runtime pode executar migrations.")
        catalog = Catalog(
            settings.data_dir,
            settings.namespace,
            multi_tenant=getattr(settings, "tenancy_mode", "single-tenant") == "multi-tenant",
            read_only=read_only_mode,
        )
        repo = SecurityRepository(
            dsn=settings.aegisbox_db_dsn,
            sqlite_path=None if settings.aegisbox_db_dsn else (settings.data_dir / "aegisbox_security.sqlite3"),
            default_tenant_id=settings.namespace,
            read_only=read_only_mode,
        )
        knowledge_repo = KnowledgeRepository(
            dsn=settings.aegisbox_db_dsn,
            sqlite_path=None if settings.aegisbox_db_dsn else (settings.data_dir / "aegisbox_knowledge.sqlite3"),
            read_only=read_only_mode,
        )
        if not read_only_mode:
            runtime_tenants = getattr(settings, "worker_tenant_ids", ()) or (settings.namespace,)
            for tenant_id in runtime_tenants:
                for target in load_target_registry().values():
                    if target.allows_tenant(tenant_id):
                        repo.upsert_asset(target.target_id, target.name, target.asset_type, str(target.path), criticality=target.criticality, exposure=target.exposure, tenant_id=tenant_id)
            existing_scanners = {s["scanner_id"] for s in repo.list_scanners()}
            for sid in SCANNER_CATALOG_META:
                # Never clobber live binaries registered by the external scanner_worker container.
                if sid not in existing_scanners and repo.backend == "sqlite":
                    repo.upsert_scanner(detect_scanner_status(sid))

        client = httpx.AsyncClient(transport=transport, follow_redirects=False, trust_env=False, limits=httpx.Limits(max_connections=12, max_keepalive_connections=6))
        auth = Auth(settings, client)
        resource_manager = ResourceManager(security_repo=repo, default_profile=settings.adaptive_ingestion_profile)
        embedding_manager = EmbeddingManager(
            repo=knowledge_repo,
            ollama_url=settings.ollama_url,
            model_id=settings.embedding_model,
            http_client=client,
        )
        adaptive_engine = AdaptiveIngestionEngine(
            knowledge_repo=knowledge_repo,
            embedding_manager=embedding_manager,
            resource_manager=resource_manager,
            security_repo=repo,
            catalog=catalog,
            settings=settings,
        )
        upstream = Upstream(settings, client, catalog, knowledge_repo=knowledge_repo, embedding_manager=embedding_manager)
        if getattr(settings, "tenancy_mode", "single-tenant") == "single-tenant":
            persisted_chat = repo.get_config("active_chat_model", tenant_id=settings.namespace)
            if isinstance(persisted_chat, str) and persisted_chat.strip():
                upstream.chat_model_override = persisted_chat.strip()
        worker = Worker(
            catalog,
            upstream,
            knowledge_repo=knowledge_repo,
            security_repo=repo,
            settings=settings,
            adaptive_engine=adaptive_engine,
            resource_manager=resource_manager,
        )
        control_center = ControlCenterService(
            settings,
            client,
            catalog,
            tcp_probe=tcp_probe,
            repo=repo,
            get_chat_model=upstream.current_chat_model,
            knowledge_repo=knowledge_repo,
            adaptive_engine=adaptive_engine,
            resource_manager=resource_manager,
            embedding_manager=embedding_manager,
        )
        application.state.catalog = catalog
        application.state.repo = repo
        application.state.knowledge_repo = knowledge_repo
        application.state.resource_manager = resource_manager
        application.state.embedding_manager = embedding_manager
        application.state.adaptive_engine = adaptive_engine
        application.state.auth = auth
        application.state.upstream = upstream
        application.state.worker = worker
        application.state.control_center = control_center
        application.state.read_only_mode = read_only_mode
        if not read_only_mode:
            if getattr(settings, "tenancy_mode", "single-tenant") == "multi-tenant":
                catalog.recover_all()
            else:
                catalog.recover()
        worker_enabled = worker_requested and not read_only_mode
        application.state.worker_started = worker_enabled
        task = asyncio.create_task(worker.run()) if worker_enabled else None
        application.state.ready = True
        try:
            yield
        finally:
            application.state.ready = False
            worker.stopping = True
            if task:
                task.cancel()
                with suppress(asyncio.CancelledError):
                    await task
            auth.sessions.clear()
            await client.aclose()
            knowledge_repo.close()
            repo.close()
            catalog.close()

    application = FastAPI(title="Talk to Data", lifespan=lifespan, docs_url=None, redoc_url=None, openapi_url=None)
    application.state.ready = False
    application.state.settings = settings
    application.state.upload_lock = asyncio.Lock()
    application.add_middleware(BodyLimitMiddleware)
    trusted_origins = allowed_origins(settings.public_url, os.environ.get("TTD_ALLOWED_ORIGINS", ""))

    @application.middleware("http")
    async def security(request, call_next):
        # The /v1 gateway is server-to-server only: ANY browser Origin header,
        # including on GET /v1/models, is forbidden. No CORS middleware is added.
        tenant_override = (
            "tenant_id" in request.query_params
            or bool(request.headers.get("x-tenant-id"))
            or bool(request.headers.get("x-aegisbox-tenant-id"))
        )
        if read_only_mode and request.method not in ("GET", "HEAD", "OPTIONS"):
            response = JSONResponse({"detail": "Serviço em modo read-only."}, 405, headers={"Allow": "GET, HEAD, OPTIONS"})
        elif read_only_mode and tenant_override:
            # Reject before TenantResolver can append a denial audit row.
            response = JSONResponse({"detail": "Contexto de tenant não pode ser substituído em modo read-only."}, 403)
        elif request.url.path.startswith("/v1/") and "origin" in request.headers:
            response = JSONResponse({"detail": "Origem não autorizada."}, 403)
        elif request.method in ("POST", "DELETE", "PUT", "PATCH"):
            origins = request.headers.getlist("origin")
            try:
                bad_origin = bool(origins) and (len(origins) != 1 or origin(origins[0]) not in trusted_origins)
            except ValueError:
                bad_origin = True
            library_route = request.url.path.startswith("/api/")
            if bad_origin or (library_route and not origins):
                response = JSONResponse({"detail": "Origem não autorizada."}, 403)
            elif library_route and request.headers.getlist("X-TTD-Client") != ["library"]:
                response = JSONResponse({"detail": "Cabeçalho de proteção CSRF em falta."}, 403)
            else:
                response = await call_next(request)
        else:
            response = await call_next(request)
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["Content-Security-Policy"] = "default-src 'self'; script-src 'self'; style-src 'self'; img-src 'self' data:; connect-src 'self'; font-src 'self'; object-src 'none'; base-uri 'self'; frame-ancestors 'none'; form-action 'self'"
        response.headers["Referrer-Policy"] = "no-referrer"
        response.headers["X-Frame-Options"] = "DENY"
        response.headers["Permissions-Policy"] = "camera=(), microphone=(), geolocation=()"
        if request.url.path.startswith(("/api/", "/v1/")):
            response.headers["Cache-Control"] = "no-store"
        return response

    @application.exception_handler(RequestValidationError)
    async def validation_error(request, exc):
        return JSONResponse({"detail": "Pedido inválido."}, 422)

    @application.exception_handler(BodyTooLarge)
    async def body_error(request, exc):
        return JSONResponse({"detail": "Pedido demasiado grande."}, 413)

    @application.exception_handler(Exception)
    async def unexpected_error(request, exc):
        return JSONResponse({"detail": "Erro interno. Tente novamente; nenhum detalhe confidencial é apresentado."}, 500)

    def me_result(user):
        return {
            "user": user,
            "can_manage": application.state.auth.can_manage(user),
            "can_upload_personal": True,
            "company_name": "Documentos da empresa",
            "chat_url": settings.librechat_public_url,
        }

    @application.get("/health")
    async def health():
        ready = application.state.ready
        return JSONResponse({"status": "ok" if ready else "starting", "ready": ready, "scope": "single-company"}, 200 if ready else 503)

    async def require_workspace_user(request: Request):
        return await application.state.auth.authenticate(request)

    def _can_view_doc_intel_record(catalog, tid: str, document_id: str | None, user_id: str) -> bool:
        if not document_id or str(document_id).startswith("adhoc-"):
            return True
        row = catalog.get(str(document_id), tenant_id=tid)
        return bool(row and catalog.can_access(row, user_id=user_id))

    def resolve_verified_tenant(request: Request, user: dict, body: dict | None = None) -> str:
        return TenantResolver.verify_request_tenant(
            request,
            settings,
            user,
            body,
            security_repo=application.state.repo,
        ).tenant_id

    @application.get("/api/control-center")
    async def control_center_snapshot(request: Request):
        user = await require_workspace_user(request)
        tid = resolve_verified_tenant(request, user)
        return await application.state.control_center.collect_snapshot(
            user=user,
            can_manage=application.state.auth.can_manage(user),
            ready=application.state.ready,
            tenant_id=tid,
        )

    @application.get("/api/control-center/infrastructure")
    async def control_center_infrastructure(request: Request):
        user = await require_workspace_user(request)
        tid = resolve_verified_tenant(request, user)
        data = await application.state.control_center.collect_infrastructure(ready=application.state.ready, tenant_id=tid)
        data.pop("_probes", None)
        return data

    @application.get("/api/control-center/models")
    async def control_center_models(request: Request):
        user = await require_workspace_user(request)
        resolve_verified_tenant(request, user)
        return await application.state.control_center.collect_models()

    @application.get("/api/control-center/knowledge")
    async def control_center_knowledge(request: Request):
        user = await require_workspace_user(request)
        tid = resolve_verified_tenant(request, user)
        return await application.state.control_center.collect_knowledge(tenant_id=tid)

    @application.get("/api/control-center/security")
    async def control_center_security(request: Request):
        user = await require_workspace_user(request)
        tid = resolve_verified_tenant(request, user)
        return application.state.control_center.collect_security(tenant_id=tid)

    @application.get("/api/control-center/audit")
    async def control_center_audit(request: Request, limit: str | None = None, offset: str | None = None, source: str | None = None, q: str | None = None):
        user = await require_workspace_user(request)
        tid = resolve_verified_tenant(request, user)
        if limit is None:
            parsed_limit = 50
        else:
            if not re.fullmatch(r"[1-9][0-9]*", limit):
                raise HTTPException(400, "Parâmetro limit inválido.")
            parsed_limit = int(limit)
            if not 1 <= parsed_limit <= 200:
                raise HTTPException(400, "O parâmetro limit deve estar entre 1 e 200.")
        if offset is None:
            parsed_offset = 0
        else:
            if not re.fullmatch(r"(?:0|[1-9][0-9]*)", offset):
                raise HTTPException(400, "Parâmetro offset inválido.")
            parsed_offset = int(offset)
            if not 0 <= parsed_offset <= 100_000:
                raise HTTPException(400, "O parâmetro offset deve estar entre 0 e 100000.")
        clean_source = source.strip()[:40] if source else None
        clean_q = q.strip()[:64] if q else None
        return application.state.control_center.collect_audit(limit=parsed_limit, offset=parsed_offset, source=clean_source, query=clean_q, tenant_id=tid)

    @application.post("/api/control-center/models/active-chat")
    async def control_center_set_active_chat_model(request: Request):
        user = await require_workspace_user(request)
        data = await json_body(request)
        tid = resolve_verified_tenant(request, user, data)
        model_name = str(data.get("model") or "").strip()
        if not model_name or len(model_name) > 128:
            raise HTTPException(400, "Indique um nome de modelo válido.")
        models_info = await application.state.control_center.collect_models()
        installed_chat = {m["name"] for m in models_info["llm_models"]}
        if model_name not in installed_chat:
            raise HTTPException(400, f"Modelo '{model_name}' não está instalado para chat no Ollama.")
        application.state.upstream.chat_model_override = model_name
        application.state.repo.set_config("active_chat_model", model_name, user["id"], tenant_id=tid)
        cid = "mod-" + uuid.uuid4().hex[:12]
        application.state.repo.append_audit(source="models", category="model_governance", action="active_chat_model_changed", resource=model_name, actor_id=user["id"], result="success", correlation_id=cid, metadata={"model": model_name}, tenant_id=tid)
        return {"ok": True, "configured_chat_model": model_name}

    @application.delete("/api/control-center/models/{model_name:path}")
    async def control_center_delete_model(model_name: str, request: Request):
        user = await require_workspace_user(request)
        tid = resolve_verified_tenant(request, user)
        clean = model_name.strip()
        if not re.fullmatch(r"[A-Za-z0-9._:-]{1,128}", clean):
            raise HTTPException(400, "Identificador de modelo inválido.")
        if clean in (application.state.upstream.current_chat_model(), settings.embedding_model):
            raise HTTPException(409, "Não é possível remover o modelo de chat ou embedding atualmente configurado.")
        try:
            resp = await application.state.upstream.client.request("DELETE", settings.ollama_url + "/api/delete", json={"name": clean}, timeout=30)
            if resp.status_code not in (200, 404):
                raise HTTPException(502, "Ollama recusou a eliminação do modelo.")
        except httpx.HTTPError:
            raise HTTPException(502, "Ollama indisponível.") from None
        cid = "mod-" + uuid.uuid4().hex[:12]
        application.state.repo.append_audit(source="models", category="model_governance", action="model_deleted", resource=clean, actor_id=user["id"], result="success", correlation_id=cid, metadata={}, tenant_id=tid)
        return {"ok": True, "deleted": clean}

    @application.post("/api/control-center/rag/evaluate")
    async def control_center_rag_evaluate(request: Request):
        user = await require_workspace_user(request)
        data = await json_body(request)
        tid = resolve_verified_tenant(request, user, data)
        raw_queries = data.get("queries") or ["Qual o âmbito e política documentada?"]
        if not isinstance(raw_queries, list) or not 1 <= len(raw_queries) <= 5:
            raise HTTPException(400, "Indique entre 1 e 5 perguntas de avaliação.")
        results = []
        ready_docs = {r["id"]: r for r in application.state.catalog.list(tenant_id=tid) if r["status"] == "ready"}
        for q in raw_queries:
            q_text = question_text(q)
            if not ready_docs:
                results.append({"query": q_text, "hits_count": 0, "usable_hits": 0, "max_distance": None, "status": "no_ready_documents"})
                continue
            try:
                resp = await application.state.upstream.client.post(
                    settings.rag_url + "/query_multiple",
                    json={"file_ids": list(ready_docs), "query": q_text, "k": 4},
                    headers=application.state.upstream.rag_headers(),
                    timeout=30,
                )
                hits = resp.json() if resp.status_code == 200 else []
            except (httpx.HTTPError, ValueError):
                hits = []
            usable = [h for h in hits if isinstance(h, (list, tuple)) and len(h) == 2 and isinstance(h[1], (int, float)) and h[1] <= settings.retrieval_distance]
            distances = [round(float(h[1]), 4) for h in hits if isinstance(h, (list, tuple)) and len(h) == 2 and isinstance(h[1], (int, float))]
            results.append({"query": q_text, "hits_count": len(hits), "usable_hits": len(usable), "best_distance": min(distances) if distances else None, "status": "ok" if usable else "no_hits_within_threshold"})
        cid = "rag-" + uuid.uuid4().hex[:12]
        application.state.repo.append_audit(source="rag", category="rag_evaluation", action="rag_evaluation_executed", resource=settings.collection_name, actor_id=user["id"], result="success", correlation_id=cid, metadata={"queries": len(results)}, tenant_id=tid)
        return {"collection_name": settings.collection_name, "retrieval_distance_threshold": settings.retrieval_distance, "ready_documents": len(ready_docs), "results": results}

    @application.get("/api/control-center/security/targets")
    async def control_center_security_targets(request: Request):
        user = await require_workspace_user(request)
        tid = resolve_verified_tenant(request, user)
        return {"targets": [t.to_public() for t in load_target_registry().values() if t.allows_tenant(tid)]}

    @application.post("/api/control-center/security/scans")
    async def control_center_start_scan(request: Request):
        user = await require_workspace_user(request)
        data = await json_body(request)
        tid = resolve_verified_tenant(request, user, data)
        scanner_id = str(data.get("scanner_id") or "").strip().lower()
        target_id = str(data.get("target_id") or "").strip().lower()
        if scanner_id not in SCANNER_CATALOG_META:
            raise HTTPException(400, "Scanner não reconhecido.")
        if scanner_id in ("wazuh", "suricata", "zeek"):
            raise HTTPException(400, f"'{scanner_id}' opera por ingestão passiva/agente externo (`/ingest/{scanner_id}`), não por execução direta.")
        targets = load_target_registry()
        target = targets.get(target_id)
        if not target or not target.allows_tenant(tid):
            raise HTTPException(400, "Alvo inválido: apenas alvos registados em AEGISBOX_TARGETS_JSON e autorizados para este tenant são permitidos.")
        cid = "scan-" + uuid.uuid4().hex[:12]
        job = application.state.repo.create_scan_job(scanner_id, target.target_id, str(target.path), user["id"], cid, tenant_id=tid)
        application.state.repo.append_audit(source="security_api", category="security_scan", action=f"scan_queued:{scanner_id}", resource=target.target_id, actor_id=user["id"], result="queued", correlation_id=cid, metadata={"job_id": job["job_id"]}, tenant_id=tid)
        return JSONResponse({"job": redact_internal_tenant_ids(job)}, 202)

    @application.get("/api/control-center/security/jobs")
    async def control_center_security_jobs(request: Request, limit: int = 50):
        user = await require_workspace_user(request)
        tid = resolve_verified_tenant(request, user)
        return {"jobs": redact_internal_tenant_ids(application.state.repo.list_scan_jobs(limit=limit, tenant_id=tid))}

    @application.get("/api/control-center/security/findings")
    async def control_center_security_findings(request: Request, scanner_id: str | None = None, severity: str | None = None, status: str | None = None, asset_id: str | None = None, limit: int = 100, offset: int = 0):
        user = await require_workspace_user(request)
        tid = resolve_verified_tenant(request, user)
        rows, total = application.state.repo.list_findings(scanner_id=scanner_id, severity=severity, status=status, asset_id=asset_id, limit=limit, offset=offset, tenant_id=tid)
        return {"findings": redact_internal_tenant_ids(rows), "total_count": total, "limit": limit, "offset": offset}

    @application.patch("/api/control-center/security/findings/{finding_id}")
    async def control_center_update_finding(finding_id: str, request: Request):
        user = await require_workspace_user(request)
        data = await json_body(request)
        tid = resolve_verified_tenant(request, user, data)
        new_status = str(data.get("status") or "").strip()
        if new_status not in ("open", "in_progress", "resolved", "accepted_risk", "false_positive"):
            raise HTTPException(400, "Estado de remediação inválido.")
        note = str(data.get("note") or "")[:500]
        updated = application.state.repo.update_finding_status(finding_id, new_status, user["id"], note, tenant_id=tid)
        if not updated:
            raise HTTPException(404, "Achado não encontrado.")
        cid = "fnd-" + uuid.uuid4().hex[:12]
        application.state.repo.append_audit(source="security_api", category="finding_management", action="finding_status_updated", resource=finding_id, actor_id=user["id"], result="success", correlation_id=cid, metadata={"new_status": new_status}, tenant_id=tid)
        run_correlation(application.state.repo, tenant_id=tid)
        return {"finding": redact_internal_tenant_ids(updated)}

    @application.get("/api/control-center/security/sboms")
    async def control_center_security_sboms(request: Request):
        user = await require_workspace_user(request)
        tid = resolve_verified_tenant(request, user)
        return {"sboms": redact_internal_tenant_ids(application.state.repo.list_sbom_artifacts(limit=50, tenant_id=tid))}

    @application.get("/api/control-center/security/correlations")
    async def control_center_security_correlations(request: Request):
        user = await require_workspace_user(request)
        tid = resolve_verified_tenant(request, user)
        return {"correlations": redact_internal_tenant_ids(run_correlation(application.state.repo, tenant_id=tid))}

    @application.post("/api/control-center/security/ingest/{sensor_id}")
    async def control_center_ingest_sensor(sensor_id: str, request: Request):
        user = await require_workspace_user(request)
        if sensor_id not in ("wazuh", "suricata", "zeek"):
            raise HTTPException(404, "Sensor não suportado.")
        data = await json_body(request)
        tid = resolve_verified_tenant(request, user, data)
        events = data.get("events")
        asset_id = str(data.get("asset_id") or "external-sensor-host")[:64]
        if not isinstance(events, list) or not events or len(events) > 200:
            raise HTTPException(400, "Envie entre 1 e 200 eventos no campo `events`.")
        cid = "ing-" + uuid.uuid4().hex[:12]
        job = application.state.repo.create_scan_job(sensor_id, asset_id, f"ingest://{sensor_id}", user["id"], cid, tenant_id=tid)
        normalized = parse_external_sensor_payload(sensor_id, events, job_id=job["job_id"], asset_id=asset_id)
        for item in normalized:
            application.state.repo.upsert_finding(item, tenant_id=tid)
        application.state.repo.complete_scan_job(job["job_id"], status="completed", scanner_version="external-ingest", duration_ms=1, findings_count=len(normalized), summary={"ingested": len(normalized)}, tenant_id=tid)
        run_correlation(application.state.repo, tenant_id=tid)
        application.state.repo.append_audit(source="security_api", category="sensor_ingest", action=f"sensor_events_ingested:{sensor_id}", resource=asset_id, actor_id=user["id"], result="success", correlation_id=cid, metadata={"count": len(normalized)}, tenant_id=tid)
        return {"ok": True, "job_id": job["job_id"], "ingested_count": len(normalized)}

    @application.get("/api/control-center/ai-security")
    async def control_center_ai_security(request: Request):
        user = await require_workspace_user(request)
        tid = resolve_verified_tenant(request, user)
        return application.state.control_center.collect_ai_security(tenant_id=tid)

    @application.post("/api/control-center/ai-security/assessments")
    async def control_center_run_ai_security(request: Request):
        user = await require_workspace_user(request)
        data = await json_body(request)
        tid = resolve_verified_tenant(request, user, data)
        target_model = str(data.get("target_model") or "").strip() or None
        cid = "ais-" + uuid.uuid4().hex[:12]
        assessment = await run_ai_security_assessment(
            repo=application.state.repo,
            client=application.state.upstream.client,
            settings=settings,
            app_state=application.state,
            requested_by=user["id"],
            correlation_id=cid,
            target_model=target_model or application.state.upstream.current_chat_model(),
            tenant_id=tid,
        )
        return JSONResponse({"assessment": redact_internal_tenant_ids(assessment)}, 201)

    @application.get("/api/control-center/ai-security/assessments/{assessment_id}")
    async def control_center_get_ai_assessment(assessment_id: str, request: Request):
        user = await require_workspace_user(request)
        tid = resolve_verified_tenant(request, user)
        row = application.state.repo.get_ai_assessment(assessment_id, tenant_id=tid)
        if not row:
            raise HTTPException(404, "Avaliação de AI Security não encontrada.")
        return {"assessment": redact_internal_tenant_ids(row)}

    @application.get("/api/control-center/compliance")
    async def control_center_compliance(request: Request):
        user = await require_workspace_user(request)
        tid = resolve_verified_tenant(request, user)
        return build_compliance_snapshot(application.state.repo, tenant_id=tid)

    @application.patch("/api/control-center/compliance/controls/{control_id}")
    async def control_center_update_compliance_control(control_id: str, request: Request):
        user = await require_workspace_user(request)
        data = await json_body(request)
        tid = resolve_verified_tenant(request, user, data)
        st = str(data.get("assessment_status") or "").strip()
        if st not in VALID_ASSESSMENT_STATUSES:
            raise HTTPException(400, "Estado de conformidade inválido.")
        gaps_text = str(data.get("gaps_text") or "")[:2000]
        remediation = str(data.get("remediation_action") or "")[:2000]
        updated = application.state.repo.update_compliance_control(control_id, assessment_status=st, gaps_text=gaps_text, remediation_action=remediation, reviewer_id=user["id"], tenant_id=tid)
        if not updated:
            raise HTTPException(404, "Controlo de conformidade não encontrado.")
        cid = "cmp-" + uuid.uuid4().hex[:12]
        application.state.repo.append_audit(source="compliance", category="compliance_assessment", action="control_assessed", resource=control_id, actor_id=user["id"], result="success", correlation_id=cid, metadata={"assessment_status": st}, tenant_id=tid)
        return {"control": redact_internal_tenant_ids(updated)}

    @application.post("/api/control-center/compliance/controls/{control_id}/evidence")
    async def control_center_add_compliance_evidence(control_id: str, request: Request):
        user = await require_workspace_user(request)
        data = await json_body(request)
        tid = resolve_verified_tenant(request, user, data)
        title = str(data.get("title") or "").strip()[:240]
        reference = str(data.get("reference") or "").strip()[:500]
        ev_type = str(data.get("evidence_type") or "policy").strip()[:64]
        notes = str(data.get("notes") or "")[:1000]
        if not title or not reference:
            raise HTTPException(400, "Indique título e referência da evidência.")
        ev = application.state.repo.add_compliance_evidence(control_id, evidence_type=ev_type, title=title, reference=reference, submitted_by=user["id"], notes=notes, tenant_id=tid)
        if not ev:
            raise HTTPException(404, "Controlo de conformidade não encontrado.")
        cid = "cmp-" + uuid.uuid4().hex[:12]
        application.state.repo.append_audit(source="compliance", category="compliance_evidence", action="evidence_added", resource=control_id, actor_id=user["id"], result="success", correlation_id=cid, metadata={"evidence_id": ev["evidence_id"], "evidence_type": ev_type}, tenant_id=tid)
        return JSONResponse({"evidence": redact_internal_tenant_ids(ev)}, 201)

    @application.get("/api/control-center/compliance/report")
    async def control_center_compliance_report(request: Request, format: str = "json"):
        user = await require_workspace_user(request)
        tid = resolve_verified_tenant(request, user)
        snap = build_compliance_snapshot(application.state.repo, tenant_id=tid)
        if format == "markdown":
            return PlainTextResponse(render_compliance_report_markdown(snap), media_type="text/markdown; charset=utf-8")
        return {"generated_at": utcnow_iso(), **snap}

    @application.get("/api/control-center/sovereignty")
    async def control_center_sovereignty(request: Request):
        user = await require_workspace_user(request)
        tid = resolve_verified_tenant(request, user)
        models = await application.state.control_center.collect_models()
        return collect_sovereignty_snapshot(repo=application.state.repo, settings=settings, live_models=models["llm_models"] + models["embedding_models"], tenant_id=tid)

    @application.post("/api/control-center/sovereignty/records")
    async def control_center_add_sovereignty_record(request: Request):
        user = await require_workspace_user(request)
        data = await json_body(request)
        tid = resolve_verified_tenant(request, user, data)
        pillar = str(data.get("pillar") or "").strip()
        if pillar not in ("infrastructure", "ai_model", "supply_chain", "data"):
            raise HTTPException(400, "Pilar de soberania inválido.")
        name = str(data.get("name") or "").strip()[:160]
        provider = str(data.get("provider_or_publisher") or "").strip()[:160]
        ctrl_cls = str(data.get("control_classification") or "unverified").strip()
        ver_st = str(data.get("verification_status") or "unverified").strip()
        if not name or not provider or ctrl_cls not in CLASSIFICATION_VALUES or ver_st not in VERIFICATION_VALUES:
            raise HTTPException(400, "Dados do registo de soberania inválidos.")
        rec = application.state.repo.upsert_sovereignty_record({
            "pillar": pillar,
            "name": name,
            "provider_or_publisher": provider,
            "jurisdiction": str(data.get("jurisdiction") or "unknown")[:120],
            "residency": str(data.get("residency") or "unknown")[:120],
            "control_classification": ctrl_cls,
            "license": str(data.get("license") or "unknown")[:120],
            "dependency_type": str(data.get("dependency_type") or "declared")[:80],
            "verification_status": ver_st,
            "evidence_note": str(data.get("evidence_note") or "")[:1000],
        }, tenant_id=tid)
        cid = "sov-" + uuid.uuid4().hex[:12]
        application.state.repo.append_audit(source="sovereignty", category="sovereignty_inventory", action="sovereignty_record_created", resource=rec["record_id"], actor_id=user["id"], result="success", correlation_id=cid, metadata={"pillar": pillar}, tenant_id=tid)
        return JSONResponse({"record": redact_internal_tenant_ids(rec)}, 201)

    @application.patch("/api/control-center/sovereignty/records/{record_id}")
    async def control_center_update_sovereignty_record(record_id: str, request: Request):
        user = await require_workspace_user(request)
        data = await json_body(request)
        tid = resolve_verified_tenant(request, user, data)
        existing = next((r for r in application.state.repo.list_sovereignty_records(tenant_id=tid) if r["record_id"] == record_id), None)
        if not existing:
            raise HTTPException(404, "Registo de soberania não encontrado.")
        merged = {**existing}
        for field in ("jurisdiction", "residency", "control_classification", "verification_status", "evidence_note", "license"):
            if field in data and data[field] is not None:
                merged[field] = str(data[field]).strip()[:500]
        if merged["control_classification"] not in CLASSIFICATION_VALUES or merged["verification_status"] not in VERIFICATION_VALUES:
            raise HTTPException(400, "Classificação ou estado de verificação inválido.")
        updated = application.state.repo.upsert_sovereignty_record(merged, tenant_id=tid)
        cid = "sov-" + uuid.uuid4().hex[:12]
        application.state.repo.append_audit(source="sovereignty", category="sovereignty_inventory", action="sovereignty_record_updated", resource=record_id, actor_id=user["id"], result="success", correlation_id=cid, metadata={"verification_status": updated["verification_status"]}, tenant_id=tid)
        return {"record": redact_internal_tenant_ids(updated)}

    @application.get("/api/control-center/platform/config")
    async def control_center_platform_config(request: Request):
        user = await require_workspace_user(request)
        tid = resolve_verified_tenant(request, user)
        cfg = application.state.repo.list_all_config(tenant_id=tid)
        return {
            "deployment_profile": cfg.get("deployment_profile", settings.deployment_profile),
            "modules_enabled": cfg.get("modules_enabled", {"security": True, "ai_security": True, "compliance": True, "sovereignty": True, "rag": True}),
            "instance_label": cfg.get("instance_label", "AegisBox Europe Node"),
            "active_chat_model": application.state.upstream.current_chat_model(),
            "embedding_model": settings.embedding_model,
            "collection_name": settings.collection_name,
        }

    @application.patch("/api/control-center/platform/config")
    async def control_center_update_platform_config(request: Request):
        user = await require_workspace_user(request)
        data = await json_body(request)
        tid = resolve_verified_tenant(request, user, data)
        cid = "cfg-" + uuid.uuid4().hex[:12]
        if "deployment_profile" in data:
            prof = str(data["deployment_profile"]).strip()
            if prof not in ("entry_16gb", "mid_32gb", "enterprise_64gb", "unconfigured"):
                raise HTTPException(400, "Perfil de hardware inválido.")
            application.state.repo.set_config("deployment_profile", prof, user["id"], tenant_id=tid)
        if "modules_enabled" in data and isinstance(data["modules_enabled"], dict):
            cleaned = {str(k)[:32]: bool(v) for k, v in data["modules_enabled"].items() if k in ("security", "ai_security", "compliance", "sovereignty", "rag")}
            application.state.repo.set_config("modules_enabled", cleaned, user["id"], tenant_id=tid)
        if "instance_label" in data:
            application.state.repo.set_config("instance_label", str(data["instance_label"]).strip()[:80], user["id"], tenant_id=tid)
        application.state.repo.append_audit(source="platform", category="configuration_change", action="platform_config_updated", resource="platform_config", actor_id=user["id"], result="success", correlation_id=cid, metadata={"keys": sorted(data.keys())}, tenant_id=tid)
        return await control_center_platform_config(request)

    @application.get("/api/control-center/export/config")
    async def control_center_export_config(request: Request):
        user = await require_workspace_user(request)
        tid = resolve_verified_tenant(request, user)
        # Strictly sanitized: never exports JWT_SECRET, TTD_SERVICE_KEY, MONGO/POSTGRES passwords.
        return {
            "exported_at": utcnow_iso(),
            "version": application.state.control_center.collect_security(tenant_id=tid).get("status"),
            "platform": await control_center_platform_config(request),
            "settings_sanitized": {
                "public_url": settings.public_url,
                "chat_model": application.state.upstream.current_chat_model(),
                "embedding_model": settings.embedding_model,
                "collection_name": settings.collection_name,
                "extended_formats": settings.extended_formats,
                "retrieval_distance": settings.retrieval_distance,
                "max_documents": settings.max_documents,
            },
            "targets": [t.to_public() for t in load_target_registry().values() if t.allows_tenant(tid)],
        }

    @application.get("/api/control-center/export/diagnostics")
    async def control_center_export_diagnostics(request: Request):
        user = await require_workspace_user(request)
        tid = resolve_verified_tenant(request, user)
        snap = await application.state.control_center.collect_snapshot(user=user, can_manage=application.state.auth.can_manage(user), ready=application.state.ready, audit_limit=50, audit_offset=0, tenant_id=tid)
        return {
            "exported_at": utcnow_iso(),
            "version": snap["version"],
            "overview": snap["overview"],
            "infrastructure": snap["infrastructure"],
            "models": snap["models"],
            "knowledge": {k: v for k, v in snap["knowledge"].items() if k != "recent_documents"},
            "security_summary": snap["security"]["findings_summary"],
            "compliance_summary": snap["compliance"]["summary"] if snap["compliance"] else None,
            "sovereignty_summary": snap["sovereignty"]["summary"] if snap["sovereignty"] else None,
            "platform": snap["platform"],
        }

    @application.get("/api/knowledge/health")
    async def knowledge_health(request: Request):
        user = await application.state.auth.authenticate(request)
        tid = resolve_verified_tenant(request, user)
        stats = application.state.knowledge_repo.get_statistics(tid)
        return {
            "status": "operational",
            "tenant_scope": tenant_scope_hash(tid),
            "backend": stats["backend"],
            "schema": stats["schema"],
            "migration_version": stats["migration_version"],
            "rls_enforced": stats["rls_enforced"],
            "domains_available": list(DOMAIN_PROFILES.keys()),
        }

    @application.get("/api/knowledge/statistics")
    async def knowledge_statistics(request: Request):
        user = await application.state.auth.authenticate(request)
        tid = resolve_verified_tenant(request, user)
        return application.state.control_center.collect_knowledge_graph(tid)

    @application.get("/api/knowledge/entities")
    async def knowledge_list_entities(
        request: Request,
        entity_type: str | None = None,
        domain: str | None = None,
        validation_status: str | None = None,
        q: str | None = None,
        limit: int = 50,
        offset: int = 0,
    ):
        user = await application.state.auth.authenticate(request)
        tid = resolve_verified_tenant(request, user)
        items, total = application.state.knowledge_repo.list_entities(
            tid, entity_type=entity_type, domain=domain, validation_status=validation_status, query=q, limit=limit, offset=offset
        )
        return {"entities": [public_kg_row(i) for i in items], "total_count": total, "limit": limit, "offset": offset}

    @application.post("/api/knowledge/entities/search")
    async def knowledge_search_entities(request: Request):
        user = await application.state.auth.authenticate(request)
        data = await json_body(request)
        tid = resolve_verified_tenant(request, user, data)
        items, total = application.state.knowledge_repo.list_entities(
            tid,
            entity_type=data.get("entity_type"),
            domain=data.get("domain"),
            validation_status=data.get("validation_status"),
            query=data.get("query"),
            limit=int(data.get("limit") or 50),
            offset=int(data.get("offset") or 0),
        )
        return {"entities": [public_kg_row(i) for i in items], "total_count": total}

    @application.get("/api/knowledge/entities/{entity_id}")
    async def knowledge_get_entity(entity_id: str, request: Request):
        user = await application.state.auth.authenticate(request)
        tid = resolve_verified_tenant(request, user)
        ent = application.state.knowledge_repo.get_entity(tid, entity_id)
        if not ent:
            raise HTTPException(404, "Entidade não encontrada neste tenant.")
        facts = application.state.knowledge_repo.list_facts_for_entity(tid, entity_id)
        rels = application.state.knowledge_repo.get_entity_relationships(tid, entity_id)
        ev = application.state.knowledge_repo.get_entity_evidence(tid, entity_id)
        versions = application.state.knowledge_repo.list_versions(tid, entity_id=entity_id, limit=25)
        return {
            "entity": public_kg_row(ent),
            "facts": [public_kg_row(f) for f in facts],
            "relationships": [public_kg_row(r) for r in rels],
            "evidence": [public_kg_row(e) for e in ev],
            "versions": [public_kg_row(v) for v in versions],
        }

    @application.patch("/api/knowledge/entities/{entity_id}/status")
    async def knowledge_update_entity_status(entity_id: str, request: Request):
        user = await require_workspace_user(request)
        data = await json_body(request)
        tid = resolve_verified_tenant(request, user, data)
        st = str(data.get("validation_status") or "").strip().upper()
        if st not in VALIDATION_STATUSES:
            raise HTTPException(400, "Estado de validação inválido.")
        updated = application.state.knowledge_repo.set_entity_validation_status(tid, entity_id, st)
        if not updated:
            raise HTTPException(404, "Entidade não encontrada.")
        application.state.repo.append_audit(
            source="knowledge_graph",
            category="entity_validation",
            action="entity_status_updated",
            resource=entity_id,
            actor_id=user["id"],
            result="success",
            correlation_id="kgv-" + uuid.uuid4().hex[:12],
            metadata={"validation_status": st, "tenant_scope": tenant_scope_hash(tid)},
            tenant_id=tid,
        )
        return {"entity": public_kg_row(updated)}

    @application.get("/api/knowledge/entities/{entity_id}/relationships")
    async def knowledge_entity_relationships(entity_id: str, request: Request, relationship_type: str | None = None, valid_at: str | None = None, limit: int = 100):
        user = await application.state.auth.authenticate(request)
        tid = resolve_verified_tenant(request, user)
        if not application.state.knowledge_repo.get_entity(tid, entity_id):
            raise HTTPException(404, "Entidade não encontrada neste tenant.")
        return {"relationships": application.state.knowledge_repo.get_entity_relationships(tid, entity_id, relationship_type=relationship_type, valid_at=valid_at, limit=limit)}

    @application.get("/api/knowledge/entities/{entity_id}/evidence")
    async def knowledge_entity_evidence(entity_id: str, request: Request, limit: int = 50):
        user = await application.state.auth.authenticate(request)
        tid = resolve_verified_tenant(request, user)
        if not application.state.knowledge_repo.get_entity(tid, entity_id):
            raise HTTPException(404, "Entidade não encontrada neste tenant.")
        return {"evidence": application.state.knowledge_repo.get_entity_evidence(tid, entity_id, limit=limit)}

    @application.post("/api/knowledge/graph/traverse")
    async def knowledge_graph_traverse(request: Request):
        user = await application.state.auth.authenticate(request)
        data = await json_body(request)
        tid = resolve_verified_tenant(request, user, data)
        start_id = str(data.get("entity_id") or "").strip()
        if not start_id:
            raise HTTPException(400, "Indique `entity_id` inicial.")
        try:
            return traverse_graph(
                application.state.knowledge_repo,
                tid,
                start_id,
                depth=data.get("depth"),
                relationship_types=data.get("relationship_types"),
                domain=data.get("domain"),
                validation_status=data.get("validation_status"),
                valid_at=data.get("valid_at"),
                limit=int(data.get("limit") or 50),
            )
        except ValueError as exc:
            raise HTTPException(400, str(exc)) from None

    @application.post("/api/knowledge/graph/path")
    async def knowledge_graph_path(request: Request):
        user = await application.state.auth.authenticate(request)
        data = await json_body(request)
        tid = resolve_verified_tenant(request, user, data)
        src_id = str(data.get("source_entity_id") or "").strip()
        tgt_id = str(data.get("target_entity_id") or "").strip()
        if not src_id or not tgt_id:
            raise HTTPException(400, "Indique `source_entity_id` e `target_entity_id`.")
        try:
            return find_shortest_path(application.state.knowledge_repo, tid, src_id, tgt_id, max_depth=int(data.get("max_depth") or 4))
        except ValueError as exc:
            raise HTTPException(400, str(exc)) from None

    @application.post("/api/knowledge/graph/query")
    async def knowledge_graph_query(request: Request):
        user = await application.state.auth.authenticate(request)
        data = await json_body(request)
        tid = resolve_verified_tenant(request, user, data)
        if "sql" in data or "raw_sql" in data:
            raise HTTPException(400, "Consultas SQL arbitrárias não são permitidas; utilize apenas o esquema estruturado validado.")
        try:
            return structured_graph_query(application.state.knowledge_repo, tid, data)
        except ValueError as exc:
            raise HTTPException(400, str(exc)) from None

    @application.post("/api/knowledge/extraction/{document_id}")
    async def knowledge_extract_document(document_id: str, request: Request):
        user = await require_workspace_user(request)
        data = await json_body(request) if (await request.body()) else {}
        tid = resolve_verified_tenant(request, user, data)
        row = application.state.catalog.get(document_id, tenant_id=tid)
        if not row or not application.state.catalog.can_access(row, user_id=user["id"]):
            raise HTTPException(404, "Documento não encontrado no catálogo.")
        try:
            res = await extract_document_to_graph(
                knowledge_repo=application.state.knowledge_repo,
                security_repo=application.state.repo,
                catalog=application.state.catalog,
                settings=settings,
                tenant_id=tid,
                document_id=document_id,
                actor_id=user["id"],
                explicit_domain=data.get("domain"),
                incremental=bool(data.get("incremental", True)),
                use_llm=bool(data.get("use_llm", False)),
                http_client=application.state.upstream.client,
                chat_model=application.state.upstream.current_chat_model(),
            )
            return res
        except ValueError as exc:
            raise HTTPException(400, str(exc)) from None

    @application.get("/api/knowledge/extraction/jobs")
    async def knowledge_list_extraction_jobs(request: Request, limit: int = 50):
        user = await application.state.auth.authenticate(request)
        tid = resolve_verified_tenant(request, user)
        return {"jobs": application.state.knowledge_repo.list_extraction_jobs(tid, limit=limit)}

    @application.get("/api/knowledge/extraction/jobs/{job_id}")
    async def knowledge_get_extraction_job(job_id: str, request: Request):
        user = await application.state.auth.authenticate(request)
        tid = resolve_verified_tenant(request, user)
        job = application.state.knowledge_repo.get_extraction_job(tid, job_id)
        if not job:
            raise HTTPException(404, "Trabalho de extração não encontrado.")
        return {"job": job}

    @application.post("/api/knowledge/graphrag/search")
    async def knowledge_graphrag_search(request: Request):
        user = await application.state.auth.authenticate(request)
        data = await json_body(request)
        tid = resolve_verified_tenant(request, user, data)
        try:
            res = await run_graphrag_search(
                repo=application.state.knowledge_repo,
                tenant_id=tid,
                query=question_text(data.get("query")),
                strategy=str(data.get("strategy") or "AUTO"),
                domain=data.get("domain"),
                catalog=application.state.catalog,
                http_client=application.state.upstream.client,
                rag_url=settings.rag_url,
                rag_headers=application.state.upstream.rag_headers(),
                retrieval_distance=settings.retrieval_distance,
                top_k=int(data.get("top_k") or 6),
                embedding_manager=application.state.embedding_manager,
                include_semantic_units=True,
            )
            application.state.repo.append_audit(
                source="knowledge_graph",
                category="graphrag_search",
                action="graphrag_executed",
                resource=res["effective_strategy"],
                actor_id=user["id"],
                result="success",
                correlation_id="gr-" + uuid.uuid4().hex[:12],
                metadata={"total_results": res["total_results"], "latency_ms": res["latency_ms"]},
                tenant_id=tid,
            )
            return res
        except ValueError as exc:
            raise HTTPException(400, str(exc)) from None

    @application.post("/api/knowledge/impact/analyze")
    async def knowledge_impact_analyze(request: Request):
        user = await application.state.auth.authenticate(request)
        data = await json_body(request)
        tid = resolve_verified_tenant(request, user, data)
        try:
            res = analyze_impact(
                application.state.knowledge_repo,
                tid,
                entity_id=data.get("entity_id"),
                query=data.get("query"),
                depth=int(data.get("depth") or 3),
                limit=int(data.get("limit") or 100),
            )
            return res
        except ValueError as exc:
            raise HTTPException(400, str(exc)) from None

    @application.post("/api/document-intelligence/analyze")
    async def doc_intel_analyze(request: Request):
        user = await require_workspace_user(request)
        data = await json_body(request)
        tid = resolve_verified_tenant(request, user, data)
        doc_id = str(data.get("document_id") or "").strip()
        review_type = str(data.get("review_type") or "auto").strip().lower()
        if doc_id:
            row = application.state.catalog.get(doc_id, tenant_id=tid)
            if not row or not application.state.catalog.can_access(row, user_id=user["id"]):
                raise HTTPException(404, "Documento não encontrado.")
            try:
                return JSONResponse(
                    analyze_catalog_document(
                        repo=application.state.knowledge_repo,
                        security_repo=application.state.repo,
                        catalog=application.state.catalog,
                        tenant_id=tid,
                        document_id=doc_id,
                        review_type=review_type,
                        actor_id=user["id"],
                    ),
                    201,
                )
            except ValueError as exc:
                raise HTTPException(404, str(exc)) from None
        raw_text = str(data.get("text") or "").strip()
        doc_name = str(data.get("document_name") or "documento_avulso.txt").strip()[:160]
        if not raw_text:
            raise HTTPException(400, "Indique `document_id` existente ou `text` para análise.")
        res = analyze_document_content(
            repo=application.state.knowledge_repo,
            tenant_id=tid,
            document_id="adhoc-" + uuid.uuid4().hex[:12],
            document_name=doc_name,
            text=raw_text[:65536],
            review_type=review_type,
            requested_by=user["id"],
        )
        application.state.repo.append_audit(
            source="document_intelligence",
            category="document_review",
            action="adhoc_document_analyzed",
            resource=doc_name,
            actor_id=user["id"],
            result="success",
            correlation_id=res["job"]["id"],
            metadata={"findings": len(res["findings"])},
            tenant_id=tid,
        )
        return JSONResponse(res, 201)

    @application.get("/api/document-intelligence/jobs")
    async def doc_intel_list_jobs(request: Request, limit: int = 30):
        user = await require_workspace_user(request)
        tid = resolve_verified_tenant(request, user)
        jobs = application.state.knowledge_repo.list_doc_intel_jobs(tid, limit=limit)
        return {
            "jobs": [
                j
                for j in jobs
                if _can_view_doc_intel_record(application.state.catalog, tid, j.get("document_id"), user["id"])
            ]
        }

    @application.get("/api/document-intelligence/jobs/{job_id}")
    async def doc_intel_get_job(job_id: str, request: Request):
        user = await require_workspace_user(request)
        tid = resolve_verified_tenant(request, user)
        job = application.state.knowledge_repo.get_doc_intel_job(tid, job_id)
        if not job or not _can_view_doc_intel_record(application.state.catalog, tid, job.get("document_id"), user["id"]):
            raise HTTPException(404, "Trabalho de Document Intelligence não encontrado.")
        return {"job": job}

    @application.get("/api/document-intelligence/findings/{finding_id}")
    async def doc_intel_get_finding(finding_id: str, request: Request):
        user = await require_workspace_user(request)
        tid = resolve_verified_tenant(request, user)
        row = application.state.knowledge_repo.get_doc_intel_finding(tid, finding_id)
        if not row or not _can_view_doc_intel_record(application.state.catalog, tid, row.get("document_id"), user["id"]):
            raise HTTPException(404, "Achado documental não encontrado.")
        return {"finding": row}

    @application.post("/api/document-intelligence/findings/{finding_id}/decision")
    async def doc_intel_decide_finding(finding_id: str, request: Request):
        user = await require_workspace_user(request)
        data = await json_body(request)
        tid = resolve_verified_tenant(request, user, data)
        existing = application.state.knowledge_repo.get_doc_intel_finding(tid, finding_id)
        if not existing or not _can_view_doc_intel_record(application.state.catalog, tid, existing.get("document_id"), user["id"]):
            raise HTTPException(404, "Achado documental não encontrado.")
        decision = str(data.get("decision") or "").strip().upper()
        if decision not in HUMAN_DECISIONS:
            raise HTTPException(400, f"Decisão inválida. Utilize: {', '.join(HUMAN_DECISIONS)}.")
        note = str(data.get("note") or "")[:1000]
        updated = application.state.knowledge_repo.decide_doc_intel_finding(
            tid, finding_id, decision=decision, reviewer_id=user["id"], note=note
        )
        if not updated:
            raise HTTPException(404, "Achado documental não encontrado.")
        application.state.repo.append_audit(
            source="document_intelligence",
            category="finding_decision",
            action=f"correction_decision:{decision}",
            resource=finding_id,
            actor_id=user["id"],
            result="success",
            correlation_id="did-" + uuid.uuid4().hex[:12],
            metadata={"decision": decision, "document_id": updated["document_id"]},
            tenant_id=tid,
        )
        return {"finding": updated}

    @application.post("/api/document-intelligence/compare")
    async def doc_intel_compare(request: Request):
        user = await require_workspace_user(request)
        data = await json_body(request)
        tid = resolve_verified_tenant(request, user, data)
        left_id = str(data.get("left_document_id") or "").strip()
        right_id = str(data.get("right_document_id") or "").strip()
        if not left_id or not right_id:
            raise HTTPException(400, "Indique `left_document_id` e `right_document_id`.")
        left_row = application.state.catalog.get(left_id, tenant_id=tid)
        right_row = application.state.catalog.get(right_id, tenant_id=tid)
        if (
            not left_row
            or not right_row
            or not application.state.catalog.can_access(left_row, user_id=user["id"])
            or not application.state.catalog.can_access(right_row, user_id=user["id"])
        ):
            raise HTTPException(404, "Documento não encontrado no catálogo.")
        try:
            return compare_catalog_documents(
                catalog=application.state.catalog,
                left_document_id=left_id,
                right_document_id=right_id,
                tenant_id=tid,
            )
        except ValueError as exc:
            raise HTTPException(404, str(exc)) from None

    # ── Adaptive Ingestion Engine Endpoints ───────────────────────────────────

    @application.get("/api/adaptive-ingestion/status")
    async def adaptive_ingestion_status(request: Request):
        user = await require_workspace_user(request)
        tid = resolve_verified_tenant(request, user)
        return application.state.control_center.collect_adaptive_ingestion(tid)

    @application.get("/api/adaptive-ingestion/config")
    async def adaptive_ingestion_get_config(request: Request):
        user = await require_workspace_user(request)
        tid = resolve_verified_tenant(request, user)
        return application.state.resource_manager.get_config(tenant_id=tid)

    @application.patch("/api/adaptive-ingestion/config")
    async def adaptive_ingestion_patch_config(request: Request):
        user = await require_workspace_user(request)
        data = await json_body(request)
        tid = resolve_verified_tenant(request, user, data)
        try:
            updated = application.state.resource_manager.update_config(
                profile=data.get("profile"),
                batch_size=data.get("batch_size"),
                max_workers=data.get("max_workers"),
                overlap_tokens=data.get("overlap_tokens"),
                paused=data.get("paused"),
                updated_by=user["id"],
                tenant_id=tid,
            )
        except (ValueError, TypeError) as exc:
            raise HTTPException(400, str(exc)) from None
        application.state.repo.append_audit(
            source="adaptive_ingestion",
            category="config_change",
            action="adaptive_profile_updated",
            resource=updated["profile"],
            actor_id=user["id"],
            result="success",
            correlation_id="aic-" + uuid.uuid4().hex[:12],
            metadata={"batch_size": updated["batch_size"], "max_workers": updated["max_workers"], "paused": updated["paused"]},
            tenant_id=tid,
        )
        return updated

    @application.post("/api/adaptive-ingestion/pause")
    async def adaptive_ingestion_pause(request: Request):
        user = await require_workspace_user(request)
        tid = resolve_verified_tenant(request, user)
        updated = application.state.resource_manager.update_config(paused=True, updated_by=user["id"], tenant_id=tid)
        application.state.repo.append_audit(
            source="adaptive_ingestion",
            category="operations",
            action="adaptive_ingestion_paused",
            resource="adaptive_worker",
            actor_id=user["id"],
            result="success",
            correlation_id="aip-" + uuid.uuid4().hex[:12],
            metadata={},
            tenant_id=tid,
        )
        return updated

    @application.post("/api/adaptive-ingestion/resume")
    async def adaptive_ingestion_resume(request: Request):
        user = await require_workspace_user(request)
        tid = resolve_verified_tenant(request, user)
        updated = application.state.resource_manager.update_config(paused=False, updated_by=user["id"], tenant_id=tid)
        application.state.worker.wake.set()
        application.state.repo.append_audit(
            source="adaptive_ingestion",
            category="operations",
            action="adaptive_ingestion_resumed",
            resource="adaptive_worker",
            actor_id=user["id"],
            result="success",
            correlation_id="air-" + uuid.uuid4().hex[:12],
            metadata={},
            tenant_id=tid,
        )
        return updated

    @application.get("/api/adaptive-ingestion/jobs")
    async def adaptive_ingestion_jobs(request: Request, limit: int = 30):
        user = await require_workspace_user(request)
        tid = resolve_verified_tenant(request, user)
        jobs = application.state.knowledge_repo.list_adaptive_jobs(tid, limit=limit)
        return {"jobs": [public_kg_row(j) for j in jobs]}

    @application.get("/api/adaptive-ingestion/units/{unit_id}")
    async def adaptive_ingestion_get_unit(unit_id: str, request: Request):
        user = await require_workspace_user(request)
        tid = resolve_verified_tenant(request, user)
        unit = application.state.knowledge_repo.get_semantic_unit(tid, unit_id)
        if not unit:
            raise HTTPException(404, "Unidade semântica não encontrada.")
        return {"unit": public_kg_row(unit)}

    @application.post("/api/adaptive-ingestion/ingest/{document_id}")
    async def adaptive_ingestion_trigger_doc(document_id: str, request: Request):
        user = await require_workspace_user(request)
        data = await json_body(request)
        tid = resolve_verified_tenant(request, user, data)
        doc_row = application.state.catalog.get(document_id, tenant_id=tid)
        if not doc_row or not application.state.catalog.can_access(doc_row, user_id=user["id"]):
            raise HTTPException(404, "Documento não encontrado.")
        prio = max(1, min(int(data.get("priority") or 1), 4))
        gen_emb = bool(data.get("generate_embeddings", False))
        force = bool(data.get("force_reprocess", False))
        job = application.state.knowledge_repo.enqueue_adaptive_job(
            tid,
            document_id=document_id,
            filename=doc_row["name"],
            priority=prio,
            strategy="auto",
            profile=application.state.resource_manager.get_config(tenant_id=tid)["profile"],
        )
        try:
            res = await application.state.adaptive_engine.ingest_catalog_document(
                tenant_id=tid,
                document_id=document_id,
                priority=prio,
                actor_id=user["id"],
                force_reprocess=force,
                generate_embeddings=gen_emb,
                sync_kg=bool(data.get("sync_kg", True)),
                respect_backpressure=not bool(data.get("bypass_backpressure", False)),
                job_id=job["id"],
            )
            return {"job": public_kg_row(application.state.knowledge_repo.list_adaptive_jobs(tid, limit=1)[0]), "result": res}
        except AdaptiveIngestionPausedError as exc:
            return JSONResponse({"detail": str(exc), "paused": True, "job_id": job["id"]}, 409)
        except EmbeddingProviderError as exc:
            return JSONResponse({"detail": str(exc), "job_id": job["id"]}, 502)

    @application.post("/api/adaptive-ingestion/benchmark")
    async def adaptive_ingestion_benchmark(request: Request):
        user = await require_workspace_user(request)
        tid = resolve_verified_tenant(request, user)
        docs, cases = default_benchmark_corpus()
        probe = await application.state.embedding_manager.probe_available_models()
        res = await run_reproducible_benchmark(
            docs=docs,
            cases=cases,
            embedding_manager=application.state.embedding_manager,
            ollama_probe=probe,
            postgres_pgvector_live=bool(settings.aegisbox_db_dsn),
        )
        application.state.repo.append_audit(
            source="adaptive_ingestion",
            category="benchmark",
            action="adaptive_benchmark_executed",
            resource=res["execution_tier"],
            actor_id=user["id"],
            result="success",
            correlation_id="aib-" + uuid.uuid4().hex[:12],
            metadata={"cases": res["evaluation_cases"]},
            tenant_id=tid,
        )
        return res

    @application.get("/api/me")
    async def me(request: Request):
        return me_result(await application.state.auth.authenticate(request))

    @application.post("/api/login")
    async def login(request: Request):
        if not settings.legacy_auth_enabled:
            raise HTTPException(404, "Use a sessão existente do LibreChat.")
        data = await json_body(request)
        email, password = data.get("email"), data.get("password")
        if not isinstance(email, str) or not 1 <= len(email) <= 320 or not isinstance(password, str) or not 1 <= len(password) <= 1024:
            raise HTTPException(400, "Introduza email e palavra-passe válidos.")
        user, cookie, max_age = await application.state.auth.login(email.strip(), password, request.client.host if request.client else "unknown")
        response = JSONResponse(me_result(user))
        response.set_cookie(COOKIE, cookie, max_age=max_age, httponly=True, samesite="strict", secure=settings.public_url.startswith("https://"), path="/")
        return response

    @application.post("/api/logout")
    async def logout(request: Request):
        if not settings.legacy_auth_enabled:
            raise HTTPException(404, "Use a sessão existente do LibreChat.")
        try:
            sid = application.state.auth.sid(request)
            application.state.auth.sessions.pop(sid, None)
        except HTTPException:
            pass
        response = JSONResponse({"ok": True})
        response.delete_cookie(COOKIE, path="/", httponly=True, samesite="strict")
        return response

    @application.get("/api/documents")
    async def documents(request: Request):
        user = await application.state.auth.authenticate(request)
        tid = resolve_verified_tenant(request, user)
        scope_filter = request.query_params.get("scope", "all").strip().lower()
        if scope_filter not in ("all", "corporate", "personal", "reference"):
            raise HTTPException(400, "Filtro de âmbito inválido.")
        all_visible = application.state.catalog.list_visible(tenant_id=tid, user_id=user["id"], scope_filter="all")
        corp_total = sum(1 for r in all_visible if (r.get("scope") or "corporate") == "corporate")
        pers_total = sum(1 for r in all_visible if r.get("scope") == "personal")
        ref_total = sum(1 for r in all_visible if r.get("scope") == "reference")
        rows = all_visible if scope_filter == "all" else [r for r in all_visible if (r.get("scope") or "corporate") == scope_filter]
        return {
            "documents": [public_document(r, viewer_user_id=user["id"]) for r in rows],
            "total": len(rows),
            "corporate_total": corp_total,
            "personal_total": pers_total,
            "reference_total": ref_total,
            "max_file_mb": 10,
        }

    @application.post("/api/documents")
    async def upload(request: Request):
        user = await application.state.auth.authenticate(request)
        tid = resolve_verified_tenant(request, user)
        try:
            form = await request.form(max_files=settings.max_batch, max_fields=12)
        except BodyTooLarge:
            raise
        except StarletteHTTPException:
            raise HTTPException(400, "Carregue até 10 ficheiros por pedido.") from None
        try:
            raw_scope = form.get("scope")
            doc_scope = str(raw_scope).strip().lower() if isinstance(raw_scope, str) and raw_scope.strip() else "corporate"
            if doc_scope not in ("corporate", "personal", "reference"):
                raise HTTPException(400, "Âmbito documental inválido. Use 'corporate', 'personal' ou 'reference'.")
            if doc_scope in ("corporate", "reference") and not application.state.auth.can_manage(user):
                raise HTTPException(403, "Só administradores podem gerir documentos corporativos ou base legal.")
            files = form.getlist("files")
            if not 1 <= len(files) <= settings.max_batch or any(not isinstance(f, UploadFile) for f in files) or any(k not in ("files", "scope") for k in form):
                raise HTTPException(400, "Use o campo files, com 1 a 10 ficheiros.")
            validated = []
            for file in files:
                # python-multipart strips Windows directory names for legacy clients;
                # reject their raw representation rather than silently accepting it.
                disposition = file.headers.get("content-disposition", "")
                raw_match = re.search(r'filename\s*=\s*"([^"]*)"', disposition, re.IGNORECASE)
                if raw_match and any(c in unquote(raw_match.group(1)) for c in ("/", "\\", ":")):
                    raise HTTPException(400, "Nome de ficheiro inválido: caminhos não são aceites.")
                content = await file.read(settings.max_file_bytes + 1)
                if len(content) > settings.max_file_bytes:
                    raise HTTPException(413, "Cada ficheiro pode ter no máximo 10 MB.")
                name, extension = await asyncio.to_thread(validate_file, file.filename, content, extended_formats=settings.extended_formats)
                validated.append((name, extension, content, hashlib.sha256(content).hexdigest()))
            created, duplicates = [], []
            async with application.state.upload_lock:
                catalog = application.state.catalog
                new_digests = {item[3] for item in validated if not catalog.by_hash(item[3], tenant_id=tid)}
                non_ref_count = sum(
                    1 for r in catalog.list(tenant_id=tid) if (r.get("scope") or "corporate") != "reference"
                )
                if doc_scope != "reference" and non_ref_count + len(new_digests) > settings.max_documents:
                    raise HTTPException(400, "A biblioteca pode ter no máximo 200 documentos. Elimine documentos antes de adicionar outros.")
                for name, extension, content, digest in validated:
                    if catalog.by_hash(digest, tenant_id=tid):
                        duplicates.append(name)
                        continue
                    identifier = uuid.uuid4().hex
                    path = catalog.path({"id": identifier, "namespace": tid, "extension": extension}, tenant_id=tid)
                    temporary = path.with_suffix(".part")
                    try:
                        with temporary.open("xb") as handle:
                            handle.write(content)
                            handle.flush()
                            os.fsync(handle.fileno())
                        os.replace(temporary, path)
                        catalog.insert(identifier, name, extension, len(content), digest, user["id"], tenant_id=tid)
                        catalog.set_document_scope(
                            identifier,
                            scope=doc_scope,
                            owner_user_id=user["id"] if doc_scope == "personal" else None,
                            tenant_id=tid,
                        )
                        row = catalog.get(identifier, tenant_id=tid)
                    except Exception:
                        temporary.unlink(missing_ok=True)
                        # Retain a successfully written original on unexpected catalog failures.
                        raise HTTPException(500, "Não foi possível guardar o documento. Verifique o espaço disponível.") from None
                    created.append(public_document(row, viewer_user_id=user["id"]))
                application.state.worker.wake.set()
            return {"documents": created, "duplicates": duplicates}
        finally:
            await form.close()

    @application.post("/api/documents/{identifier}/retry")
    async def retry(identifier: str, request: Request):
        user = await application.state.auth.authenticate(request)
        tid = resolve_verified_tenant(request, user)
        catalog = application.state.catalog
        row = catalog.get(identifier, tenant_id=tid)
        if not row or not catalog.can_access(row, user_id=user["id"]):
            raise HTTPException(404, "Documento não encontrado.")
        if not catalog.can_modify(row, user_id=user["id"], is_admin=application.state.auth.can_manage(user)):
            raise HTTPException(403, "Só administradores podem gerir documentos corporativos.")
        if row["status"] != "error":
            raise HTTPException(409, "Só documentos com erro podem ser preparados novamente. Para eliminação pendente, tente eliminar outra vez.")
        catalog.set_status(identifier, "queued", expected="error", actor=user["id"], tenant_id=tid)
        application.state.worker.wake.set()
        return {"document": public_document(catalog.get(identifier, tenant_id=tid), viewer_user_id=user["id"])}

    @application.delete("/api/documents/{identifier}")
    async def delete(identifier: str, request: Request):
        user = await application.state.auth.authenticate(request)
        tid = resolve_verified_tenant(request, user)
        catalog, worker = application.state.catalog, application.state.worker
        row = catalog.get(identifier, tenant_id=tid)
        if not row or not catalog.can_access(row, user_id=user["id"]):
            raise HTTPException(404, "Documento não encontrado.")
        if not catalog.can_modify(row, user_id=user["id"], is_admin=application.state.auth.can_manage(user)):
            raise HTTPException(403, "Só administradores podem gerir documentos corporativos.")
        catalog.set_status(identifier, "deleting", actor=user["id"], tenant_id=tid)
        async with worker.io_lock:
            row = catalog.get(identifier, tenant_id=tid)
            if row and not await worker.delete_locked(row, user["id"]):
                raise HTTPException(502, "Eliminação pendente. O original foi preservado; tente eliminar novamente.")
        return {"ok": True}

    @application.get("/api/documents/templates")
    async def documents_templates(request: Request):
        user = await application.state.auth.authenticate(request)
        resolve_verified_tenant(request, user)
        return list_studio_catalog()

    @application.post("/api/documents/compare")
    async def documents_compare_user(request: Request):
        user = await application.state.auth.authenticate(request)
        data = await json_body(request)
        tid = resolve_verified_tenant(request, user, data)
        left_id = str(data.get("left_document_id") or "").strip()
        right_id = str(data.get("right_document_id") or "").strip()
        if not left_id or not right_id:
            raise HTTPException(400, "Indique `left_document_id` e `right_document_id`.")
        catalog = application.state.catalog
        left_row = catalog.get(left_id, tenant_id=tid)
        right_row = catalog.get(right_id, tenant_id=tid)
        if (
            not left_row
            or not right_row
            or not catalog.can_access(left_row, user_id=user["id"])
            or not catalog.can_access(right_row, user_id=user["id"])
        ):
            raise HTTPException(404, "Documento não encontrado ou sem permissão de acesso.")
        try:
            cmp_res = compare_catalog_documents(
                catalog=catalog,
                left_document_id=left_id,
                right_document_id=right_id,
                tenant_id=tid,
            )
            left_analysis = analyze_catalog_document(
                repo=application.state.knowledge_repo,
                security_repo=None if read_only_mode else application.state.repo,
                catalog=catalog,
                tenant_id=tid,
                document_id=left_id,
                review_type="auto",
                actor_id=user["id"],
            )
            right_analysis = analyze_catalog_document(
                repo=application.state.knowledge_repo,
                security_repo=None if read_only_mode else application.state.repo,
                catalog=catalog,
                tenant_id=tid,
                document_id=right_id,
                review_type="auto",
                actor_id=user["id"],
            )
            cmp_res["left"]["compliance"] = left_analysis.get("compliance_assessment")
            cmp_res["right"]["compliance"] = right_analysis.get("compliance_assessment")
            return cmp_res
        except FileNotFoundError:
            raise HTTPException(404, "Ficheiro em disco ausente para comparação.") from None
        except ValueError as exc:
            raise HTTPException(400, str(exc)) from None

    @application.post("/api/documents/generate")
    async def documents_generate(request: Request):
        user = await application.state.auth.authenticate(request)
        data = await json_body(request)
        tid = resolve_verified_tenant(request, user, data)
        template_id = str(data.get("template_id") or "contrato_prestacao_servicos_pt").strip()
        title = str(data.get("title") or "").strip()[:160]
        company_name = str(data.get("company_name") or "").strip()[:120]
        counterparty = str(data.get("counterparty") or "").strip()[:120]
        objective = str(data.get("objective") or "").strip()[:1500]
        duration_or_value = str(data.get("duration_or_value") or "").strip()[:400]
        extra_notes = str(data.get("extra_notes") or "").strip()[:1500]
        raw_frameworks = data.get("frameworks")
        frameworks = [str(f).strip() for f in raw_frameworks] if isinstance(raw_frameworks, list) else None
        raw_ref_ids = data.get("reference_doc_ids")
        ref_docs: list[dict[str, object]] = []
        catalog = application.state.catalog
        if isinstance(raw_ref_ids, list):
            for rid in raw_ref_ids[:4]:
                row = catalog.get(str(rid).strip(), tenant_id=tid)
                if row and catalog.can_access(row, user_id=user["id"]):
                    p = catalog.path(row, tenant_id=tid)
                    if p and p.is_file():
                        ref_docs.append({"name": row["name"], "scope": row.get("scope") or "corporate", "extension": row["extension"], "path": str(p)})
        raw_edited = data.get("edited_content")
        edited_content = raw_edited if isinstance(raw_edited, str) and raw_edited.strip() else None
        if edited_content is not None and len(edited_content) > 500_000:
            raise HTTPException(400, "Conteúdo editado excede o limite de 500 000 caracteres.")
        save_scope = str(data.get("save_scope") or "").strip().lower()
        use_ai = bool(data.get("use_ai", False))
        if edited_content is not None and save_scope:
            tpl_catalog = list_studio_catalog()
            tpl_meta = next((t for t in tpl_catalog["templates"] if t["id"] == template_id), tpl_catalog["templates"][0])
            eff_title = title or tpl_meta["title"]
            safe_slug = re.sub(r"[^A-Za-z0-9._-]+", "_", eff_title).strip("_")[:64] or tpl_meta["id"]
            eff_fw = frameworks if frameworks else list(tpl_meta["default_frameworks"])
            draft = {
                "template_id": tpl_meta["id"],
                "title": eff_title,
                "suggested_filename": f"{safe_slug}.md",
                "suggested_docx_filename": f"{safe_slug}.docx",
                "frameworks": eff_fw,
                "ai_refined": False,
                "content": edited_content,
                "disclaimer": "Conteúdo editado manualmente pelo utilizador — recomenda-se revisão humana final antes de assinatura ou aprovação.",
            }
        else:
            draft = await generate_document_draft(
                template_id=template_id,
                title=title,
                company_name=company_name,
                counterparty=counterparty,
                objective=objective,
                duration_or_value=duration_or_value,
                extra_notes=extra_notes,
                frameworks=frameworks,
                reference_docs=ref_docs,
                use_ai=use_ai,
                ollama_url=settings.ollama_url,
                chat_model=application.state.upstream.current_chat_model(),
                http_client=application.state.upstream.client,
            )

        saved_doc = None
        if save_scope:
            if save_scope not in ("corporate", "personal"):
                raise HTTPException(403, "Não é possível guardar documentos diretamente na Base Legal PT/UE.")
            if save_scope == "corporate" and not application.state.auth.can_manage(user):
                raise HTTPException(403, "Só administradores podem guardar diretamente na Base Corporativa.")
            if read_only_mode:
                raise HTTPException(503, "Instância em modo read-only.")
            md_bytes = draft["content"].encode("utf-8")
            digest = hashlib.sha256(md_bytes).hexdigest()
            existing_id = catalog.by_hash(digest, tenant_id=tid)
            if existing_id:
                existing_row = catalog.get(existing_id, tenant_id=tid)
                if existing_row and catalog.can_access(existing_row, user_id=user["id"]):
                    saved_doc = public_document(existing_row, viewer_user_id=user["id"])
            if saved_doc is None:
                identifier = uuid.uuid4().hex
                safe_name = draft["suggested_filename"]
                path = catalog.path({"id": identifier, "namespace": tid, "extension": ".md"}, tenant_id=tid)
                temporary = path.with_suffix(".part")
                try:
                    with temporary.open("xb") as handle:
                        handle.write(md_bytes)
                        handle.flush()
                        os.fsync(handle.fileno())
                    os.replace(temporary, path)
                    catalog.insert(identifier, safe_name, ".md", len(md_bytes), digest, user["id"], tenant_id=tid)
                    catalog.set_document_scope(
                        identifier,
                        scope=save_scope,
                        owner_user_id=user["id"] if save_scope == "personal" else None,
                        tenant_id=tid,
                    )
                    application.state.worker.wake.set()
                    saved_doc = public_document(catalog.get(identifier, tenant_id=tid), viewer_user_id=user["id"])
                except Exception:
                    temporary.unlink(missing_ok=True)
                    raise HTTPException(500, "Não foi possível guardar o documento gerado.") from None

        if not read_only_mode:
            application.state.repo.append_audit(
                source="document_workspace",
                category="document_drafting",
                action="document_draft_generated",
                resource=draft["suggested_filename"],
                actor_id=user["id"],
                result="success",
                correlation_id="draft-" + uuid.uuid4().hex[:12],
                metadata={"template_id": draft["template_id"], "saved_scope": save_scope or None, "ai_refined": draft["ai_refined"]},
                tenant_id=tid,
            )
        return {**draft, "saved_document": saved_doc}

    @application.post("/api/documents/export-docx")
    async def documents_export_docx(request: Request):
        user = await application.state.auth.authenticate(request)
        data = await json_body(request)
        resolve_verified_tenant(request, user, data)
        title = str(data.get("title") or "Documento AegisBox").strip()[:160]
        content = data.get("content")
        if not isinstance(content, str) or not content.strip() or len(content) > 500_000:
            raise HTTPException(400, "Conteúdo inválido para exportação DOCX.")
        raw_fn = str(data.get("filename") or title).strip()
        safe_fn = (re.sub(r"[^A-Za-z0-9._-]+", "_", raw_fn).strip("_") or "documento_aegisbox")[:80]
        if not safe_fn.lower().endswith(".docx"):
            safe_fn += ".docx"
        docx_bytes = markdown_to_docx_bytes(title, content, subtitle="Gerado via AegisBox Document Studio (PT/UE)")
        return Response(
            content=docx_bytes,
            media_type="application/vnd.openxmlformats-officedocument.wordprocessingml.document",
            headers={"Content-Disposition": f'attachment; filename="{safe_fn}"'},
        )

    @application.post("/api/documents/export-pdf")
    async def documents_export_pdf(request: Request):
        user = await application.state.auth.authenticate(request)
        data = await json_body(request)
        resolve_verified_tenant(request, user, data)
        title = str(data.get("title") or "Documento AegisBox").strip()[:160]
        content = data.get("content")
        if not isinstance(content, str) or not content.strip() or len(content) > 500_000:
            raise HTTPException(400, "Conteúdo inválido para exportação PDF.")
        raw_fn = str(data.get("filename") or title).strip()
        safe_fn = (re.sub(r"[^A-Za-z0-9._-]+", "_", raw_fn).strip("_") or "documento_aegisbox")[:80]
        if not safe_fn.lower().endswith(".pdf"):
            safe_fn += ".pdf"
        subtitle = str(data.get("subtitle") or "Gerado via AegisBox Document Studio (PT/UE)").strip()[:160]
        pdf_bytes = markdown_to_pdf_bytes(title, content, subtitle=subtitle)
        return Response(
            content=pdf_bytes,
            media_type="application/pdf",
            headers={"Content-Disposition": f'attachment; filename="{safe_fn}"'},
        )

    @application.post("/api/documents/compare-redline-docx")
    async def documents_compare_redline_docx(request: Request):
        user = await application.state.auth.authenticate(request)
        data = await json_body(request)
        tid = resolve_verified_tenant(request, user, data)
        left_id = str(data.get("left_document_id") or "").strip()
        right_id = str(data.get("right_document_id") or "").strip()
        if not left_id or not right_id:
            raise HTTPException(400, "Indique `left_document_id` e `right_document_id`.")
        catalog = application.state.catalog
        left_row = catalog.get(left_id, tenant_id=tid)
        right_row = catalog.get(right_id, tenant_id=tid)
        if (
            not left_row
            or not right_row
            or not catalog.can_access(left_row, user_id=user["id"])
            or not catalog.can_access(right_row, user_id=user["id"])
        ):
            raise HTTPException(404, "Documento não encontrado ou sem permissão de acesso.")
        try:
            cmp_res = compare_catalog_documents(
                catalog=catalog,
                left_document_id=left_id,
                right_document_id=right_id,
                tenant_id=tid,
            )
            docx_bytes = build_redline_docx_bytes(
                f"Redline — {left_row['name']} vs {right_row['name']}",
                left_row["name"],
                right_row["name"],
                cmp_res.get("clause_diffs") or [],
            )
            base_l = re.sub(r"[^A-Za-z0-9._-]+", "_", left_row["name"].rsplit(".", 1)[0]).strip("_")[:28] or "docA"
            base_r = re.sub(r"[^A-Za-z0-9._-]+", "_", right_row["name"].rsplit(".", 1)[0]).strip("_")[:28] or "docB"
            return Response(
                content=docx_bytes,
                media_type="application/vnd.openxmlformats-officedocument.wordprocessingml.document",
                headers={"Content-Disposition": f'attachment; filename="redline_{base_l}_vs_{base_r}.docx"'},
            )
        except FileNotFoundError:
            raise HTTPException(404, "Ficheiro em disco ausente para comparação.") from None
        except ValueError as exc:
            raise HTTPException(400, str(exc)) from None

    @application.get("/api/documents/{identifier}/content")
    async def documents_get_content(identifier: str, request: Request):
        user = await application.state.auth.authenticate(request)
        tid = resolve_verified_tenant(request, user)
        catalog = application.state.catalog
        row = catalog.get(identifier, tenant_id=tid)
        if not row or not catalog.can_access(row, user_id=user["id"]):
            raise HTTPException(404, "Documento não encontrado.")
        ext = str(row.get("extension") or "").lower()
        editable = ext in (".md", ".txt", ".docx")
        file_path = catalog.path(row, tenant_id=tid)
        if not file_path or not file_path.is_file():
            raise HTTPException(404, "Ficheiro em disco ausente.")
        if ext in (".md", ".txt"):
            text = file_path.read_text(encoding="utf-8", errors="replace")
        elif ext == ".docx":
            pages = load_document_pages(file_path, ext)
            text = "\n\n".join(t for _, t in pages if t.strip())
        else:
            text = ""
        versions = catalog.list_versions(identifier, tenant_id=tid)
        can_edit = editable and catalog.can_modify(row, user_id=user["id"], is_admin=application.state.auth.can_manage(user))
        return {
            "document_id": identifier,
            "name": row["name"],
            "extension": ext,
            "scope": row.get("scope") or "corporate",
            "editable": can_edit,
            "version_number": catalog.current_version_number(identifier, tenant_id=tid),
            "content": text,
            "versions": versions,
        }

    @application.put("/api/documents/{identifier}/content")
    async def documents_update_content(identifier: str, request: Request):
        user = await application.state.auth.authenticate(request)
        data = await json_body(request)
        tid = resolve_verified_tenant(request, user, data)
        catalog = application.state.catalog
        row = catalog.get(identifier, tenant_id=tid)
        if not row or not catalog.can_access(row, user_id=user["id"]):
            raise HTTPException(404, "Documento não encontrado.")
        if not catalog.can_modify(row, user_id=user["id"], is_admin=application.state.auth.can_manage(user)):
            raise HTTPException(403, "Sem permissão para editar este documento.")
        if read_only_mode:
            raise HTTPException(503, "Instância em modo read-only.")
        ext = str(row.get("extension") or "").lower()
        if ext not in (".md", ".txt", ".docx"):
            raise HTTPException(400, "Apenas ficheiros .md, .txt e .docx suportam edição direta.")
        content = data.get("content")
        if not isinstance(content, str) or not content.strip() or len(content) > 500_000:
            raise HTTPException(400, "Conteúdo inválido para atualização do documento.")
        change_note = str(data.get("change_note") or "").strip()[:280] or None
        if ext == ".docx":
            title_base = row["name"].rsplit(".", 1)[0]
            new_bytes = markdown_to_docx_bytes(title_base, content, subtitle="Edição versionada — AegisBox Document Editor")
        else:
            new_bytes = content.encode("utf-8")
        digest = hashlib.sha256(new_bytes).hexdigest()
        try:
            updated = catalog.update_document_content(
                identifier,
                new_bytes,
                digest,
                user["id"],
                change_note=change_note,
                tenant_id=tid,
            )
        except ValueError as exc:
            raise HTTPException(409, str(exc)) from None
        application.state.worker.wake.set()
        if not read_only_mode:
            application.state.repo.append_audit(
                source="document_workspace",
                category="document_edit",
                action="document_version_created",
                resource=row["name"],
                actor_id=user["id"],
                result="success",
                correlation_id="edit-" + uuid.uuid4().hex[:12],
                metadata={"document_id": identifier, "version_number": updated.get("version_number"), "change_note": change_note},
                tenant_id=tid,
            )
        return {
            "document": public_document(updated, viewer_user_id=user["id"]),
            "version_number": int(updated.get("version_number") or 1),
            "versions": catalog.list_versions(identifier, tenant_id=tid),
        }

    @application.get("/api/documents/{identifier}/versions")
    async def documents_list_versions(identifier: str, request: Request):
        user = await application.state.auth.authenticate(request)
        tid = resolve_verified_tenant(request, user)
        catalog = application.state.catalog
        row = catalog.get(identifier, tenant_id=tid)
        if not row or not catalog.can_access(row, user_id=user["id"]):
            raise HTTPException(404, "Documento não encontrado.")
        versions = catalog.list_versions(identifier, tenant_id=tid)
        return {
            "document_id": identifier,
            "current_version": catalog.current_version_number(identifier, tenant_id=tid),
            "versions": versions,
        }

    @application.post("/api/documents/{identifier}/versions/{version_number}/restore")
    async def documents_restore_version(identifier: str, version_number: int, request: Request):
        user = await application.state.auth.authenticate(request)
        tid = resolve_verified_tenant(request, user)
        catalog = application.state.catalog
        row = catalog.get(identifier, tenant_id=tid)
        if not row or not catalog.can_access(row, user_id=user["id"]):
            raise HTTPException(404, "Documento não encontrado.")
        if not catalog.can_modify(row, user_id=user["id"], is_admin=application.state.auth.can_manage(user)):
            raise HTTPException(403, "Sem permissão para restaurar versões deste documento.")
        if read_only_mode:
            raise HTTPException(503, "Instância em modo read-only.")
        versions = catalog.list_versions(identifier, tenant_id=tid)
        target = next((v for v in versions if int(v["version_number"]) == int(version_number)), None)
        if not target:
            raise HTTPException(404, "Versão indicada não encontrada.")
        v_path = catalog.version_path(identifier, int(version_number), target["extension"], tenant_id=tid)
        if not v_path.is_file():
            raise HTTPException(404, "Ficheiro da versão indicada ausente em disco.")
        raw_bytes = v_path.read_bytes()
        digest = hashlib.sha256(raw_bytes).hexdigest()
        updated = catalog.update_document_content(
            identifier,
            raw_bytes,
            digest,
            user["id"],
            change_note=f"Restaurada da v{int(version_number)}",
            tenant_id=tid,
        )
        application.state.worker.wake.set()
        if not read_only_mode:
            application.state.repo.append_audit(
                source="document_workspace",
                category="document_edit",
                action="document_version_restored",
                resource=row["name"],
                actor_id=user["id"],
                result="success",
                correlation_id="rst-" + uuid.uuid4().hex[:12],
                metadata={"document_id": identifier, "restored_from": int(version_number), "new_version": updated.get("version_number")},
                tenant_id=tid,
            )
        return {
            "document": public_document(updated, viewer_user_id=user["id"]),
            "version_number": int(updated.get("version_number") or 1),
            "versions": catalog.list_versions(identifier, tenant_id=tid),
        }

    @application.get("/api/documents/{identifier}/placeholders")
    async def documents_get_placeholders(identifier: str, request: Request):
        user = await application.state.auth.authenticate(request)
        tid = resolve_verified_tenant(request, user)
        catalog = application.state.catalog
        row = catalog.get(identifier, tenant_id=tid)
        if not row or not catalog.can_access(row, user_id=user["id"]):
            raise HTTPException(404, "Documento não encontrado.")
        if str(row.get("extension") or "").lower() != ".docx":
            raise HTTPException(400, "A deteção de placeholders {{campo}} só está disponível para ficheiros .docx.")
        file_path = catalog.path(row, tenant_id=tid)
        if not file_path or not file_path.is_file():
            raise HTTPException(404, "Ficheiro em disco ausente.")
        fields = extract_docx_placeholders(file_path)
        return {"document_id": identifier, "name": row["name"], "placeholders": fields}

    @application.post("/api/documents/{identifier}/fill-template")
    async def documents_fill_template(identifier: str, request: Request):
        user = await application.state.auth.authenticate(request)
        data = await json_body(request)
        tid = resolve_verified_tenant(request, user, data)
        catalog = application.state.catalog
        row = catalog.get(identifier, tenant_id=tid)
        if not row or not catalog.can_access(row, user_id=user["id"]):
            raise HTTPException(404, "Documento não encontrado.")
        if str(row.get("extension") or "").lower() != ".docx":
            raise HTTPException(400, "O preenchimento de modelos só está disponível para ficheiros .docx.")
        raw_values = data.get("values")
        if not isinstance(raw_values, dict):
            raise HTTPException(400, "Envie um objeto `values` com os campos a preencher.")
        clean_values = {str(k).strip()[:64]: str(v)[:2000] for k, v in list(raw_values.items())[:100]}
        file_path = catalog.path(row, tenant_id=tid)
        if not file_path or not file_path.is_file():
            raise HTTPException(404, "Ficheiro em disco ausente.")
        filled_bytes, replaced_count = fill_docx_template_bytes(file_path, clean_values)
        raw_fn = str(data.get("output_name") or (row["name"].rsplit(".", 1)[0] + "_preenchido.docx")).strip()
        safe_fn = (re.sub(r"[^A-Za-z0-9._-]+", "_", raw_fn).strip("_") or "modelo_preenchido")[:80]
        if not safe_fn.lower().endswith(".docx"):
            safe_fn += ".docx"
        save_scope = str(data.get("save_scope") or "").strip().lower()
        if save_scope:
            if save_scope not in ("corporate", "personal"):
                raise HTTPException(403, "Não é possível guardar diretamente na Base Legal PT/UE.")
            if save_scope == "corporate" and not application.state.auth.can_manage(user):
                raise HTTPException(403, "Só administradores podem guardar diretamente na Base Corporativa.")
            if read_only_mode:
                raise HTTPException(503, "Instância em modo read-only.")
            digest = hashlib.sha256(filled_bytes).hexdigest()
            existing_id = catalog.by_hash(digest, tenant_id=tid)
            if existing_id:
                existing_row = catalog.get(existing_id, tenant_id=tid)
                if existing_row and catalog.can_access(existing_row, user_id=user["id"]):
                    return {"replaced": replaced_count, "saved_document": public_document(existing_row, viewer_user_id=user["id"])}
            new_id = uuid.uuid4().hex
            dest_path = catalog.path({"id": new_id, "namespace": tid, "extension": ".docx"}, tenant_id=tid)
            tmp_path = dest_path.with_suffix(".part")
            try:
                with tmp_path.open("xb") as fh:
                    fh.write(filled_bytes)
                    fh.flush()
                    os.fsync(fh.fileno())
                os.replace(tmp_path, dest_path)
                catalog.insert(new_id, safe_fn, ".docx", len(filled_bytes), digest, user["id"], tenant_id=tid)
                catalog.set_document_scope(
                    new_id,
                    scope=save_scope,
                    owner_user_id=user["id"] if save_scope == "personal" else None,
                    tenant_id=tid,
                )
                application.state.worker.wake.set()
                return {"replaced": replaced_count, "saved_document": public_document(catalog.get(new_id, tenant_id=tid), viewer_user_id=user["id"])}
            except Exception:
                tmp_path.unlink(missing_ok=True)
                raise HTTPException(500, "Não foi possível guardar o documento preenchido.") from None
        return Response(
            content=filled_bytes,
            media_type="application/vnd.openxmlformats-officedocument.wordprocessingml.document",
            headers={
                "Content-Disposition": f'attachment; filename="{safe_fn}"',
                "X-AegisBox-Replaced": str(replaced_count),
            },
        )

    @application.post("/api/documents/{identifier}/validate")
    async def documents_validate_user(identifier: str, request: Request):
        user = await application.state.auth.authenticate(request)
        raw_body = await request.body()
        data = await json_body(request) if raw_body.strip() else {}
        tid = resolve_verified_tenant(request, user, data)
        catalog = application.state.catalog
        row = catalog.get(identifier, tenant_id=tid)
        if not row or not catalog.can_access(row, user_id=user["id"]):
            raise HTTPException(404, "Documento não encontrado.")
        review_type = str(data.get("review_type") or "auto").strip().lower()
        if review_type not in ("auto", "contract", "compliance", "policy", "technical", "regulatory"):
            review_type = "auto"
        try:
            res = analyze_catalog_document(
                repo=application.state.knowledge_repo,
                security_repo=None if read_only_mode else application.state.repo,
                catalog=catalog,
                tenant_id=tid,
                document_id=identifier,
                review_type=review_type,
                actor_id=user["id"],
            )
            return {
                "job": res["job"],
                "findings": res["findings"],
                "compliance_assessment": res.get("compliance_assessment") or {},
                "reference_links": res.get("reference_links") or [],
                "proposed_revision": res["job"].get("proposed_revision") or "",
            }
        except FileNotFoundError:
            raise HTTPException(404, "Ficheiro em disco ausente.") from None
        except ValueError as exc:
            raise HTTPException(400, str(exc)) from None

    @application.get("/api/documents/{identifier}/validation-export")
    async def documents_validation_export(identifier: str, request: Request, format: str = "docx"):
        user = await application.state.auth.authenticate(request)
        tid = resolve_verified_tenant(request, user)
        catalog = application.state.catalog
        row = catalog.get(identifier, tenant_id=tid)
        if not row or not catalog.can_access(row, user_id=user["id"]):
            raise HTTPException(404, "Documento não encontrado.")
        res = analyze_catalog_document(
            repo=application.state.knowledge_repo,
            security_repo=None if read_only_mode else application.state.repo,
            catalog=catalog,
            tenant_id=tid,
            document_id=identifier,
            review_type="auto",
            actor_id=user["id"],
        )
        comp = res.get("compliance_assessment") or {}
        refs = res.get("reference_links") or []
        report_md = build_validation_report_markdown(res["job"], res["findings"], comp, refs)
        base_fn = re.sub(r"[^A-Za-z0-9._-]+", "_", row["name"].rsplit(".", 1)[0]).strip("_")[:64] or "validacao"
        fmt = format.strip().lower()
        if fmt == "md":
            return Response(
                content=report_md.encode("utf-8"),
                media_type="text/markdown; charset=utf-8",
                headers={"Content-Disposition": f'attachment; filename="validacao_{base_fn}.md"'},
            )
        if fmt == "pdf":
            pdf_bytes = markdown_to_pdf_bytes(
                f"Relatório de Validação & Compliance — {row['name']}",
                report_md,
                subtitle=f"Veredito: {comp.get('verdict_label', '')} · Score: {comp.get('score', 0)}/100",
            )
            return Response(
                content=pdf_bytes,
                media_type="application/pdf",
                headers={"Content-Disposition": f'attachment; filename="validacao_{base_fn}.pdf"'},
            )
        if fmt == "redline_docx":
            redline_bytes = build_validation_redline_docx_bytes(
                f"Parecer Redline — {row['name']}",
                row["name"],
                res["findings"],
                comp,
                refs,
            )
            return Response(
                content=redline_bytes,
                media_type="application/vnd.openxmlformats-officedocument.wordprocessingml.document",
                headers={"Content-Disposition": f'attachment; filename="redline_validacao_{base_fn}.docx"'},
            )
        docx_bytes = markdown_to_docx_bytes(
            f"Relatório de Validação & Compliance — {row['name']}",
            report_md,
            subtitle=f"Veredito: {comp.get('verdict_label', '')} · Score: {comp.get('score', 0)}/100",
        )
        return Response(
            content=docx_bytes,
            media_type="application/vnd.openxmlformats-officedocument.wordprocessingml.document",
            headers={"Content-Disposition": f'attachment; filename="validacao_{base_fn}.docx"'},
        )

    @application.get("/api/documents/{identifier}/xray")
    async def documents_xray(identifier: str, request: Request):
        user = await application.state.auth.authenticate(request)
        tid = resolve_verified_tenant(request, user)
        catalog = application.state.catalog
        row = catalog.get(identifier, tenant_id=tid)
        if not row or not catalog.can_access(row, user_id=user["id"]):
            raise HTTPException(404, "Documento não encontrado.")
        try:
            return extract_document_xray(catalog=catalog, tenant_id=tid, document_id=identifier)
        except FileNotFoundError:
            raise HTTPException(404, "Ficheiro em disco ausente.") from None
        except ValueError as exc:
            raise HTTPException(400, str(exc)) from None

    @application.get("/api/documents/{identifier}/download")
    async def download(identifier: str, request: Request):
        user = await application.state.auth.authenticate(request)
        tid = resolve_verified_tenant(request, user)
        row = application.state.catalog.get(identifier, tenant_id=tid)
        if not row or not application.state.catalog.can_access(row, user_id=user["id"]):
            raise HTTPException(404, "Documento não encontrado.")
        file_path = application.state.catalog.path(row, tenant_id=tid)
        if not file_path or not file_path.is_file():
            raise HTTPException(404, "Documento não encontrado.")
        if not read_only_mode:
            application.state.repo.append_audit(source="rag", category="document_access", action="document_downloaded", resource=row["name"], actor_id=user["id"], result="success", correlation_id="dl-" + uuid.uuid4().hex[:12], metadata={"document_id": identifier}, tenant_id=tid)
        return FileResponse(file_path, filename=row["name"], media_type="application/octet-stream", content_disposition_type="attachment")

    @application.post("/api/ask")
    async def ask(request: Request):
        user = await application.state.auth.authenticate(request)
        data = await json_body(request)
        tid = resolve_verified_tenant(request, user, data)
        res = await application.state.upstream.ask(question_text(data.get("question")), tenant_id=tid, user_id=user["id"])
        application.state.repo.append_audit(source="rag", category="document_query", action="rag_question_asked", resource=settings.collection_name, actor_id=user["id"], result="success", correlation_id="ask-" + uuid.uuid4().hex[:12], metadata={"retrieval_count": res.get("retrieval_count", 0)}, tenant_id=tid)
        return res

    @application.get("/v1/models")
    async def models(request: Request):
        application.state.auth.gateway(request, require_user=False)
        return {"object": "list", "data": [{"id": settings.gateway_model, "object": "model", "created": 0, "owned_by": "local-company"}]}

    @application.post("/v1/chat/completions")
    async def completions(request: Request):
        gateway_user = application.state.auth.gateway(request)
        data = await json_body(request)
        if data.get("model") != settings.gateway_model:
            raise HTTPException(400, "Este gateway apenas aceita o modelo cliente-dados:4b.")
        if data.get("tools") or data.get("functions"):
            raise HTTPException(400, "Ferramentas e funções não são suportadas por este gateway documental.")
        messages = data.get("messages")
        if not isinstance(messages, list) or not 1 <= len(messages) <= 100 or any(not isinstance(m, dict) for m in messages):
            raise HTTPException(400, "Envie uma lista válida de mensagens.")
        users = [m for m in messages if m.get("role") == "user"]
        if not users or any(not isinstance(m.get("content"), str) for m in users):
            raise HTTPException(400, "Apenas mensagens de texto são suportadas; não há conteúdo multimodal.")
        question = question_text(users[-1].get("content"))
        if "stream" in data and not isinstance(data["stream"], bool):
            raise HTTPException(400, "stream deve ser booleano.")
        # Pass strictly bounded, sanitized prior user/assistant turns (max last 4 msgs) as untrusted context.
        last_user_idx = max(i for i, m in enumerate(messages) if m.get("role") == "user")
        prior_turns = [
            {"role": str(m.get("role")), "content": m.get("content")}
            for m in messages[:last_user_idx]
            if m.get("role") in ("user", "assistant") and isinstance(m.get("content"), str)
        ][-4:]
        tid = TenantResolver.resolve_for_user(settings, gateway_user, security_repo=application.state.repo).tenant_id
        identifier = "chatcmpl-" + uuid.uuid4().hex
        created = int(time.time())
        base = {"id": identifier, "object": "chat.completion", "created": created, "model": settings.gateway_model}
        if not data.get("stream", False):
            kwargs = {"tenant_id": tid, "user_id": gateway_user["id"]}
            if prior_turns:
                kwargs["history"] = prior_turns
            result = await application.state.upstream.ask(question, **kwargs)
            return {**base, "choices": [{"index": 0, "message": {"role": "assistant", "content": result["answer"]}, "finish_reason": "stop"}]}
        async def events():
            sent_any = False
            try:
                kwargs = {"tenant_id": tid, "user_id": gateway_user["id"]}
                if prior_turns:
                    kwargs["history"] = prior_turns
                if getattr(settings, "stream_responses", False):
                    async for delta in application.state.upstream.ask_stream(question, **kwargs):
                        if not delta:
                            continue
                        sent_any = True
                        chunk = {**base, "object": "chat.completion.chunk", "choices": [{"index": 0, "delta": {"role": "assistant", "content": delta}, "finish_reason": None}]}
                        yield "data: " + json.dumps(chunk, ensure_ascii=False) + "\n\n"
                else:
                    task = asyncio.create_task(application.state.upstream.ask(question, **kwargs))
                    while not task.done():
                        try:
                            await asyncio.wait_for(asyncio.shield(task), timeout=5.0)
                        except asyncio.TimeoutError:
                            yield ": keepalive\n\n"
                    result = task.result()
                    sent_any = True
                    chunk = {**base, "object": "chat.completion.chunk", "choices": [{"index": 0, "delta": {"role": "assistant", "content": result["answer"]}, "finish_reason": None}]}
                    yield "data: " + json.dumps(chunk, ensure_ascii=False) + "\n\n"
            except HTTPException as exc:
                err_msg = f"\n\nNão foi possível concluir a consulta documental: {exc.detail}" if sent_any else f"Não foi possível concluir a consulta documental: {exc.detail}"
                chunk = {**base, "object": "chat.completion.chunk", "choices": [{"index": 0, "delta": {"role": "assistant", "content": err_msg}, "finish_reason": None}]}
                yield "data: " + json.dumps(chunk, ensure_ascii=False) + "\n\n"
            except Exception:
                err_msg = "\n\nNão foi possível concluir a consulta documental no tempo previsto. Tente novamente." if sent_any else "Não foi possível concluir a consulta documental no tempo previsto. Tente novamente."
                chunk = {**base, "object": "chat.completion.chunk", "choices": [{"index": 0, "delta": {"role": "assistant", "content": err_msg}, "finish_reason": None}]}
                yield "data: " + json.dumps(chunk, ensure_ascii=False) + "\n\n"
            final = {**base, "object": "chat.completion.chunk", "choices": [{"index": 0, "delta": {}, "finish_reason": "stop"}]}
            yield "data: " + json.dumps(final) + "\n\n"
            yield "data: [DONE]\n\n"
        return StreamingResponse(events(), media_type="text/event-stream", headers={"X-Accel-Buffering": "no", "Cache-Control": "no-cache"})

    # API-only in the integrated deployment. The only customer-facing library is
    # LibreChat's native /company-documents React route, served on port 3080.
    # No HTML, JS/static mount, independent login UI, or separate download origin.
    return application


app = create_app()
