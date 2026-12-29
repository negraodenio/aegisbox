# AegisBox Europe (Edição PT) — Manual de Operações e Administração (PT-PT)

Plataforma alvo: **Debian 12/13 Minimal x86_64** *(sem LUKS — arranque automático após corte elétrico + backups cifrados AES-256)* · Edição padrão: **`AEGISBOX_EDITION=pt` (AMALIA-only)**

---

## 1. Instalação, Rede e Certificado CA Interna (Caddy HTTPS)

1. No **Debian 13 ("Trixie") Minimal**, instale `iptables` (necessário para a chain `DOCKER-USER` do firewall offline):
   ```bash
   sudo apt-get install -y iptables
   ```
2. Execute `sudo ./scripts/install-aegisbox-linux.sh` para validar Docker Engine, pré-carregar `debian:bookworm-slim` (backups offline), instalar os units `systemd` (`aegisbox.service`, `aegisbox-firewall.service`, `aegisbox-watchdog.timer`, `aegisbox-backup.timer`) e configurar permissões.
3. Em `.env`, defina `AEGISBOX_SITE_ADDRESS` (ex.: `aegisbox.escritorio.pt` ou `:443`), `DOMAIN_CLIENT` e `DOMAIN_SERVER`.
4. Para eliminar avisos TLS nos browsers dos postos internos, exporte e instale a CA raiz local:
   ```bash
   docker compose -p aegisbox -f compose.linux.yaml cp caddy:/data/caddy/pki/authorities/local/root.crt ./aegisbox-lan-ca.crt
   ```
5. O `Caddyfile` não impõe CSP que bloqueie imagens `blob:` geradas pelo renderizador Mermaid local (`mermaid@11.17.2`) para gráficos de barras.

---

## 2. Autenticação, MFA/TOTP Obrigatório, Convites e Grupos

- **Bootstrap obrigatório:** crie o 1.º utilizador logo após `first-boot-setup.sh` e feche imediatamente o registo com `./scripts/close-registration.sh`.
- **Reabertura auditada:** se precisar criar outra conta por registo direto, use `./scripts/reopen-registration.sh --confirm --reason "Motivo"` e feche de seguida com `./scripts/close-registration.sh`.
- **MFA/TOTP obrigatório para ADMIN:** os perfis e o `compose.linux.yaml` definem `AEGISBOX_ENFORCE_ADMIN_MFA=true`. A política `admin_mfa_required` não pode ser desligada via API (`PATCH /api/auth/mfa/policy` devolve HTTP 400). A exigência para utilizadores comuns (`users_mfa_required`) é configurável no Centro de Controlo.
- **Convites e recuperação autónoma:** o administrador gera convites em **Utilizadores & Acessos → Contas & Convites** (sem expor palavras-passe). Os utilizadores dispõem de códigos de recuperação e fluxo autónomo de reposição.
- **Grupos/departamentos e ACL:** crie departamentos em **Utilizadores & Acessos → Grupos & ACL**. A permissão de acesso é aplicada **antes** do retrieval no RAG e na biblioteca documental.
- **Relatório de utilização agregado:** a aba **Utilização Agregada** apresenta apenas totais por grupo e período — nunca conteúdo, nomes de ficheiros nem perguntas individuais.

---

## 3. Cofre Pessoal, Depósito na Memória Corporativa e Offboarding

- **Cofre pessoal:** documentos no âmbito `personal` pertencem exclusivamente ao titular; outros utilizadores e **inclusivamente contas `ADMIN`** são bloqueados (com evento `vault_access_denied` registado na auditoria sem revelar nome ou conteúdo).
- **Depósito na memória corporativa:** ação explícita do titular através de **Depositar na memória**, com pré-visualização, scanner local de dados pessoais (NIF, NISS, IBAN, CC/BI/Passaporte, contactos, datas de nascimento, moradas PT), escolha do grupo de destino e confirmação explícita.
- **Offboarding guiado** (**Utilizadores & Acessos**):
  1. **Suspender conta** e revogar sessões imediatamente.
  2. **Exportar cofre em ZIP** (documentos + conversas em formatos abertos).
  3. **Apagar cofre** nos dois índices (`pgvector` + ingestão adaptativa/grafo) e registar `vault_erasure_tombstones`.
  4. **Emitir certificado PDF de apagamento** (hash, data e responsável). A memória corporativa depositada permanece intacta com autoria histórica.
- **Limitação documentada (backups):** os tombstones evitam o regresso de dados apagados ao restaurar backups dentro da janela de retenção; contudo, até à introdução de encriptação por chave individual de utilizador na V2, o ficheiro cifrado de backup ainda contém os bytes históricos enquanto não expirar da rotação.

---

## 4. Modelos Locais (AMALIA-only), iGPU e Proveniência

