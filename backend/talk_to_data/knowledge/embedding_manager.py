"""Centralized Embedding Manager with tenant-isolated cache, batching, retries, and compatibility validation."""
from __future__ import annotations

import asyncio
import hashlib
import math
import time
from typing import Any

import httpx

from .adaptive_chunker import PREPROCESSING_VERSION
from .repository import KnowledgeRepository, _require_tenant


EMBEDDING_MODELS: dict[str, dict[str, Any]] = {
    "bge-m3:567m": {
        "model_id": "bge-m3:567m",
        "version": "1.0",
        "vector_dim": 1024,
        "max_tokens": 8192,
        "role": "baseline",
        "quantization_note": "Baseline multilingual model (1024d). Quantized Ollama variants preserve 1024d compatibility while lowering VRAM/RAM overhead.",
        "recommended_profiles": ["balanced", "performance"],
    },
    "bge-m3:567m-q8_0": {
        "model_id": "bge-m3:567m-q8_0",
        "version": "1.0",
        "vector_dim": 1024,
        "max_tokens": 8192,
        "role": "quantized_candidate",
        "quantization_note": "8-bit quantized BGE-M3 candidate retaining 1024d compatibility with existing bge-m3 collections.",
        "recommended_profiles": ["economy", "balanced"],
    },
    "multilingual-e5-small": {
        "model_id": "multilingual-e5-small",
        "version": "1.0",
        "vector_dim": 384,
        "max_tokens": 512,
        "role": "lightweight_candidate",
        "quantization_note": "Lightweight 384d model for constrained hardware; requires isolated index migration before replacing 1024d BGE-M3.",
        "recommended_profiles": ["economy"],
    },
    "all-minilm:22m": {
        "model_id": "all-minilm:22m",
        "version": "1.0",
        "vector_dim": 384,
        "max_tokens": 512,
        "role": "staging_lightweight",
        "quantization_note": "Compact 384d staging model; dimensionally incompatible with 1024d BGE-M3 in shared vector indexes.",
        "recommended_profiles": ["staging"],
    },
}


class EmbeddingProviderError(RuntimeError):
    """Raised when the embedding backend fails after bounded retries."""

    def __init__(self, message: str, *, partial_generated: int = 0, partial_reused: int = 0):
        super().__init__(message)
        self.partial_generated = partial_generated
        self.partial_reused = partial_reused


def resolve_model_spec(model_id: str | None) -> dict[str, Any]:
    raw = (model_id or "bge-m3:567m").strip() or "bge-m3:567m"
    low = raw.lower()
    if raw in EMBEDDING_MODELS:
        return dict(EMBEDDING_MODELS[raw])
    if "bge-m3" in low:
        return {
            "model_id": raw,
            "version": "1.0",
            "vector_dim": 1024,
            "max_tokens": 8192,
            "role": "baseline_variant",
            "quantization_note": "BGE-M3 variant retaining 1024d geometry.",
            "recommended_profiles": ["economy", "balanced", "performance"],
        }
    if "e5-small" in low or "all-minilm" in low:
        return {
            "model_id": raw,
            "version": "1.0",
            "vector_dim": 384,
            "max_tokens": 512,
            "role": "lightweight_candidate",
            "quantization_note": "384d compact embedding model.",
            "recommended_profiles": ["economy"],
        }
    return {
        "model_id": raw,
        "version": "1.0",
        "vector_dim": 768,
        "max_tokens": 2048,
        "role": "custom",
        "quantization_note": "Custom configured embedding model.",
        "recommended_profiles": ["balanced"],
    }


def build_cache_key(
    *,
    tenant_id: str,
    content_hash: str,
    model_id: str,
    model_version: str,
    preprocessing_version: str = PREPROCESSING_VERSION,
) -> str:
    """Build strict tenant- and version-isolated cache key."""
    tid = _require_tenant(tenant_id)
    raw = f"{tid}|{content_hash}|{model_id}|{model_version}|{preprocessing_version}"
    return "ek-" + hashlib.sha256(raw.encode("utf-8")).hexdigest()


def validate_vector_compatibility(
    *,
    stored_model_id: str,
    stored_dim: int,
    active_model_id: str,
    active_dim: int,
) -> tuple[bool, str]:
    if int(stored_dim) != int(active_dim):
        return (
            False,
            f"Incompatibilidade dimensional: armazenado {stored_model_id} ({stored_dim}d) vs ativo {active_model_id} ({active_dim}d). Migração explícita necessária.",
        )
    if stored_model_id != active_model_id and ("bge-m3" not in stored_model_id.lower() or "bge-m3" not in active_model_id.lower()):
        return (
            False,
            f"Espaços vetoriais distintos ({stored_model_id} vs {active_model_id}); não misturar na mesma pesquisa.",
        )
    return (True, "compatible")


