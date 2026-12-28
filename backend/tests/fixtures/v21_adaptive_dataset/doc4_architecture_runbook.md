# AegisBox Technical Runbook — Adaptive Ingestion & pgvector Operations

## Procedimento 1.1 — Safe Backup & Schema Verification
Prerequisite: Verify PostgreSQL `vectordb` service is healthy before triggering maintenance reindexing.

WARNING: Never mix 1024-dimensional `bge-m3:567m` embeddings with 384-dimensional `multilingual-e5-small` vectors inside the same cosine search query.

```sql
SELECT count(*) FROM aegisbox_knowledge.retrieval_chunks WHERE is_active = TRUE;
```

## Procedimento 1.2 — Backpressure Recovery
When available RAM drops below the profile threshold (`min_free_ram_mb`), non-urgent ingestion priority 3 and 4 jobs pause automatically while urgent priority 1 documents and active RAG queries continue uninterrupted.
