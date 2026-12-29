# AegisBox Europe (edição PT) — Sovereign AI Appliance (Debian 12/13 Minimal)

Plataforma de **IA privada nos documentos da empresa**, em **português europeu (PT-PT)**, **sem faturas por token**, com **citações rastreáveis**, **auditoria encadeada por hash** e **execução 100% local após provisionamento**.

> **Filosofia do núcleo:** determinístico primeiro, modelo depois, humano decide. Citações sempre. Recusa honesta em vez de invenção. Disclaimer jurídico visível. Zero egress e zero tokens pagos após provisionamento.

---

## 1. Matriz de Capacidades Reais (Fases 1–8)

| Capacidade | Estado | Notas (apenas claims provados) |
|---|---|---|
| **Edição PT AMALIA-only** *(Fase 1)* | Testado (automatizado) | `AMALIA-9B` `Q5_K_M` default em 32 GB (`Q4_K_M` 16 GB, `Q8_0` 64 GB), `bge-m3:567m` embeddings; `EuroLLM-1.7B` apenas atrás de flag. `AEGISBOX_EDITION=pt|fr|es|de|pl` isola modelos (Mistral reservado à futura edição `fr`). `install-eu-models.sh --production` exige `AMALIA_GGUF_SHA256` e arquiva licença Apache 2.0 + `.models-provenance.json`. |
| **Refinamento IA validado na criação de docs** *(Fase 2)* | Testado (automatizado) | Refinamento por secção (`num_ctx=16384` em 32/64 GB, `8192` em 16 GB) validado via `validate_refined_draft()` usando regras `doc_intel`. Se falhar cláusula obrigatória, prazo, foro, valor ou citar lei revogada, mantém o rascunho determinístico e devolve a saída IA apenas como proposta com diff e motivo. |
| **Templates sem decisões escondidas** *(Fase 3)* | Testado (automatizado) | Vigência, pré-aviso, limite de responsabilidade, foro e valores emitem `[PREENCHER: ...]` quando omitidos e bloqueiam exportação `final` (HTTP 400). Excertos de referência passam a anexo separável fora do texto de assinatura. Cláusulas de framework versionadas (`v2.1.0`, `2026-12-29`). |
| **Fechar o ciclo analisar → corrigir** *(Fase 4)* | Testado (automatizado) | `POST /api/documents/{id}/apply-corrections` aplica apenas achados com decisão humana `ACCEPTED`, cria nova versão `vN+1` (preservando `vN`), audita quem aceitou/aplicou/quando e gera redline OOXML real (`<w:ins>`/`<w:del>`/`<w:trackRevisions/>`). |
| **Grupos/departamentos, MFA ADMIN, convites e utilização agregada** *(Fase 5)* | Testado (automatizado) | ACL por grupo aplicada antes do retrieval no RAG e na biblioteca. MFA/TOTP (RFC 6238) **obrigatório** para `ADMIN` (`AEGISBOX_ENFORCE_ADMIN_MFA=true`, não desligável via API). Convites e recuperação autónoma por códigos. Relatório de utilização apenas agregado (nunca conteúdo nem perguntas individuais). |
| **Cofre pessoal + memória da empresa (MVP)** *(Fase 6)* | Testado (automatizado) | Cofre pessoal inacessível a outros utilizadores **e ao ADMIN** (tentativas auditadas). Depósito na memória corporativa com pré-visualização, scanner local de dados pessoais (NIF/NISS/IBAN/CC/etc.), escolha de grupo e confirmação explícita. Ecrã de transparência + offboarding guiado (suspender/revogar → exportar ZIP → apagar ambos os índices + tombstones → certificado PDF). |
| **RAG: bloqueio de grounding grave + avaliação** *(Fase 7)* | Testado (fixtures / mock) | Valores monetários ou diplomas legais ausentes nos trechos são **bloqueados** em `ask()` e `ask_stream()`; avisos leves (citação `[N]` inválida, troca NIS2/DORA, código técnico) mantêm-se como aviso. Harness dourado para 50–100 perguntas (`benchmarks/rag_golden_eval/`) e harness `AMALIA-9B` 100q (`benchmarks/aegisbox_llm_001/run_amalia_hardware_benchmark.py`). |
| **Gráficos de barras Mermaid (`xychart-beta`)** *(Fase 8)* | Testado (`mermaid@11.17.2` + React/Jest) | Apenas barras, apenas a partir de tabela recuperada única e inequívoca, fonte citada, alternativa acessível em tabela; o modelo nunca gera números nem código. Comprovado com o motor real `mermaid@11.17.2` + DOMPurify e pipeline React `MarkdownBlocks`/`Mermaid` (não verificado em Chrome ao vivo neste ambiente). |
| **Grafo de conhecimento (visualização + ACL)** | Testado (automatizado) | Pré-filtragem ACL fail-closed por grupo/âmbito (cofre pessoal bloqueado mesmo para `ADMIN`) em `control_center.py` e em todos os endpoints `/api/knowledge/*`, mais filtros visuais por **Grupo/Departamento** e **Documento** em `KnowledgeGraphSection.tsx`. |
| **Atualizações assinadas (manifesto Ed25519 + SHA-256)** *(Fase 9.1)* | Testado (automatizado) | `update_manifest.py` + `sign-update-package.py`: verificação Ed25519 + SHA-256 obrigatória em online e USB, canais `stable`/`beta`, tipos separados (`stack`/`models`/`content`/`key_rotation`), recusa de adulteração/canal errado/downgrade e rotação de chave assinada pela chave antiga. |
| **Aplicação, snapshot, healthchecks e rollback automático** *(Fase 9.2)* | Testado (automatizado / simulado) | `update_manager.py` + `apply-signed-update.sh`: snapshot pré-atualização, 4 healthchecks obrigatórios (`api_ok`, `login_ok`, `rag_smoke_ok`, `backups_intact`), rollback automático e aviso ao admin em falha simulada. |
| **UX Admin de Atualizações e importação USB** *(Fase 9.3)* | Testado (automatizado) | Aba **Atualizações** no Centro de Controlo com canal `stable`/`beta`, changelog PT-PT, agendamento/janela, aprovação manual, histórico/rollbacks e importação `.zip` por USB (com proteção contra traversal/symlink/zip-bomb). |
| **Diagnóstico sem conteúdo + sessão temporária consentida** *(Fase 9.4)* | Testado (automatizado) | `support.py` + aba **Suporte & Diagnóstico**: diagnóstico pré-visualizável com redação/classificação sem documentos, conversas, perguntas ou nomes de ficheiros (provado por teste com marcador); sessão temporária com código SHA-256, faixa visível ativa, corte imediato e auditoria completa. |
| **Alertas opt-in + relatório mensal local** *(Fase 9.5)* | Testado (automatizado) | `alerts_and_reports.py`: alertas de saúde desativados por omissão (`enabled: false`, opt-in auditado) com 5 regras apenas de metadados (`backup_failed`, `disk_high`, `cert_expiring`, `update_pending_stale`, `healthcheck_failed`); relatório mensal de 1 página gerado localmente (JSON/Markdown/PDF). |
| **Painel de frota local (lado do operador)** *(Fase 9.6)* | Testado (automatizado) | `fleet-manager/fleet_registry.py` (stdlib Python, fora de `compose.linux.yaml`): regista clientes/caixas/versões/planos a partir de relatórios/diagnósticos JSON enviados voluntariamente, rejeita chaves de conteúdo/segredos e exporta HTML estático offline (sem SaaS nem ligação permanente). |
| **Calendário mensal + controlos admin + relatório Dia 1** *(Fase 9.7)* | Testado (automatizado) | Dia 25 entrada em `beta`, Dia 30 (ou último dia de Fev) promoção a `stable`, janela `02:00–05:00`, máx. 3 tentativas em noite seguinte antes de ficar pendente para aprovação manual; controlos `defer`, `pin`/`unpin` e desligar automáticas com aviso de risco auditado; timer `systemd` Dia 1 (`aegisbox-monthly-report.timer`). |
| **Rede outbound-only (pull HTTPS + WireGuard efémero)** *(Fase 9.8)* | Testado (automatizado / mock) | `update_pull.py` verifica assinatura Ed25519 **antes** de descarregar qualquer artefacto (0 downloads em assinatura inválida, graceful `vps_unreachable`, modo offline/USB se vazio). `support_tunnel.py` + `support-rendezvous-tunnel.sh` usam WireGuard X25519 efémero sem `ListenPort`, `AllowedIPs` estritamente `/32`, destruição da chave privada no fecho/expiração, sem IP fixo no cliente e sem Tailscale/cloud de terceiros. |
| **Kit operacional do VPS UE (`ops-vps/`)** *(Fase 9.9)* | Testado (automatizado) | `ops-vps/` (fora da caixa do cliente): `Caddyfile.vps`, `harden-vps.sh`, `rendezvous-wg-server.sh`, cerimónia Ed25519 com passphrase (`key-ceremony.py`), pipeline obrigatório `beta → stable` com retenção (`publish-release.py`) e monitor do VPS sem dados de clientes (`vps-monitor.py`). |
| **OCR para PDF digitalizado** | Não incluído | PDFs sem texto extraível são recusados com mensagem explícita. |