- A edição PT instala exclusivamente **`AMALIA-9B`** (`Q5_K_M` default em 32 GB, `Q4_K_M` em 16 GB, `Q8_0` em 64 GB) e **`bge-m3:567m`** (embeddings). `EuroLLM-1.7B` é opcional apenas atrás de flag explícita.
- Em modo produção, defina `AMALIA_GGUF_SHA256=<digest>` antes de executar o instalador (falha se ausente):
  ```bash
  AMALIA_GGUF_SHA256=<digest> ./scripts/install-eu-models.sh --profile=mid-32gb --production
  ```
- O script arquiva a licença Apache 2.0, o hash verificado e `.models-provenance.json`.
- **Aceleração iGPU (Vulkan/ROCm):** use `compose.igpu.yaml` e confirme com `docker exec aegisbox-ollama ollama ps` que o modelo não está `100% CPU`.

---

## 5. Medição e Benchmarks Reais (RAG e AMALIA-9B)

- **Avaliação dourada RAG (50–100 perguntas reais):**
  ```bash
  python3 benchmarks/rag_golden_eval/run_golden_eval.py --mode fixtures
  python3 benchmarks/rag_golden_eval/run_golden_eval.py --mode live --dataset benchmarks/rag_golden_eval/real_dataset_100q.json --api-url http://127.0.0.1:8000 --service-key "$TTD_SERVICE_KEY" --top-k 6
  ```
- **Benchmark de hardware AMALIA-9B (100 perguntas, Q4 vs Q5, iGPU vs CPU):**
  ```bash
  python3 benchmarks/aegisbox_llm_001/run_amalia_hardware_benchmark.py --ollama-url http://127.0.0.1:11434 --q4-model amalia-9b:q4_k_m --q5-model amalia-9b:q5_k_m --num-ctx 4096
  ```
- **Não** aumente `RAG_TOP_K` nem `OLLAMA_NUM_CTX` nos perfis `mid-32gb.env` / `enterprise-64gb.env` antes de registar latência `p95` e RAM máxima reais (`APPROVED_FOR_INCREASE`).

---

## 6. Backups Cifrados (AES-256) e Política Offline

Crie um ficheiro de chave protegido fora do repositório (ex.: `/etc/aegisbox/backup.key`, `chmod 0400`) e execute:
```bash
export AEGISBOX_BACKUP_PASSPHRASE_FILE=/etc/aegisbox/backup.key
./scripts/backup-aegisbox.sh /var/backups/aegisbox --encrypt --keep=7
```
Restauro:
```bash
export AEGISBOX_BACKUP_PASSPHRASE_FILE=/etc/aegisbox/backup.key
./scripts/restore-aegisbox.sh /var/backups/aegisbox/<STAMP>.tar.gz.enc --confirm
```
Firewall de egress offline pós-provisionamento (persistido automaticamente após reboot via `aegisbox-firewall.service`; requer `iptables` e pré-pull de `debian:bookworm-slim`):
```bash
sudo ./scripts/configure-offline-firewall.sh --apply
./scripts/verify-offline-mode.sh
```
Para reverter temporariamente durante uma janela de manutenção:
```bash
sudo ./scripts/configure-offline-firewall.sh --undo
```

---

## 7. Diagnóstico Rápido (Troubleshooting)

| Sintoma | Comando / Ação |
|---|---|
| Contentor não saudável | `docker compose -p aegisbox -f compose.linux.yaml ps` e `logs --tail=80 <svc>` |
| Erro TLS no browser | Instalar `aegisbox-lan-ca.crt` no repositório de certificados do SO |
| Upload acima do limite | Verificar `TTD_MAX_FILE_MB` no perfil `.env` (padrão 10/25/50 MB) |
| Modelo a correr `100% CPU` | Confirmar `compose.igpu.yaml` e `docker exec aegisbox-ollama ollama ps` |
| Respostas bloqueadas por grounding | Comportamento esperado quando o modelo refere valor monetário ou diploma legal ausente nos trechos recuperados |
| Queda de energia | Confirmar BIOS `Restore on AC Power Loss -> Power On` + estado de `systemctl status aegisbox.service` |
| Checklist final de piloto | `./scripts/pilot-readiness-verify.sh` |

---

## 8. Atualizações Assinadas, Suporte Consentido, Alertas Opt-in e Relatório Mensal (Fase 9)

Princípio inegociável: **o cliente puxa, o fornecedor nunca empurra às escondidas**. Sem telemetria por omissão, sem VPN permanente e sem conteúdo do cliente a sair da caixa.

