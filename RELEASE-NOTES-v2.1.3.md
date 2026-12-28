# AegisBox Europe — Release Notes v2.1.3

**Data:** 2026-12-14  
**Perfil alvo:** Servidor / Micro-PC Linux Debian 12 (x86_64) — `entry-16gb`, `mid-32gb`, `enterprise-64gb`

## Novidades e Correções desta Release

### 1. Segurança Multi-Tenant e Endurecimento v2.1.3
- **PostgreSQL 15 Row Level Security (RLS) Obrigatório:** 26 tabelas protegidas com `ENABLE` + `FORCE ROW LEVEL SECURITY` (`aegisbox_security` + `aegisbox_knowledge`) e papéis dedicados sem privilégios de superutilizador (`aegisbox_app`, `aegisbox_scanner`, `aegisbox_rag`, `NOSUPERUSER NOBYPASSRLS NOINHERIT`).
- **Trust Chain & Membership estrito (`Migration 005`):** resolução de tenant baseada na identidade autenticada (`tenant_memberships`) com bloqueio fail-closed HTTP `403` e proteção contra overrides em query/headers.
- **Cadeia de Auditoria Monotónica (`Migration 006`):** sequência monotónica por tenant (`chain_seq BIGINT`), serialização por advisory lock transacional (`pg_advisory_xact_lock`) e ferramenta CLI independente de verificação (`python -m talk_to_data.aegisbox.audit_verifier --tenant <tid>`).
- **Workers & Scanners Anti-TOCTOU:** revalidação de propriedade antes e depois da execução de jobs de ingestão, remoção e scanners (`trivy`, `gitleaks`, `syft`, `grype`, `docksec`, `oscap`).
- **Redacção de Side-Channels:** sanitização automática de `TTD_ORG_ID` e caminhos internos (`/tenants/<id>/...`) em respostas da API e exportações.
- **Superfície Local Controlada:** `ENDPOINTS=custom`, `ALLOW_SHARED_LINKS=false`, Agents/Marketplace desativados, e scripts Linux endurecidos de primeiro arranque e fecho de registo (`first-boot-setup.sh`, `close-registration.sh`, `reopen-registration.sh`).

### 2. Frontend Consolidado (Zero Erros TypeScript)
- Corrigidos os 4 erros de tipagem em `CompanyDocuments` (`tsc --noEmit` com **0 erros** em 5.494 ficheiros).
- Build de produção LibreChat v0.8.9 (`vite v8.3.5`) incluído em `librechat-integration/dist/` (550 ficheiros) com **Documentos da Empresa** e **Centro de Controlo** (12 secções integradas).
- Testes unitários frontend aprovados (`42/42` Jest) e backend aprovados (`225 passed, 4 skipped` em host + `229 passed` em suíte PostgreSQL 15 descartável antes do refinamento final de redacção em regex).

### 3. Instalação Rápida em Debian 12 (Pacote Autocontido)
```bash
sudo bash scripts/install-aegisbox-linux.sh mid-32gb
# 1. Aceda via HTTPS/Caddy e crie a conta ADMIN inicial
# 2. Feche imediatamente o registo aberto:
sudo bash scripts/close-registration.sh
```

> **Nota sobre validação:** Esta release foi integralmente validada em Linux containerizado e ambiente staging Docker no Windows; a validação em hardware físico Debian 12 deve seguir o playbook da fase física antes da entrada em produção.