class EmbeddingManager:
    """Centralized embedding batcher with caching, deduplication, retries, and telemetry."""

    def __init__(
        self,
        *,
        repo: KnowledgeRepository,
        ollama_url: str,
        model_id: str = "bge-m3:567m",
        preprocessing_version: str = PREPROCESSING_VERSION,
        http_client: httpx.AsyncClient | None = None,
        timeout_seconds: float = 30.0,
        max_retries: int = 2,
    ):
        self.repo = repo
        self.ollama_url = (ollama_url or "http://ollama:11434").rstrip("/")
        self.spec = resolve_model_spec(model_id)
        self.model_id = self.spec["model_id"]
        self.model_version = self.spec["version"]
        self.vector_dim = int(self.spec["vector_dim"])
        self.preprocessing_version = preprocessing_version
        self.http_client = http_client
        self.timeout_seconds = float(timeout_seconds)
        self.max_retries = max(0, min(int(max_retries), 5))
        self.metrics: dict[str, Any] = {
            "embeddings_generated": 0,
            "embeddings_reused": 0,
            "cache_hits": 0,
            "cache_misses": 0,
            "batches_executed": 0,
            "failed_batches": 0,
            "retries": 0,
            "total_embedding_ms": 0.0,
            "last_error": None,
        }

    def cache_key_for(self, tenant_id: str, content_hash: str) -> str:
        return build_cache_key(
            tenant_id=tenant_id,
            content_hash=content_hash,
            model_id=self.model_id,
            model_version=self.model_version,
            preprocessing_version=self.preprocessing_version,
        )

    def _validate_vector(self, vec: Any) -> list[float]:
        if not isinstance(vec, list) or len(vec) != self.vector_dim:
            raise ValueError(
                f"Dimensão de embedding inválida recebida ({len(vec) if isinstance(vec, list) else 'N/A'} vs {self.vector_dim} esperado)."
            )
        clean = [float(x) for x in vec]
        if any(not math.isfinite(x) for x in clean):
            raise ValueError("Vetor de embedding contém valores não finitos.")
        return clean

    async def _call_ollama_embed(self, texts: list[str], *, client: httpx.AsyncClient | None = None) -> list[list[float]]:
        own_client = client is None and self.http_client is None
        cli = client or self.http_client or httpx.AsyncClient(timeout=self.timeout_seconds, trust_env=False)
        last_exc: Exception | None = None
        try:
            for attempt in range(self.max_retries + 1):
                try:
                    resp = await cli.post(
                        f"{self.ollama_url}/api/embed",
                        json={"model": self.model_id, "input": texts, "truncate": True},
                        timeout=self.timeout_seconds,
                    )
                    if resp.status_code == 404:
                        # Older Ollama /api/embeddings fallback (single prompt)
                        out: list[list[float]] = []
                        for txt in texts:
                            r2 = await cli.post(
                                f"{self.ollama_url}/api/embeddings",
                                json={"model": self.model_id, "prompt": txt},
                                timeout=self.timeout_seconds,
                            )
                            r2.raise_for_status()
                            d2 = r2.json()
                            out.append(self._validate_vector(d2.get("embedding")))
                        return out
                    resp.raise_for_status()
                    data = resp.json()
                    raw_embs = data.get("embeddings")
                    if not isinstance(raw_embs, list) or len(raw_embs) != len(texts):
                        raise ValueError("Resposta /api/embed inconsistente com tamanho do batch.")
                    return [self._validate_vector(v) for v in raw_embs]
                except (httpx.HTTPError, ValueError) as exc:
                    last_exc = exc
                    if attempt < self.max_retries:
                        self.metrics["retries"] += 1
                        await asyncio.sleep(0.05 * (2**attempt))
                    else:
                        self.metrics["failed_batches"] += 1
                        self.metrics["last_error"] = str(exc)[:240]
            raise EmbeddingProviderError(f"Falha ao gerar embeddings em Ollama: {last_exc}")
        finally:
            if own_client:
                await cli.aclose()

    async def embed_chunks(
        self,
        *,
        tenant_id: str,
        chunks: list[dict[str, Any]],
        batch_size: int = 2,
        client: httpx.AsyncClient | None = None,
    ) -> dict[str, Any]:
        """Resolve embeddings incrementally from tenant cache, generating only missing/changed chunks."""
        tid = _require_tenant(tenant_id)
        t0 = time.perf_counter()
        bounded_batch = max(1, min(int(batch_size), 32))
        resolved_keys: dict[str, str] = {}
        generated = 0
        reused = 0
        misses_by_hash: dict[str, dict[str, Any]] = {}

        for ch in chunks:
            chash = str(ch["content_hash"])
            ckey = self.cache_key_for(tid, chash)
            resolved_keys[ch["id"]] = ckey
            cached = self.repo.get_cached_embedding(tid, ckey)
            if cached and int(cached.get("vector_dim") or 0) == self.vector_dim:
                reused += 1
                self.metrics["cache_hits"] += 1
                self.metrics["embeddings_reused"] += 1
            elif chash not in misses_by_hash:
                misses_by_hash[chash] = {"cache_key": ckey, "content_hash": chash, "text": str(ch["text"])}
                self.metrics["cache_misses"] += 1
            else:
                # Duplicate content within same ingestion batch shares single generation call
                reused += 1
                self.metrics["embeddings_reused"] += 1

        pending = list(misses_by_hash.values())
        for i in range(0, len(pending), bounded_batch):
            slice_items = pending[i : i + bounded_batch]
            try:
                vectors = await self._call_ollama_embed([it["text"] for it in slice_items], client=client)
            except EmbeddingProviderError as exc:
                raise EmbeddingProviderError(
                    str(exc),
                    partial_generated=generated,
                    partial_reused=reused,
                ) from exc
            self.metrics["batches_executed"] += 1
            for item, vec in zip(slice_items, vectors):
                self.repo.put_cached_embedding(
                    tid,
                    cache_key=item["cache_key"],
                    content_hash=item["content_hash"],
                    model_id=self.model_id,
                    model_version=self.model_version,
                    preprocessing_version=self.preprocessing_version,
                    vector_dim=self.vector_dim,
                    vector=vec,
                )
                generated += 1
                self.metrics["embeddings_generated"] += 1

        elapsed_ms = round((time.perf_counter() - t0) * 1000, 2)
        self.metrics["total_embedding_ms"] = round(self.metrics["total_embedding_ms"] + elapsed_ms, 2)
        return {
            "cache_keys": resolved_keys,
            "embeddings_generated": generated,
            "embeddings_reused": reused,
            "embedding_ms": elapsed_ms,
            "model_id": self.model_id,
            "model_version": self.model_version,
            "vector_dim": self.vector_dim,
            "batch_size": bounded_batch,
        }

    async def embed_query(self, query_text: str, *, client: httpx.AsyncClient | None = None) -> list[float] | None:
        clean = (query_text or "").strip()
        if not clean:
            return None
        try:
            vecs = await self._call_ollama_embed([clean], client=client)
            return vecs[0] if vecs else None
        except EmbeddingProviderError:
            return None

    async def probe_available_models(self, *, client: httpx.AsyncClient | None = None) -> dict[str, Any]:
        """Inspect Ollama /api/tags to verify whether baseline and candidate models are installed."""
        own_client = client is None and self.http_client is None
        cli = client or self.http_client or httpx.AsyncClient(timeout=5.0, trust_env=False)
        try:
            resp = await cli.get(f"{self.ollama_url}/api/tags", timeout=5.0)
            if resp.status_code != 200:
                return {"reachable": False, "installed_models": [], "candidates": EMBEDDING_MODELS}
            names = [str(m.get("name") or "") for m in (resp.json().get("models") or []) if isinstance(m, dict)]
            return {
                "reachable": True,
                "active_model": self.model_id,
                "active_version": self.model_version,
                "active_dim": self.vector_dim,
                "installed_models": names,
                "baseline_present": any("bge-m3" in n.lower() for n in names),
                "e5_small_present": any("e5-small" in n.lower() for n in names),
                "candidates": EMBEDDING_MODELS,
            }
        except (httpx.HTTPError, ValueError):
            return {"reachable": False, "installed_models": [], "candidates": EMBEDDING_MODELS}
        finally:
            if own_client:
                await cli.aclose()

    def get_metrics(self) -> dict[str, Any]:
        return {
            "active_model": self.model_id,
            "model_version": self.model_version,
            "vector_dim": self.vector_dim,
            "preprocessing_version": self.preprocessing_version,
            **self.metrics,
        }