### 8.1 Atualizações Assinadas (Online e Pen USB)
- **Assinatura (máquina do operador):** `python3 scripts/sign-update-package.py` gera manifestos JSON assinados com **Ed25519** + SHA-256 de cada artefacto (a chave privada nunca entra no repositório nem sai da máquina do operador).
- **Tipos independentes:** `stack`, `models`, `content` (cláusulas/templates) e `key_rotation` (rotação de chave assinada pela chave antiga ativa).
- **Canais:** `stable` (por omissão) e `beta` (pilotos voluntários).
- **Janela e aprovação:** no Centro de Controlo → **Atualizações**, o administrador escolhe o canal, lê o changelog em português simples, aprova manualmente ou agenda uma janela de manutenção (mesmo pacotes `security_critical` respeitam a decisão do cliente).
- **Importação offline (USB):** envie o pacote `.zip` assinado em **Atualizações**; o backend valida assinatura Ed25519, hashes SHA-256, proteção contra path traversal/symlinks/zip-bomb e executa exatamente o mesmo pipeline.
- **Aplicação e rollback (Linux):** `scripts/apply-signed-update.sh` cria snapshot prévio, aplica o pacote, corre os 4 healthchecks (`api_ok`, `login_ok`, `rag_smoke_ok`, `backups_intact`) e executa rollback automático em caso de falha. *(Ainda por provar com contentores/imagens reais em mini-PC físico Debian 12/13.)*

### 8.2 Diagnóstico sem Conteúdo e Sessão de Suporte Consentida
- Em **Centro de Controlo → Suporte & Diagnóstico**:
  - **Diagnóstico sem conteúdo:** gera pré-visualização JSON para revisão humana (versões, disco/RAM/CPU/temperatura se disponível, backups, atualizações, contagens e erros categóricos redigidos). Nunca inclui documentos, conversas, perguntas nem nomes de ficheiros.
  - **Sessão temporária consentida:** gera código curto (validade 15/30/60 min, armazenado apenas como hash SHA-256), mostra faixa de sessão ativa na UI, permite **corte imediato** e audita criação, acesso, expiração e corte.

### 8.3 Alertas Opt-in e Relatório Mensal Local
- **Alertas de saúde:** desativados por omissão (`enabled: false`). Qualquer alteração de opt-in/out ou limiar é auditada. Regras exclusivamente de metadados: `backup_failed`, `disk_high` (`>85%`), `cert_expiring` (`<=30 dias`), `update_pending_stale` (`>30 dias`) e `healthcheck_failed`.
- **Relatório mensal (1 página):** gerado localmente em **JSON**, **Markdown** ou **PDF** (uptime, backups, atualizações aplicadas, tamanho da memória corporativa, utilização agregada e incidentes). Enviar o relatório ao suporte é decisão exclusiva do cliente.

### 8.4 Painel Local de Frota (`fleet-manager/`)
- Ferramenta **fora da caixa do cliente** (não incluída em `compose.linux.yaml`), executada localmente pelo operador para importar apenas os JSONs de relatório mensal/diagnóstico enviados voluntariamente pelos clientes, rejeitando automaticamente chaves de conteúdo/segredos e exportando um painel HTML estático 100% offline.

### 8.5 Calendário Mensal, Controlos Admin e Rede Outbound-Only (Fases 9.7–9.9)
- **Calendário default:** Dia 25 (`beta`) · Dia 30 ou último dia de fevereiro (`stable`) · janela `02:00–05:00` · até 3 tentativas automáticas em noites seguintes antes de ficar pendente para aprovação manual · Dia 1 (`aegisbox-monthly-report.timer`) gera o relatório mensal local do mês anterior em JSON/MD/PDF.
- **Controlos do admin:** **Adiar**, **Fixar versão (pin)** por componente (`stack`/`models`/`content`) e **Desligar atualizações automáticas** (regista aviso explícito de que o administrador assume o risco de segurança). Atualizações `security_critical` respeitam janela/aprovação salvo cláusula contratual `emergency_window_contract`.
- **Pull outbound-only (`aegisbox-update-pull.timer`):** a caixa liga sempre para fora via HTTPS (`update_server_url`; vazio = modo offline/USB) e valida a assinatura Ed25519 **antes** de descarregar qualquer artefacto.
- **Rendezvous WireGuard efémero:** sem IP fixo, sem portas abertas na caixa do cliente (`ListenPort` proibido), `AllowedIPs` estritamente `/32`, chave privada X25519 única destruída no corte ou expiração, zero Tailscale/cloud de terceiros.
- **Infraestrutura mínima do operador (`ops-vps/`, fora da caixa):** VPS UE (2 vCPU / 4 GB / 40 GB), hardening SSH/UFW, cerimónia Ed25519 com passphrase (`key-ceremony.py`), pipeline obrigatório `beta → stable` com retenção (`publish-release.py`) e monitor de VPS sem dados de clientes (`vps-monitor.py`).
