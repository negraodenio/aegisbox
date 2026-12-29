"""A durable SQLite queue with strict tenant ownership enforcement for every job."""
import asyncio
from fastapi import HTTPException

from .tenancy import TenantIsolationError, TenantJobContext, validate_tenant_id


class Worker:
    def __init__(self, catalog, upstream, *, knowledge_repo=None, security_repo=None, settings=None, adaptive_engine=None, resource_manager=None):
        self.catalog, self.upstream = catalog, upstream
        self.knowledge_repo = knowledge_repo
        self.security_repo = security_repo
        self.settings = settings
        self.adaptive_engine = adaptive_engine
        self.resource_manager = resource_manager
        self.io_lock = asyncio.Lock()
        self.wake = asyncio.Event()
        self.stopping = False

    def _audit_denied(self, resource: str, *, actor: str, reason: str, tenant_id: str | None = None):
        if self.security_repo is None:
            return
        try:
            self.security_repo.append_audit(
                source="worker",
                category="tenant_isolation",
                action="tenant_access_denied",
                resource=resource,
                actor_id=actor,
                result="denied",
                correlation_id="wrk-" + str(resource)[:12],
                metadata={"reason": reason[:200]},
                tenant_id=tenant_id or self.catalog.namespace,
            )
        except Exception:
            pass

    async def delete_locked(self, row, actor=None):
        try:
            row_ns = validate_tenant_id(row.get("namespace"))
            if (row.get("scope") or "corporate") != "reference":
                await self.upstream.cleanup(row["id"], tenant_id=row_ns)
            if self.knowledge_repo is not None:
                try:
                    if hasattr(self.knowledge_repo, "purge_document_knowledge"):
                        self.knowledge_repo.purge_document_knowledge(row_ns, row["id"])
                    else:
                        self.knowledge_repo.deactivate_document_chunks(row_ns, row["id"])
                except Exception:
                    pass
            if hasattr(self.catalog, "purge_document_versions_dir"):
                try:
                    self.catalog.purge_document_versions_dir(row["id"], tenant_id=row_ns)
                except Exception:
                    pass
            self.catalog.path(row, tenant_id=row_ns).unlink(missing_ok=True)
            self.catalog.remove(row["id"], actor, tenant_id=row_ns)
            return True
        except (HTTPException, OSError, TenantIsolationError):
            row_ns = row.get("namespace") or self.catalog.namespace
            self.catalog.set_status(
                row["id"],
                "deleting",
                "Eliminação pendente: não foi possível confirmar a limpeza. Pode tentar eliminar novamente.",
                delay=30,
                expected="deleting",
                tenant_id=row_ns,
            )
            return False

    async def process_once(self):
        if self.settings is not None and getattr(self.settings, "read_only_mode", False):
            return False
        async with self.io_lock:
            row = self.catalog.next_job()
            if not row:
                return False
            try:
                row_ns = validate_tenant_id(row.get("namespace"))
                job_ctx = TenantJobContext(
                    tenant_id=row_ns,
                    job_id=str(row["id"]),
                    created_by="catalog_queue",
                    status=str(row.get("status") or "queued"),
                    provenance="catalog.sqlite3",
                    created_at=str(row.get("created_at") or ""),
                )
            except TenantIsolationError as exc:
                self._audit_denied(str(row.get("id") or "unknown"), actor="document_worker", reason=str(exc))
                return True
            if row["status"] == "deleting":
                await self.delete_locked(row)
                return True
            if not self.catalog.set_status(row["id"], "processing", expected="queued", tenant_id=job_ctx.tenant_id):
                return True
            try:
                is_reference = (row.get("scope") or "corporate") == "reference"
                if is_reference and self.adaptive_engine is not None:
                    # Base Legal PT/UE uses Adaptive Ingestion + cached embeddings only (keeps rag_api pod lightweight)
                    fresh = self.catalog.get(row["id"], tenant_id=job_ctx.tenant_id)
                    if fresh and fresh["status"] == "deleting":
                        return True
                    await self.adaptive_engine.ingest_catalog_document(
                        tenant_id=job_ctx.tenant_id,
                        document_id=row["id"],
                        priority=4,
                        actor_id="reference_worker",
                        generate_embeddings=True,
                        sync_kg=False,
                        respect_backpressure=True,
                    )
                    fresh_final = self.catalog.get(row["id"], tenant_id=job_ctx.tenant_id)
                    if not fresh_final or fresh_final["status"] == "deleting":
                        if self.knowledge_repo is not None:
                            self.knowledge_repo.deactivate_document_chunks(job_ctx.tenant_id, row["id"])
                        return True
                    job_ctx.assert_ownership(fresh_final.get("namespace"), resource_label="document_finalize")
                    self.catalog.set_status(row["id"], "ready", expected="processing", tenant_id=job_ctx.tenant_id)
                    return True
                # Restart/retry may leave partial vectors. Same ID, same private owner.
                await self.upstream.cleanup(row["id"], tenant_id=job_ctx.tenant_id)
                # DELETE can mark this row while the worker waits on upstream I/O.
                fresh = self.catalog.get(row["id"], tenant_id=job_ctx.tenant_id)
                if fresh and fresh["status"] == "deleting":
                    return True
                await self.upstream.embed(row)
                fresh_final = self.catalog.get(row["id"], tenant_id=job_ctx.tenant_id)
                if not fresh_final or fresh_final["status"] == "deleting":
                    await self.upstream.cleanup(row["id"], tenant_id=job_ctx.tenant_id)
                    return True
                job_ctx.assert_ownership(fresh_final.get("namespace"), resource_label="document_finalize")
                self.catalog.set_status(row["id"], "ready", expected="processing", tenant_id=job_ctx.tenant_id)
                if self.knowledge_repo is not None and self.settings is not None:
                    if getattr(self.settings, "adaptive_ingestion_enabled", True) and self.adaptive_engine is not None:
                        prof = (
                            self.resource_manager.get_config(tenant_id=job_ctx.tenant_id)["profile"]
                            if self.resource_manager is not None
                            else "economy"
                        )
                        self.knowledge_repo.enqueue_adaptive_job(
                            job_ctx.tenant_id,
                            document_id=row["id"],
                            filename=row.get("name") or "",
                            priority=2,
                            strategy="auto",
                            profile=prof,
                        )
                    elif getattr(self.settings, "auto_extract_knowledge", True):
                        self.knowledge_repo.create_extraction_job(
                            job_ctx.tenant_id,
                            row["id"],
                            extraction_model="deterministic+rules",
                        )
            except Exception as exc:
                error = "Não foi possível preparar o documento. Corrija a causa e tente novamente."
                if (row.get("scope") or "corporate") != "reference":
                    try:
                        await self.upstream.cleanup(row["id"], tenant_id=job_ctx.tenant_id)
                    except HTTPException:
                        error += " A limpeza de vetores parciais também ficou pendente; uma nova tentativa volta a limpá-los."
                elif not isinstance(exc, (HTTPException, OSError, TenantIsolationError)):
                    error = "Falha na indexação adaptativa do documento de referência."
                self.catalog.set_status(row["id"], "error", error, expected="processing", tenant_id=job_ctx.tenant_id)
            return True

    async def process_knowledge_once(self, tenant_id: str | None = None):
        if self.knowledge_repo is None or self.settings is None:
            return False
        worker_tenant = validate_tenant_id(tenant_id or getattr(self.settings, "namespace", self.catalog.namespace))
        if tenant_id is None and getattr(self.knowledge_repo, "backend", None) == "sqlite":
            job = self.knowledge_repo.claim_next_extraction_job()
        else:
            job = self.knowledge_repo.claim_next_extraction_job(tenant_id=worker_tenant)
        if not job:
            return False
        from .knowledge.extractor import extract_document_to_graph

        try:
            tid = validate_tenant_id(job.get("tenant_id"))
            ctx = TenantJobContext(
                tenant_id=tid,
                job_id=str(job["id"]),
                created_by="knowledge_queue",
                status="running",
                provenance="knowledge_extraction_jobs",
                created_at=str(job.get("created_at") or ""),
                started_at=job.get("started_at"),
            )
            doc_row = self.catalog.get(job["document_id"], tenant_id=tid if self.catalog.multi_tenant else None)
            if not doc_row:
                raise TenantIsolationError("Documento inexistente ou pertencente a outro tenant.")
            ctx.assert_ownership(doc_row.get("namespace"), resource_label="document")
            await extract_document_to_graph(
                knowledge_repo=self.knowledge_repo,
                security_repo=self.security_repo,
                catalog=self.catalog,
                settings=self.settings,
                tenant_id=ctx.tenant_id,
                document_id=job["document_id"],
                actor_id="knowledge_worker",
                incremental=True,
                use_llm=False,
                job_id=job["id"],
            )
        except Exception as exc:
            if isinstance(exc, TenantIsolationError):
                audit_tid = job.get("tenant_id") or worker_tenant
                self._audit_denied(str(job.get("document_id") or job["id"]), actor="knowledge_worker", reason=str(exc), tenant_id=audit_tid)
            safe_tid = job.get("tenant_id") or worker_tenant
            try:
                validate_tenant_id(safe_tid)
                self.knowledge_repo.finish_extraction_job(
                    safe_tid,
                    job["id"],
                    status="failed",
                    errors=[str(exc)[:300]],
                    retry_count=int(job.get("retry_count") or 0) + 1,
                )
            except Exception:
                pass
        return True

    async def process_adaptive_once(self, tenant_id: str | None = None):
        if self.adaptive_engine is None or self.knowledge_repo is None or self.settings is None:
            return False
        default_tid = validate_tenant_id(tenant_id or getattr(self.settings, "namespace", self.catalog.namespace))
        max_prio = 4
        if self.resource_manager is not None:
            state = self.resource_manager.evaluate_resources(priority=4, tenant_id=default_tid)
            max_prio = int(state.get("max_allowed_priority") or 0)
            if max_prio <= 0:
                return False
        if tenant_id is None and getattr(self.knowledge_repo, "backend", None) == "sqlite":
            job = self.knowledge_repo.claim_next_adaptive_job(max_priority=max_prio)
        else:
            job = self.knowledge_repo.claim_next_adaptive_job(max_priority=max_prio, tenant_id=default_tid)
        if not job:
            return False
        try:
            tid = validate_tenant_id(job.get("tenant_id"))
            ctx = TenantJobContext(
                tenant_id=tid,
                job_id=str(job["id"]),
                created_by="adaptive_queue",
                status="running",
                priority=int(job.get("priority") or 2),
                provenance="adaptive_ingestion_jobs",
                created_at=str(job.get("created_at") or ""),
                started_at=job.get("started_at"),
            )
            doc_row = self.catalog.get(job["document_id"], tenant_id=tid if self.catalog.multi_tenant else None)
            if not doc_row:
                raise TenantIsolationError("Documento inexistente ou pertencente a outro tenant.")
            ctx.assert_ownership(doc_row.get("namespace"), resource_label="document")
            await self.adaptive_engine.ingest_catalog_document(
                tenant_id=ctx.tenant_id,
                document_id=job["document_id"],
                priority=ctx.priority,
                actor_id="adaptive_worker",
                generate_embeddings=False,
                sync_kg=True,
                respect_backpressure=True,
                job_id=job["id"],
            )
        except Exception as exc:
            if isinstance(exc, TenantIsolationError):
                audit_tid = job.get("tenant_id") or default_tid
                self._audit_denied(str(job.get("document_id") or job["id"]), actor="adaptive_worker", reason=str(exc), tenant_id=audit_tid)
            retry_cnt = int(job.get("retry_count") or 0) + 1
            status = "failed" if isinstance(exc, TenantIsolationError) else ("retry" if retry_cnt <= 2 else "failed")
            safe_tid = job.get("tenant_id") or default_tid
            try:
                validate_tenant_id(safe_tid)
                self.knowledge_repo.finish_adaptive_job(
                    safe_tid,
                    job["id"],
                    status=status,
                    retry_count=retry_cnt,
                    error=str(exc)[:300],
                )
            except Exception:
                pass
        return True

    async def run(self):
        if self.settings is not None and getattr(self.settings, "read_only_mode", False):
            return
        while not self.stopping:
            try:
                worked = await self.process_once()
                worker_tenants = getattr(self.settings, "worker_tenant_ids", ()) or (self.catalog.namespace,)
                if not worked:
                    for tenant_id in worker_tenants:
                        if await self.process_adaptive_once(tenant_id=tenant_id):
                            worked = True
                            break
                if not worked:
                    for tenant_id in worker_tenants:
                        if await self.process_knowledge_once(tenant_id=tenant_id):
                            worked = True
                            break
            except asyncio.CancelledError:
                raise
            except Exception:
                # Do not log upstream errors/raw content/secrets. Preserve persisted state.
                await asyncio.sleep(2)
                continue
            if not worked:
                self.wake.clear()
                try:
                    await asyncio.wait_for(self.wake.wait(), timeout=2)
                except asyncio.TimeoutError:
                    pass
