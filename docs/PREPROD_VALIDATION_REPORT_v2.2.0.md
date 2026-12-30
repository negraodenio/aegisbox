# AegisBox Europe v2.2.0 + KB v1.1.1 — Relatório de Validação Pré-Produção

**Data:** 2026-12-30  
**Âmbito:** Validação pré-produção completa antes de testes em VM Debian 13 Minimal e piloto assistido.  
**Ambiente isolado de teste:** projeto Docker Compose `aegisbox-preprod-v220` (`%TEMP%\aegisbox-preprod-v220`, portas `18080`, `18443`, `127.0.0.1:13080`). As stacks existentes (`aegisbox-staging-21` e `ouvidoria-saas-postgres-1`) não foram alteradas.

## Veredito Executivo

**`READY FOR DEBIAN 13 VM TEST — WITH ACCEPTED PRE-HARDWARE LIMITATIONS`**

A execução pré-produção numa instalação completamente limpa detetou e permitiu corrigir **6 bugs críticos (P0)** de arranque limpo, idempotência de migrations e TLS interno no Caddy que impediriam o arranque ou o acesso na VM Debian 13. Após as correções, os 8 serviços da stack isolada subiram saudáveis sem atalhos manuais, todos os testes E2E HTTP (T1–T6) passaram via proxy Express/Caddy HTTPS, o bundle offline `aegisbox-vm-bundle-v2.2.0.tar.gz` foi reconstruído com todas as correções e SHA-256 verificado, e a KB v1.1.1 atingiu Recall@4 de 94,7% (com teste-armadilha da Lei 46/2018 revogada aprovado).

---

## 1. Matriz de Gates de Pré-Produção

| Gate | Âmbito | Estado | Evidência / Resultado Real |
|---|---|---|---|
| **Gate 1** | Backend `pytest` (38 ficheiros dentro de `aegisbox-talk-to-data:2.2.0`) | **PASS** | `332 passed, 5 skipped` na corrida completa + `14 passed` nos 3 ficheiros dependentes de layout de pastas (`test_phase7_rag_eval_and_grounding.py`, `test_phase8_charts_and_docs.py`, `test_phase9_1_update_manifest.py`) montados com a árvore esperada — **0 falhas reais**. |
| **Gate 2a** | Testes Node proxy (`test_phase5`, `test_phase6`) | **PASS** | `test_phase5_users_invites_recovery.cjs`: **8/8 PASS**. `test_phase6_offboarding_node.cjs`: **4/4 PASS**. |
| **Gate 2b** | Teste Node frontend Mermaid (`test_phase8_mermaid_xychart_render.cjs`) | **BLOCKED** | Falhou por dependência de desenvolvimento externa ausente nesta máquina (`_isolated_librechat_build\node_modules\jsdom`). Não existe `frontend/package.json` standalone no repo. |
| **Gate 3** | Integridade do bundle offline VM & política PT-only / zero cloud | **PASS** | `aegisbox-vm-bundle-v2.2.0.tar.gz` reconstruído (`5.81 GB`), SHA-256 verificado contra `.sha256`, zero referências ativas a Mistral, zero endpoints cloud (`openai.com`, `anthropic.com`, `openrouter`, `generativelanguage`), 6/6 scripts `.sh` com `CRLF=False` e `bash -n OK`. |
| **Gate 4a** | PostgreSQL migrations, RLS & papéis runtime (`aegisbox-preprod-v220`) | **PASS** | Runner `migrate.py` executado de forma idempotente (exit `0`). `aegisbox_knowledge`: 13/13 tabelas tenant `rls=t, forced=t`. `aegisbox_security`: 14/14 tabelas tenant `rls=t, forced=t`. Papéis `aegisbox_app`, `aegisbox_rag`, `aegisbox_scanner`: todos `rolsuper=f, rolbypassrls=f, rolinherit=f`. |
| **Gate 4b** | Arranque limpo dos 8 serviços (`--pull never --no-build`) | **PASS** | `mongodb`, `vectordb`, `ollama`, `rag_api`, `api`, `talk_data`, `caddy`: `running/healthy`. `scanner_worker`: `running/none`. |
| **Gate 4c** | E2E T1–T6 ao vivo via Caddy HTTPS (`https://127.0.0.1:18443`) | **PASS** | **T1–T6: 6/6 PASS** (detalhe na Secção 2). |
| **Gate 4d** | E2E T7 — inferência ao vivo `AMALIA-9B` + `bge-m3:567m` na stack isolada | **NOT TESTED** | Não foi carregado nenhum GGUF no volume Ollama isolado para proteger espaço livre em disco (`C:`) e RAM do Docker neste anfitrião. |
| **Gate 5** | KB PT/UE `v1.1.1` (`C:\Users\denio\Documents\Novo modelo`, commit `b1818a4`) | **PASS** | `test_fase9_v111_inbox.py`: **5/5 OK** (`2.644s`). `fase9_v111_teste_recuperacao.py`: `1.418` docs ativos / `11.309` chunks, **Recall@4 `18/19` (`94.7%`)**, subconjunto ingerido `17/18` (`94.4%`), precisão de citação `18/19` (`94.7%`), **Q20 armadilha (`Lei 46/2018` revogada) = PASS** (`DL 125/2025` em `#1`, p.7). |

