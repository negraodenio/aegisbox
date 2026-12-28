-- Rollback Migration 003 (preserves `aegisbox_knowledge` v2.1 KG tables)
DROP TABLE IF EXISTS aegisbox_knowledge.adaptive_ingestion_jobs CASCADE;
DROP TABLE IF EXISTS aegisbox_knowledge.retrieval_chunks CASCADE;
DROP TABLE IF EXISTS aegisbox_knowledge.semantic_units CASCADE;
DROP TABLE IF EXISTS aegisbox_knowledge.embedding_cache CASCADE;
DROP TABLE IF EXISTS aegisbox_knowledge.ingestion_documents CASCADE;
DELETE FROM aegisbox_knowledge.schema_migrations WHERE version = 3;