---

## 2. Por provar em hardware físico

Estes itens **ainda não foram executados** em hardware físico e **não** devem ser comunicados como validados em produção:

- Instalação completa em mini-PC físico **Debian 12/13 Minimal (32 GB dual-channel / 64 GB Pro, sem LUKS)** — Debian 13 ("Trixie") recomendado em hardware recente pela stack Mesa/Vulkan mais atual.
- Benchmark completo de 100 perguntas `AMALIA-9B` (**`NOT_RUN_ON_HARDWARE`**): comparação real `Q4_K_M` vs `Q5_K_M`, `tok/s`, latência `p50`/`p95`, RAM máxima e offload iGPU (`ollama ps` ≠ `100% CPU`). Os valores `RAG_TOP_K` e `OLLAMA_NUM_CTX` dos perfis permanecem conservadores até haver medição real.
- Execução de `run_golden_eval.py --mode live` com as **50–100 perguntas reais** do cliente.
- Teste real de **corte elétrico / perda de rede** e arranque automático via `systemd`.
- **Restore cifrado AES-256** completo em disco real (incluindo verificação da janela de backups do Cofre até à chave por utilizador na V2).
- Verificação visual em **Chrome ao vivo** dos gráficos `xychart-beta` (nesta máquina o remote debugging do Chrome não estava ativo).
- **Cerimónia offline de chave privada Ed25519** em máquina dedicada do operador e gravação do keyring público de produção na imagem da caixa.
- **Importação real por pen USB física** e execução ao vivo de `scripts/apply-signed-update.sh` em Debian 12/13 com `docker pull` de imagens por digest e **rollback real de contentores** (atualmente provado apenas via testes automatizados com runner simulado).
- **Sensores térmicos reais** (`/sys/class/thermal`) e deteção em produção de **expiração real de certificados TLS** no alerta `cert_expiring`.
- **VPS real na UE** (`updates.aegisbox.pt` / `suporte.aegisbox.pt`) com Let's Encrypt ativo, **túnel WireGuard real através de NAT** (sem portas abertas no cliente) e execução real do timer `aegisbox-update-pull.timer` + `aegisbox-monthly-report.timer` em Debian 12/13.