---

## 2. Detalhe dos Testes E2E ao Vivo (Gate 4c)

Alvo: `https://127.0.0.1:18443` (Caddy TLS 1.3 interno → LibreChat Express proxy `/api/company-data` → `talk_data`).

| Teste | Verificação | Estado | Evidência Real |
|---|---|---|---|
| **T1** | `GET /health` + cabeçalhos de segurança | **PASS** | HTTP `200`, `Strict-Transport-Security: max-age=31536000; includeSubDomains`, `X-Frame-Options: DENY`, `X-Content-Type-Options: nosniff`, sem cabeçalho `Server`. Verificado também acesso SNI `localhost` (`200`) e IP literal `127.0.0.1` (`200`). |
| **T2** | 1.º utilizador auto-`ADMIN` + MFA/TOTP obrigatório + transparência do cofre | **PASS** | `GET /api/company-data/documents` devolveu `403` antes da ativação de MFA. Enroll (`/api/company-data/auth/mfa/enroll`) `200` → verify RFC 6238 (`/api/company-data/auth/mfa/verify`) `200` com `8` recovery codes → `documents` `200`, `auth/mfa/policy` `200` (`admin_mfa_required: true`), `vault/transparency` `200` (8 chaves). |
| **T3** | Templates PT/UE → gerar contrato (`use_ai=false`) → exportar `.docx` | **PASS** | `GET /api/company-data/documents/templates` `200` (`6` templates). `POST /api/company-data/documents/generate` (`contrato_prestacao_servicos_pt`) `200` (`3.802` caracteres). `POST /api/company-data/documents/export-docx` `200` (`39.891` bytes, cabeçalho OOXML `PK`). |
| **T4** | Upload corporativo sintético → validar → Raio-X | **PASS** | Upload multipart (`files`) `200` (`doc_id=48e50b80b97240259c165d1116b6e26b`). `POST /validate` `200` (**6 achados detetados**). `GET /xray` `200` (`14` campos estruturados). |
| **T5** | Isolamento do Cofre do Funcionário (A vs B vs ADMIN) | **PASS** | Utilizador A carregou documento `scope=personal` (`doc_id=93c5328931014bc7aea275a4bf371785`). `GET /content` devolveu **`404` para Utilizador B** e **`404` para ADMIN (com MFA verificado)**; documento ausente das listas `GET /documents` de ambos. |
| **T6** | Fecho do registo público (`ALLOW_REGISTRATION=false`) | **PASS** | Após recriar `api` com `ALLOW_REGISTRATION=false`, o registo do Utilizador C devolveu **`403` (`{'message': 'Registration is not allowed.'}`)**. |
| **T7** | Inferência ao vivo `AMALIA-9B` + `bge-m3:567m` na stack isolada | **NOT TESTED** | Não executado nesta stack isolada (sem GGUF copiado para o volume isolado). |

*Nota de segurança adicional confirmada ao vivo:* pedidos sem `Origin` autorizado ou sem `X-TTD-Client: library` foram recusados com `403` (`Origem ou cabeçalho de proteção CSRF não autorizado.`), e o rate limiter de registo/login do LibreChat (`429`) ativou-se corretamente após múltiplas tentativas sequenciais.

---

## 3. Bugs Críticos (P0) Encontrados e Corrigidos

