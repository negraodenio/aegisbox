"""Incremental & Versioned Adaptive Ingestion Engine (AegisBox v2.1)."""
from __future__ import annotations

import hashlib
from pathlib import Path
import time
from typing import Any

from .adaptive_chunker import (
    PREPROCESSING_VERSION,
    AdaptiveChunkingEngine,
)
from .embedding_manager import EmbeddingManager, EmbeddingProviderError
from .extractor import extract_document_to_graph
from .repository import KnowledgeRepository, _require_tenant
from .resource_manager import ResourceManager


class AdaptiveIngestionPausedError(RuntimeError):
    """Raised when ingestion is paused due to resource backpressure or admin control."""


class AdaptiveIngestionEngine:
    """Orchestrates structure analysis, hierarchical chunking, incremental embeddings, and KG updates."""

    def __init__(
        self,
        *,
        knowledge_repo: KnowledgeRepository,
        embedding_manager: EmbeddingManager,
        resource_manager: ResourceManager,
        security_repo: Any | None = None,
        catalog: Any | None = None,
        settings: Any | None = None,
        chunker: AdaptiveChunkingEngine | None = None,
    ):
        self.repo = knowledge_repo
        self.embeddings = embedding_manager
        self.resources = resource_manager
        self.security_repo = security_repo
        self.catalog = catalog
        self.settings = settings
        self.chunker = chunker or AdaptiveChunkingEngine()

    async def ingest_bytes(
        self,
        *,
        tenant_id: str,
        document_id: str,
        filename: str,
        extension: str,
        raw_bytes: bytes,
        source_url: str = "",
        priority: int = 2,
        actor_id: str = "system",
        force_reprocess: bool = False,
        generate_embeddings: bool = True,
        sync_kg: bool = True,
        respect_backpressure: bool = True,
        job_id: str | None = None,
        http_client: Any | None = None,
    ) -> dict[str, Any]:
        """Run 10-step incremental, idempotent adaptive ingestion with full audit & provenance."""
        t0 = time.perf_counter()
        tid = _require_tenant(tenant_id)
        doc_sha = hashlib.sha256(raw_bytes).hexdigest()

        # 1. Check backpressure & hardware profile before heavy work
        res_state = self.resources.evaluate_resources(priority=priority, tenant_id=tid)
        if respect_backpressure and res_state["should_pause_job"]:
            if job_id:
                self.repo.finish_adaptive_job(
                    tid,
                    job_id,
                    status="paused",
                    profile=res_state["profile"],
                    batch_size=res_state["effective_batch_size"],
                    error=res_state["throttle_reason"],
                )
            raise AdaptiveIngestionPausedError(res_state["throttle_reason"] or "Ingestão em pausa por backpressure.")

        cfg = self.resources.get_config(tenant_id=tid)
        overlap_override = cfg.get("overlap_tokens")
        eff_batch = int(res_state["effective_batch_size"])

        # 2. Check existing version & duplicate content within tenant
        latest = self.repo.get_latest_ingestion_document(tid, document_id)
        if not force_reprocess and latest and latest.get("content_sha256") == doc_sha:
            same_pre = (latest.get("metadata") or {}).get("preprocessing_version") == PREPROCESSING_VERSION
            active_existing = self.repo.get_active_chunks_by_document(tid, document_id)
            same_model = all(
                c.get("model_id") == self.embeddings.model_id
                and c.get("model_version") == self.embeddings.model_version
                and int(c.get("vector_dim") or 0) == self.embeddings.vector_dim
                for c in active_existing
            )
            if same_pre and active_existing and (not generate_embeddings or same_model):
                elapsed_ms = round((time.perf_counter() - t0) * 1000, 2)
                if job_id:
                    self.repo.finish_adaptive_job(
                        tid,
                        job_id,
                        status="completed",
                        strategy=latest.get("strategy"),
                        profile=res_state["profile"],
                        batch_size=eff_batch,
                        chunks_total=len(active_existing),
                        chunks_created=0,
                        chunks_reused=len(active_existing),
                        embeddings_generated=0,
                        embeddings_reused=len(active_existing) if generate_embeddings else 0,
                        duplicates_avoided=1,
                        ingestion_ms=elapsed_ms,
                        embedding_ms=0.0,
                    )
                return {
                    "document_id": document_id,
                    "version_number": int(latest["version_number"]),
                    "strategy": latest["strategy"],
                    "domain": latest["domain"],
                    "idempotent_skip": True,
                    "duplicates_avoided": 1,
                    "semantic_units_count": int(latest.get("unit_count") or 0),
                    "chunks_total": len(active_existing),
                    "chunks_created": 0,
                    "chunks_reused": len(active_existing),
                    "embeddings_generated": 0,
                    "embeddings_reused": len(active_existing) if generate_embeddings else 0,
                    "ingestion_ms": elapsed_ms,
                    "embedding_ms": 0.0,
                    "profile": res_state["profile"],
                    "batch_size": eff_batch,
                    "model_id": self.embeddings.model_id,
                    "model_version": self.embeddings.model_version,
                    "vector_dim": self.embeddings.vector_dim,
                }

        duplicate_hash_hit = self.repo.find_ingestion_document_by_hash(tid, doc_sha)
        dup_avoided = 1 if (duplicate_hash_hit and duplicate_hash_hit.get("document_id") != document_id) else 0
        next_version = int(latest["version_number"]) + 1 if latest else 1

        # Diff previous active chunk hashes to compute genuine chunk reuse
        prev_chunks = self.repo.get_active_chunks_by_document(tid, document_id) if latest else []
        prev_hashes = {c["content_hash"] for c in prev_chunks}

        # 3. Build 3-level hierarchy
        doc_lvl1, units, chunks = self.chunker.build_hierarchy(
            document_id=document_id,
            filename=filename,
            extension=extension,
            raw_bytes=raw_bytes,
            tenant_id=tid,
            source_url=source_url,
            version_number=next_version,
            overlap_override=overlap_override,
        )

        # 4. Compute incremental embeddings via tenant cache
        chunk_dicts_for_emb = [{"id": c.id, "content_hash": c.content_hash, "text": c.text} for c in chunks]
        emb_gen = 0
        emb_reuse = 0
        emb_ms = 0.0
        cache_keys: dict[str, str] = {}
        if generate_embeddings and chunk_dicts_for_emb:
            try:
                emb_res = await self.embeddings.embed_chunks(
                    tenant_id=tid,
                    chunks=chunk_dicts_for_emb,
                    batch_size=eff_batch,
                    client=http_client,
                )
                cache_keys = emb_res["cache_keys"]
                emb_gen = int(emb_res["embeddings_generated"])
                emb_reuse = int(emb_res["embeddings_reused"])
                emb_ms = float(emb_res["embedding_ms"])
            except EmbeddingProviderError as exc:
                if job_id:
                    self.repo.finish_adaptive_job(
                        tid,
                        job_id,
                        status="retry",
                        strategy=doc_lvl1.strategy,
                        profile=res_state["profile"],
                        batch_size=eff_batch,
                        chunks_total=len(chunks),
                        embeddings_generated=exc.partial_generated,
                        embeddings_reused=exc.partial_reused,
                        error=str(exc)[:300],
                    )
                raise

        chunks_reused = sum(1 for c in chunks if c.content_hash in prev_hashes)
        chunks_created = len(chunks) - chunks_reused

        # 5. Persist hierarchical units + chunks (marking older chunks inactive while retaining audit history)
        unit_rows = [
            {
                "id": u.id,
                "unit_index": u.unit_index,
                "unit_type": u.unit_type,
                "title": u.title,
                "section_path": u.section_path,
                "parent_unit_id": u.parent_unit_id,
                "page_number": u.page_number,
                "sheet_name": u.sheet_name,
                "text": u.text,
                "token_count": u.token_count,
                "content_hash": u.content_hash,
                "metadata": u.metadata,
            }
            for u in units
        ]
        chunk_rows = [
            {
                "id": c.id,
                "semantic_unit_id": c.semantic_unit_id,
                "chunk_index": c.chunk_index,
                "section_reference": c.section_reference,
                "page_number": c.page_number,
                "sheet_name": c.sheet_name,
                "text": c.text,
                "token_count": c.token_count,
                "content_hash": c.content_hash,
                "embedding_cache_key": cache_keys.get(c.id, self.embeddings.cache_key_for(tid, c.content_hash)),
                "model_id": self.embeddings.model_id,
                "model_version": self.embeddings.model_version,
                "vector_dim": self.embeddings.vector_dim,
                "metadata": c.metadata,
            }
            for c in chunks
        ]
        self.repo.replace_document_hierarchy(
            tid,
            document_id=document_id,
            version_number=next_version,
            units=unit_rows,
            chunks=chunk_rows,
        )
        self.repo.record_ingestion_document(
            tid,
            {
                "document_id": document_id,
                "filename": filename,
                "extension": doc_lvl1.extension,
                "document_type": doc_lvl1.document_type,
                "domain": doc_lvl1.domain,
                "strategy": doc_lvl1.strategy,
                "source_url": source_url,
                "version_number": next_version,
                "content_sha256": doc_sha,
                "document_date": doc_lvl1.document_date,
                "metadata": {
                    **doc_lvl1.metadata,
                    "model_id": self.embeddings.model_id,
                    "model_version": self.embeddings.model_version,
                    "vector_dim": self.embeddings.vector_dim,
                },
                "unit_count": len(units),
                "chunk_count": len(chunks),
                "status": "completed",
            },
        )

        # 6. Incremental Knowledge Graph synchronization when catalog/settings are available
        kg_summary = None
        cat_tid = tid if getattr(self.catalog, "multi_tenant", False) else None
        if sync_kg and self.catalog is not None and self.settings is not None and self.catalog.get(document_id, tenant_id=cat_tid):
            try:
                kg_summary = await extract_document_to_graph(
                    knowledge_repo=self.repo,
                    security_repo=self.security_repo,
                    catalog=self.catalog,
                    settings=self.settings,
                    tenant_id=tid,
                    document_id=document_id,
                    actor_id=actor_id,
                    incremental=True,
                    use_llm=False,
                    http_client=http_client,
                )
            except Exception:
                kg_summary = {"status": "skipped_on_error"}

        elapsed_ms = round((time.perf_counter() - t0) * 1000, 2)
        if job_id:
            self.repo.finish_adaptive_job(
                tid,
                job_id,
                status="completed",
                strategy=doc_lvl1.strategy,
                profile=res_state["profile"],
                batch_size=eff_batch,
                chunks_total=len(chunks),
                chunks_created=chunks_created,
                chunks_reused=chunks_reused,
                embeddings_generated=emb_gen,
                embeddings_reused=emb_reuse,
                duplicates_avoided=dup_avoided,
                ingestion_ms=elapsed_ms,
                embedding_ms=emb_ms,
            )

        if self.security_repo is not None:
            self.security_repo.append_audit(
                source="adaptive_ingestion",
                category="ingestion",
                action="adaptive_document_ingested",
                resource=filename,
                actor_id=actor_id,
                result="success",
                correlation_id=job_id or document_id,
                metadata={
                    "document_id": document_id,
                    "version": next_version,
                    "strategy": doc_lvl1.strategy,
                    "units": len(units),
                    "chunks": len(chunks),
                    "emb_generated": emb_gen,
                    "emb_reused": emb_reuse,
                },
                tenant_id=tid,
            )

        return {
            "document_id": document_id,
            "version_number": next_version,
            "strategy": doc_lvl1.strategy,
            "domain": doc_lvl1.domain,
            "document_type": doc_lvl1.document_type,
            "idempotent_skip": False,
            "duplicates_avoided": dup_avoided,
            "semantic_units_count": len(units),
            "chunks_total": len(chunks),
            "chunks_created": chunks_created,
            "chunks_reused": chunks_reused,
            "embeddings_generated": emb_gen,
            "embeddings_reused": emb_reuse,
            "ingestion_ms": elapsed_ms,
            "embedding_ms": emb_ms,
            "profile": res_state["profile"],
            "batch_size": eff_batch,
            "model_id": self.embeddings.model_id,
            "model_version": self.embeddings.model_version,
            "vector_dim": self.embeddings.vector_dim,
            "kg_sync": kg_summary,
        }

    async def ingest_catalog_document(
        self,
        *,
        tenant_id: str,
        document_id: str,
        priority: int = 2,
        actor_id: str = "system",
        force_reprocess: bool = False,
        generate_embeddings: bool = True,
        sync_kg: bool = True,
        respect_backpressure: bool = True,
        job_id: str | None = None,
        http_client: Any | None = None,
    ) -> dict[str, Any]:
        if self.catalog is None:
            raise ValueError("Catalog não configurado no AdaptiveIngestionEngine.")
        cat_tid = tenant_id if getattr(self.catalog, "multi_tenant", False) else None
        row = self.catalog.get(document_id, tenant_id=cat_tid)
        if not row:
            raise ValueError(f"Documento {document_id} não encontrado no catálogo.")
        doc_path: Path = self.catalog.path(row, tenant_id=cat_tid)
        raw_bytes = doc_path.read_bytes()
        pub_url = getattr(self.settings, "public_url", "") if self.settings is not None else ""
        src_url = f"{pub_url}/company-documents?document={document_id}" if pub_url else f"/company-documents?document={document_id}"
        return await self.ingest_bytes(
            tenant_id=tenant_id,
            document_id=document_id,
            filename=row["name"],
            extension=row["extension"],
            raw_bytes=raw_bytes,
            source_url=src_url,
            priority=priority,
            actor_id=actor_id,
            force_reprocess=force_reprocess,
            generate_embeddings=generate_embeddings,
            sync_kg=sync_kg,
            respect_backpressure=respect_backpressure,
            job_id=job_id,
            http_client=http_client,
        )
