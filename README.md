# AegisBox Europe — Linux Micro-PC Edition (Debian 12 Server Minimal)

## 1. Distribuição Selecionada: Debian 12 ("Bookworm") Minimal x86_64
- **Porque Debian 12 em vez de Ubuntu Server:**
  - Zero daemon `snapd` em segundo plano (poupa ~100–250 MB de RAM valiosa em Micro-PCs de 16 GB).
  - Atualizações de segurança previsíveis (`unattended-upgrades`), ciclo LTS estável e alinhamento direto com as imagens base Docker de `talk_data` / `scanner_worker` (`python:3.12-slim-bookworm`).
  - Repositório oficial Docker Engine + Compose v2 sem camadas intermédias.

## 2. Perfis Disponíveis (`profiles/`)
- [`entry-16gb.env`](file:///c:/Users/denio/Documents/Denio/Box/linux-edition/profiles/entry-16gb.env) — Entry (16 GB RAM): Core AI + RAG + Control Center + scans sequenciais on-demand (`Wazuh`/`Suricata`/`Zeek` desativados).
- [`mid-32gb.env`](file:///c:/Users/denio/Documents/Denio/Box/linux-edition/profiles/mid-32gb.env) — Mid (32 GB RAM, recomendado): Core stack + modelos 7B/8B + scans agendados + AI Security + Compliance.
- [`enterprise-64gb.env`](file:///c:/Users/denio/Documents/Denio/Box/linux-edition/profiles/enterprise-64gb.env) — Enterprise (64 GB+ RAM): Modelos maiores + workers adicionais + perfis opcionais de sensores de rede (`compose.sensors.yaml`).

## 3. Segurança Operacional & Ciclo de Registo Inicial
- Nenhum contentor da aplicação monta `/var/run/docker.sock`.
- `api` escuta apenas em `127.0.0.1:3080` e na rede interna `aegisbox_edge`, servido automaticamente pelo contentor **Caddy** (`caddy:2.8.4-alpine`, ~20–40 MB RAM) incluído em `compose.linux.yaml` com redirecionamento HTTP→HTTPS e TLS 1.3 (CA interna persistente no volume `caddy_data`).
- Para clientes na LAN, defina `AEGISBOX_SITE_ADDRESS` (ex.: `aegisbox.escritorio.pt` ou `:443`), `DOMAIN_CLIENT`, `DOMAIN_SERVER` e, se houver alias extra, `TTD_ALLOWED_ORIGINS` em `.env`. Para confiar na CA interna sem avisos no browser dos postos do escritório, exporte o certificado raiz com:
  `docker compose -p aegisbox -f compose.linux.yaml cp caddy:/data/caddy/pki/authorities/local/root.crt ./aegisbox-lan-ca.crt`
- Scripts em `scripts/` nunca substituem `.env` ou dados existentes sem confirmação explícita.
- **Bootstrap e Fecho de Registo (obrigatório):**
  1. `scripts/first-boot-setup.sh` gera `.env` com `ENDPOINTS=custom`, `ALLOW_SHARED_LINKS=false` e `ALLOW_REGISTRATION=true` apenas no primeiro arranque.
  2. Crie imediatamente a conta `ADMIN` inicial no LibreChat e valide que funciona.
  3. Execute `scripts/close-registration.sh` para gravar `ALLOW_REGISTRATION=false`, recriar apenas o contentor `api`, validar `registrationEnabled: false` via HTTP (`/api/config`) e registar auditoria em `.registration-audit.log`.
  4. Reinícios normais (`docker compose restart api` / `systemctl restart aegisbox.service`) preservam `ALLOW_REGISTRATION=false`.
  5. **Recuperação Administrativa:** caso necessite registar um novo utilizador após o fecho, execute `scripts/reopen-registration.sh --confirm --reason "<motivo>"`, crie a conta autorizada e volte a executar imediatamente `scripts/close-registration.sh`.

## 4. Modelos Soberanos PT/UE (AMALIA-9B-0626-DPO padrão + Mistral)
O **`amalia-9b` (`AMALIA-9B-0626-DPO`, Apache 2.0 · pt-PT nativo)** é o LLM padrão em todos os perfis (`entry-16gb`, `mid-32gb`, `enterprise-64gb`) para raciocínio jurídico e documental em português europeu, mantendo `Mistral` / `Ministral` e `bge-m3:567m` disponíveis em simultâneo.
Para descarregar e configurar automaticamente `amalia-9b`, `Mistral` e `bge-m3:567m` no contentor `ollama`:
- `./scripts/install-eu-models.sh --profile=mid-32gb`
- Opções adicionais: `--skip-amalia` (se pretender apenas Mistral), `--quant=Q4_K_M|Q8_0` (`Q4_K_M` padrão em 16 GB/32 GB; `Q8_0` padrão em `enterprise-64gb`) e `--with-teuken`.

## 5. Ingestão em Lote da Base Legal PT/UE (`AegisBox_Knowledge_Base_Completa`)
A pasta curada com os 1 430 PDFs PT/UE fica fora do `.zip` e deve ser montada em modo só de leitura (`:ro`):
1. **Simulação segura (`dry-run`):**
   `./scripts/ingest-legal-kb.sh /caminho/AegisBox_Knowledge_Base_Completa --pack=core_pt_eu --dry-run`
2. **Ingestão real (pacote jurídico/conformidade ou todos os 25 setores):**
   - Pacote principal PT/UE: `./scripts/ingest-legal-kb.sh /caminho/AegisBox_Knowledge_Base_Completa --pack=core_pt_eu`
   - Biblioteca integral (25 setores + minutas): `./scripts/ingest-legal-kb.sh /caminho/AegisBox_Knowledge_Base_Completa --pack=all`

## 6. Arranque Automático, Queda de Energia e Auto-Recuperação (Systemd + Watchdog)
O instalador `scripts/install-aegisbox-linux.sh` configura e ativa automaticamente 3 camadas de resiliência para que o AegisBox volte a subir sozinho após reinícios ou cortes elétricos:
1. **BIOS/UEFI e UPS (nível físico):** configure na BIOS/UEFI da máquina **`Restore on AC Power Loss → Power On`** (ou equivalente *AC Back / Auto Power On*) para o equipamento ligar sozinho quando a eletricidade voltar; em servidores críticos recomenda-se UPS com encerramento limpo.
2. **Docker + Systemd (`docker.service` + `aegisbox.service`):** ambos ativados no arranque (`systemctl enable`). No boot, `scripts/boot-aegisbox.sh` aguarda até 60 s pelo Docker Engine, executa `docker compose up -d --no-build --wait` com até 3 tentativas (absorvendo replay WAL/journal de PostgreSQL/MongoDB pós-queda de energia) e valida todos os serviços; além disso, os 8 contentores core têm `restart: unless-stopped`.
3. **Watchdog periódico (`aegisbox-watchdog.timer`):** verifica a cada 5 minutos (`scripts/watchdog-aegisbox.sh`) se todos os 8 serviços (`mongodb`, `vectordb`, `ollama`, `rag_api`, `api`, `talk_data`, `scanner_worker`, `caddy`) estão ativos/saudáveis e recupera automaticamente qualquer serviço degradado (respeitando paragens manuais com `systemctl stop aegisbox.service`).