---

## 3. Perfis de Hardware (`profiles/`)

- [`profiles/entry-16gb.env`](profiles/entry-16gb.env) — **16 GB RAM**: `AMALIA_QUANT=Q4_K_M`, `RAG_CONTEXT_CHARS=2400`, `RAG_TOP_K=4`, `OLLAMA_NUM_CTX=4096`.
- [`profiles/mid-32gb.env`](profiles/mid-32gb.env) — **32 GB RAM (standard)**: `AMALIA_QUANT=Q5_K_M`, `RAG_CONTEXT_CHARS=5500`, `RAG_TOP_K=6`, `OLLAMA_NUM_CTX=4096`.
- [`profiles/enterprise-64gb.env`](profiles/enterprise-64gb.env) — **64 GB+ RAM (tier Pro)**: `AMALIA_QUANT=Q8_0`, `RAG_CONTEXT_CHARS=9000`, `RAG_TOP_K=8`, `OLLAMA_NUM_CTX=8192`.

---

## 4. Instalação Rápida em Debian 12/13 Minimal (sem LUKS, com Firewall Offline)

1. *(Debian 13 Minimal)* Instale `iptables` antes de ativar o firewall offline:
   - `sudo apt-get install -y iptables`
2. Copie a pasta do pacote para o servidor Debian 12/13 e execute:
   - `sudo ./scripts/install-aegisbox-linux.sh` *(configura Docker, `systemd`, watchdog, backups e pré-carrega `debian:bookworm-slim` para backups offline)*
   - `./scripts/first-boot-setup.sh` *(gera `.env` com `ENDPOINTS=custom`, `AEGISBOX_EDITION=pt`, `AEGISBOX_ENFORCE_ADMIN_MFA=true` e `ALLOW_REGISTRATION=true` temporário)*
3. Crie imediatamente a conta `ADMIN` inicial no navegador, ative o 2FA/TOTP e feche o registo público:
   - `./scripts/close-registration.sh`
4. Instale os modelos locais (em produção, defina `AMALIA_GGUF_SHA256` antes):
   - `AMALIA_GGUF_SHA256=<digest> ./scripts/install-eu-models.sh --profile=mid-32gb --production`
5. *(Opcional — iGPU Vulkan/ROCm)* Ative `compose.igpu.yaml` e confirme com `docker exec aegisbox-ollama ollama ps` que o modelo não ficou `100% CPU`.
6. *(Recomendado em clientes offline)* Bloqueie egress externo da rede `aegisbox_edge` com persistência automática via `aegisbox-firewall.service`:
   - `sudo ./scripts/configure-offline-firewall.sh --apply`
   - `./scripts/verify-offline-mode.sh`
7. Consulte o manual completo de operações em [`docs/ADMIN_OPERATIONS_MANUAL_PT.md`](docs/ADMIN_OPERATIONS_MANUAL_PT.md).

---

## 5. Licenciamento

- Código próprio: ver [`LICENSE`](LICENSE).
- Componentes de terceiros (LibreChat MIT, PostgreSQL License, Ollama MIT, Caddy Apache 2.0, MongoDB SSPL v1, `mermaid@11.17.2` MIT, modelos Apache 2.0): ver [`THIRD_PARTY_NOTICES.md`](THIRD_PARTY_NOTICES.md).
