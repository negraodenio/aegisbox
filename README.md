# AegisBox Europe v2.1.4 — Sovereign AI Appliance (Debian 12 Minimal)

Plataforma de **IA privada nos documentos da empresa**, em **português europeu (PT-PT)**, **sem faturas por token**, com **citações rastreáveis**, **auditoria encadeada por hash** e **execução 100% local após provisionamento**.

> **Nota honesta de posicionamento:** A AegisBox é ideal para PMEs reguladas, escritórios de advogados e equipas com dados sensíveis que exigem soberania, custo previsível e conformidade PT/UE. **Não** substitui modelos frontier em raciocínio geral aberto nem o ecossistema colaborativo do Microsoft 365.

---

## 1. Matriz de Capacidades Reais (v2.1.4)

| Capacidade | Estado | Notas |
|---|---|---|
| Chat local (LibreChat + Ollama) | Implementado | Endpoints restritos a `custom` (`talk_data` + `ollama`), sem APIs pagas |
| Talk to Data (RAG híbrido + citações) | Implementado | Streaming real token-a-token (`TTD_TRUE_STREAMING=true`), histórico limitado e sanitizado (últimos 2 turnos), `verify_answer_grounding()` |
| Estúdio Documental (6 templates PT/UE) | Implementado | Excertos relevantes da biblioteca (até 20 págs. / 4 docs), rascunho determinístico + refinamento opcional Ollama |
| Guardar rascunho editado | **Corrigido (v2.1.4)** | Envia `edited_content` verbatim sem regenerar no servidor |
| Editar documentos existentes & versões | **Novo (v2.1.4)** | `GET/PUT /api/documents/{id}/content`, histórico `v1/v2/v3`, restauro por versão e badge `vN` na biblioteca |
| Exportar `.DOCX`, `.MD` e `.PDF` | **Expandido (v2.1.4)** | `.docx` via `python-docx` e `.pdf` 1.4 pesquisável (PT-PT WinAnsi) sem dependências extras |
| Comparar versões & Redline Word | **Expandido (v2.1.4)** | Diff cláusula-a-cláusula na UI + `.docx` com **Alterações Registadas reais (`w:del` / `w:ins`)** |
| Preencher minutas Word do cliente | **Novo (v2.1.4)** | Deteta `{{campo}}` em `.docx` (parágrafos, tabelas, cabeçalhos/rodapés) e preenche preservando estilos |
| Validação PT/UE & Parecer Redline | Implementado | Regras determinísticas, score `0–100`, exportação `.DOCX`, `.PDF`, `.MD` e **Redline Word (`w:del`/`w:ins`)** |
| Multi-tenant PostgreSQL RLS + Auditoria | Implementado | `ENABLE` + `FORCE ROW LEVEL SECURITY`, papéis runtime `NOSUPERUSER`/`NOBYPASSRLS` |
| Backups cifrados AES-256 + rotação | **Novo (v2.1.4)** | `backup-aegisbox.sh --encrypt --keep=7` e `restore-aegisbox.sh` com suporte `.tar.gz.enc` |
| Firewall offline pós-provisionamento | **Novo (v2.1.4)** | `configure-offline-firewall.sh --apply` + `verify-offline-mode.sh` |
| Curso interno (8 módulos PT-PT) | Implementado | Markdown leve acessível em `/curso` e via **Perfil → Ajuda** |
| OCR para PDF digitalizado | Ainda não incluído | PDFs sem texto extraível são recusados com mensagem explícita |
| Validação em mini-PC físico Debian 12 | Pendente de campo | Use `scripts/pilot-readiness-verify.sh` após instalação física |

---

## 2. Perfis de Hardware (`profiles/`)

- [`profiles/entry-16gb.env`](profiles/entry-16gb.env) — **16 GB RAM**: `RAG_CONTEXT_CHARS=2400`, `RAG_TOP_K=4`, `OLLAMA_NUM_CTX=4096`, `OLLAMA_NUM_PREDICT=512`, `TTD_MAX_FILE_MB=10`, `TTD_MAX_DOCUMENTS=200`.
- [`profiles/mid-32gb.env`](profiles/mid-32gb.env) — **32 GB RAM (recomendado)**: `RAG_CONTEXT_CHARS=5500`, `RAG_TOP_K=6`, `OLLAMA_NUM_CTX=4096`, `OLLAMA_NUM_PREDICT=1024`, `TTD_MAX_FILE_MB=25`, `TTD_MAX_DOCUMENTS=500`.
- [`profiles/enterprise-64gb.env`](profiles/enterprise-64gb.env) — **64 GB+ RAM**: `RAG_CONTEXT_CHARS=9000`, `RAG_TOP_K=8`, `OLLAMA_NUM_CTX=8192`, `OLLAMA_NUM_PREDICT=1536`, `TTD_MAX_FILE_MB=50`, `TTD_MAX_DOCUMENTS=2000`.

---

## 3. Instalação Rápida em Debian 12 Minimal

1. Copie a pasta do pacote para o servidor Debian 12 e execute:
   - `sudo ./scripts/install-aegisbox-linux.sh` *(configura Docker, `systemd`, watchdog e backups)*
   - `./scripts/first-boot-setup.sh` *(gera `.env` com `ENDPOINTS=custom` e `ALLOW_REGISTRATION=true` temporário)*
2. Crie imediatamente a conta `ADMIN` inicial no navegador e feche o registo público:
   - `./scripts/close-registration.sh`
3. Instale os modelos locais (e registe proveniência em `.models-provenance.json`):
   - `./scripts/install-eu-models.sh --profile=mid-32gb`
4. *(Recomendado em clientes offline)* Bloqueie egress externo da rede `aegisbox_edge`:
   - `sudo ./scripts/configure-offline-firewall.sh --apply`
   - `./scripts/verify-offline-mode.sh`
5. *(Opcional)* Confirme todos os requisitos de piloto físico:
   - `./scripts/pilot-readiness-verify.sh`

Consulte o manual completo de operações em [`docs/ADMIN_OPERATIONS_MANUAL_PT.md`](docs/ADMIN_OPERATIONS_MANUAL_PT.md).

---

## 4. Reprodução do Frontend (`librechat-integration/dist`)

O frontend pré-compilado está incluído em `librechat-integration/dist/` para permitir instalação em Linux sem Node/npm. Para recompilar a partir das fontes oficiais:
1. Clone `https://github.com/LibreChat-AI/LibreChat.git` na tag `v0.8.9`.
2. Aplique `librechat-integration/librechat-native.patch` e copie `librechat-integration/source-patches/client/` sobre `client/`.
3. Execute `npm run build` em `client/` e sincronize `client/dist/` para `librechat-integration/dist/`.

---

## 5. Licenciamento

- Código próprio: ver [`LICENSE`](LICENSE) (Proprietário / Licença de Piloto Comercial).
- Componentes de terceiros (LibreChat MIT, MongoDB SSPL v1, modelos Apache 2.0): ver [`THIRD_PARTY_NOTICES.md`](THIRD_PARTY_NOTICES.md) e [`librechat-integration/LICENSE-LibreChat.txt`](librechat-integration/LICENSE-LibreChat.txt).
