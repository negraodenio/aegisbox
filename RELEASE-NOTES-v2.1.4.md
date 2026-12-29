# Release Notes — AegisBox Europe v2.1.4 (Pilot-Ready)

Data: **2026-12-29**

Esta versão resolve todos os bloqueios de código, funcionalidades documentais, licenciamento, operação offline e documentação identificados na auditoria técnica à v2.1.3.

## Correções & Novas Funcionalidades

1. **Bug corrigido — Guardar rascunho editado no Estúdio Documental:** `POST /api/documents/generate` aceita `edited_content` e persiste o texto editado verbatim sem regenerar nem chamar o Ollama.
2. **Edição & Versionamento de Documentos da Biblioteca:**
   - Novos endpoints `GET/PUT /api/documents/{id}/content`, `GET /api/documents/{id}/versions` e `POST /api/documents/{id}/versions/{v}/restore`.
   - Nova tabela SQLite `document_versions` com snapshot automático da `v1`, RBAC estrito (dono para `personal`, `ADMIN` para `corporate`, leitura apenas para `reference`) e modal `DocumentEditorModal` com badge `vN` na UI.
3. **Referências Relevantes no Estúdio Documental:** `extract_relevant_reference_excerpts()` pesquisa até 20 páginas em até 4 documentos, ranqueando cláusulas/parágrafos por relevância temática (substituindo o corte de 260 caracteres).
4. **Exportação PDF 1.4 Nativa & Pesquisável (PT-PT):** `markdown_to_pdf_bytes()`, `POST /api/documents/export-pdf` e `?format=pdf` na exportação de validação.
5. **Diff Cláusula-a-Cláusula & Redline Word Real (`w:del` / `w:ins`):** `compare_catalog_documents()` devolve `clause_diffs` e `diff_summary`; novos builders OOXML com `<w:trackRevisions/>`, `POST /api/documents/compare-redline-docx` e `GET /api/documents/{id}/validation-export?format=redline_docx`.
6. **Templates Word do Cliente (`{{campo}}`):** deteção automática (`GET /api/documents/{id}/placeholders`) e preenchimento preservando estilos (`POST /api/documents/{id}/fill-template`) + `ClientTemplateModal`.
7. **RAG / Streaming / Histórico / Perfis Escaláveis:**
   - `RAG_CONTEXT_CHARS` suporta até `10000` chars; `RAG_TOP_K`, `OLLAMA_NUM_CTX`, `OLLAMA_NUM_PREDICT`, `TTD_MAX_FILE_MB` e `TTD_MAX_DOCUMENTS` parametrizáveis nos perfis `16/32/64 GB`.
   - Streaming real token-a-token (`TTD_TRUE_STREAMING=true`) e histórico multi-turn sanitizado (últimos 2 turnos) em `/v1/chat/completions`.
8. **Segurança Operacional, Licenciamento & Docs:**
   - `backup-aegisbox.sh` / `restore-aegisbox.sh` com cifragem opcional AES-256-CBC (PBKDF2) e rotação (`BACKUP_KEEP_COUNT=7`).
   - Novos scripts `configure-offline-firewall.sh`, `verify-offline-mode.sh` e `pilot-readiness-verify.sh`.
   - `install-eu-models.sh` com verificação opcional `AMALIA_GGUF_SHA256` e `.models-provenance.json`.
   - `LICENSE`, `THIRD_PARTY_NOTICES.md` (incluindo aviso jurídico MongoDB SSPL v1 e proveniência AMALIA GGUF), `README.md` limpo sem caminhos locais e `docs/ADMIN_OPERATIONS_MANUAL_PT.md`.

## Limitações Conhecidas & Passo Final de Campo

- **Hardware físico Debian 12:** a validação física em mini-PC (16/32 GB), corte de energia real e teste com cabo de rede desligado permanecem por executar em máquina de piloto usando `scripts/pilot-readiness-verify.sh`.
- **Medição real `amalia-9b` em staging (`6 GiB` cap):** o modelo `amalia-9b:latest` carregou com **`5.9 GB`** (`n_ctx=4096`, `100% CPU`), atingiu `5.465 GiB / 6 GiB` (`91.09%`, `155 GB` Block I/O) e excedeu o timeout de `240s` (HTTP `500`) — sem resultados simulados. Ver `benchmarks/aegisbox_llm_001/results/staging_amalia_measurement_20261229.md`. Em produção CPU, `amalia-9b` exige **`mid-32gb` (`OLLAMA_MEM=14g`)**; o benchmark completo de 100 perguntas deve correr no mini-PC físico de 32 GB.
- **OCR:** PDFs digitalizados sem texto selecionável continuam a ser recusados.