| # | Bug Encontrado na Instalação Limpa | Ficheiro(s) Corrigido(s) | Correção Aplicada |
|---|---|---|---|
| **P0 #1** | Flag `--no-build` inválida em `docker compose run` (`unknown flag: --no-build`) interrompia o instalador offline. | `vm-bundle/scripts/install-vm-offline.sh` | Removido `--no-build` de `docker compose run` (a política `pull_policy: never` já impede pulls). |
| **P0 #2** | `rag_api` falhava ao resolver host `"db"` (`could not translate host name "db"`). | `compose.linux.yaml`, `vm-bundle/docker-compose.yml` | Adicionados `DB_HOST: vectordb` e `DB_PORT: "5432"` ao serviço `rag_api`. |
| **P0 #3** | `talk_data` falhava no arranque limpo porque `catalog.sqlite3` não era provisionado pelos instaladores. | `vm-bundle/scripts/install-vm-offline.sh`, `scripts/install-aegisbox-linux.sh` | Adicionada chamada idempotente `python -m talk_to_data.catalog_provisioning` após as migrations PostgreSQL. |
| **P0 #4** | `talk_data` falhava com `InsufficientPrivilege: permission denied for table schema_migrations` em `aegisbox_knowledge.schema_migrations`. | `backend/talk_to_data/aegisbox/migrate.py` | Concedido `SELECT` sobre `aegisbox_knowledge.schema_migrations` ao papel `aegisbox_app`. |
| **P0 #5** | Re-executar `migrate.py` após o `rag_api` arrancar falhava com `RuntimeError: O papel runtime aegisbox_rag já é proprietário de tabelas.` | `backend/talk_to_data/aegisbox/migrate.py` | `_create_role(..., allow_public_langchain_tables=...)`: mantém proibição total de propriedade para `aegisbox_app` e `aegisbox_scanner`, e permite apenas a `aegisbox_rag` deter `public.langchain_pg_collection` e `public.langchain_pg_embedding` (fail-closed para qualquer outra tabela). |
| **P0 #6** | Caddy 2.8.4 com `AEGISBOX_SITE_ADDRESS=:443` + `tls internal` recusava TODOS os handshakes TLS (`TLSV1_ALERT_INTERNAL_ERROR`) e clientes por IP literal (`127.0.0.1`, LAN IP) não enviam SNI. | `Caddyfile`, `Caddyfile.template`, `vm-bundle/.env.example`, `vm-bundle/scripts/install-vm-offline.sh`, `scripts/first-boot-setup.sh` | Snippet `(aegisbox_app)` partilhado por dois blocos explícitos (`{$AEGISBOX_SITE_ADDRESS:localhost}` + `{$AEGISBOX_LOCAL_ADDRESS:127.0.0.1}`) e `default_sni {$AEGISBOX_SITE_ADDRESS:localhost}` no bloco global. Testado ao vivo com HTTP `200` tanto em `https://127.0.0.1:18443/health` como em `https://localhost:18443/health`. |

---

## 4. Artefacto Bundle Offline Reconstruído

- **Ficheiro:** `C:\Users\denio\Documents\Denio\Box\dist-vm-bundle\aegisbox-vm-bundle-v2.2.0.tar.gz`
- **Tamanho:** `5.81 GB` (inclui `aegisbox-images-v2.2.0.tar.gz` de `5.42 GB` com as imagens `aegisbox-talk-to-data:2.2.0` e `aegisbox-migrations:2.2.0` reconstruídas, mais os 5 pacotes `.deb` oficiais do Docker Engine para Debian 13 `trixie/amd64`)
- **SHA-256:** `5a1da30d49c32cc594550c763386fcbeca60037a09cdee7a4d755c55ae212823` (validado contra `.sha256`)
- **Scripts shell:** `CRLF=False` e `bash -n OK` nos 6 ficheiros (`download-models.sh`, `import-models-offline.sh`, `install-vm-offline.sh`, `smoke-test-vm.sh`, `install-aegisbox-linux.sh`, `first-boot-setup.sh`).

---

## 5. Limpeza e Integridade do Ambiente

- Stack `aegisbox-preprod-v220` parada com `docker compose -p aegisbox-preprod-v220 stop` (sem `-v`, sem `prune`).
- Ficheiros temporários `%TEMP%\aegisbox-preprod-v220\.env` e `%TEMP%\aegisbox-preprod-v220\e2e_test.py` removidos.
- Confirmados intactos e ativos: os 8 contentores `aegisbox-staging-21-*` e `ouvidoria-saas-postgres-1`.
- Espaço livre final em `C:`: `12.88 GB`.

---

## 6. Por Provar em VM Debian 13 / Hardware Físico

1. **Instalação offline completa dentro de VM Debian 13 Minimal** (20–24 GB RAM, 6–8 vCPU) e execução de `scripts/smoke-test-vm.sh`.
2. **Benchmark real do `AMALIA-9B` (`Q5_K_M` vs `Q4_K_M`) e `bge-m3:567m`**: latência p50/p95, tok/s, RAM máxima, com CPU-only na VM e com offload iGPU Vulkan/ROCm no mini-PC físico.
3. **Teste de rede offline real** (corte de internet após provisionamento e verificação de egress bloqueado por firewall no anfitrião).
4. **Teste de corte de energia / reboot automático** (`systemd` + `Restore on AC Power Loss` na BIOS/UEFI).
5. **Drill completo de backup e restore cifrado** num sistema limpo.
6. **Teste frontend `test_phase8_mermaid_xychart_render.cjs`** num ambiente com `jsdom` instalado.
