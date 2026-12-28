-- AegisBox Europe v2.1.0 — Knowledge Intelligence & GraphRAG Rollback (DOWN)
-- Cleanly removes ONLY `aegisbox_knowledge` without touching `public` (pgvector) or `aegisbox_security`.

DROP SCHEMA IF EXISTS aegisbox_knowledge CASCADE;
