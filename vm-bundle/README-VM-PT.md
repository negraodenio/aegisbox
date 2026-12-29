# AegisBox Europe v2.2.0 — Bundle Offline para VM Debian 13 Minimal (Edição PT)

Guia passo a passo em português europeu para instalar e testar a **stack completa da AegisBox v2.2.0** (LibreChat, backend FastAPI Talk to Data, PostgreSQL/pgvector, MongoDB, Ollama, RAG API, scanner worker, migrations e Caddy HTTPS) dentro de uma VM **Debian 13 Minimal x86_64**, **sem internet durante a instalação**.

- **Edição:** `AEGISBOX_EDITION=pt` — **exclusivamente AMALIA-9B (Apache 2.0)**, sem Mistral/Ministral.
- **Perfil:** `mid_32gb` afinado para VM de **20–24 GB RAM / 6–8 vCPU** (o Windows 11 do notebook fica com 8–12 GB).
- **Segurança:** zero passwords fracas por omissão (segredos gerados com `openssl rand -hex`), `AEGISBOX_ENFORCE_ADMIN_MFA=true`, rede `aegisbox_data` isolada (`internal: true`), verificação obrigatória `SHA256SUMS.txt` no instalador, **nada exposto à internet**.

---

## 1. Limites honestos da VM (ler antes de testar)

- **Sem passthrough de iGPU:** dentro da VM o Ollama corre **100% em CPU** (`OLLAMA_VULKAN=0`).
- **Inferência mais lenta que no mini-PC:** a largura de banda de memória virtualizada e a ausência de offload iGPU fazem o `AMALIA-9B` gerar menos tokens/segundo do que num mini-PC físico de 32 GB dual-channel com iGPU.
- **Os números obtidos na VM validam instalação, fluxos, isolamento e segurança — NÃO são números de benchmark de produto.**
- Se a VM tiver pouca folga de memória ou quiseres respostas mais rápidas, usa **`AMALIA-9B Q4_K_M` (`5,58 GB`)** em vez de `Q5_K_M` (`6,52 GB`).

---

## 2. O que está dentro do bundle (e o que vai à parte)

### Incluído em `aegisbox-vm-bundle-v2.2.0.tar.gz`
- `images/aegisbox-images-v2.2.0.tar.gz` — **8 imagens Docker** exportadas via `docker save | gzip` (cobrindo os 9 serviços; `talk_data` e `migrations` partilham a mesma imagem com tags próprias).
- `debs/` — **5 pacotes `.deb` oficiais do Docker Engine para Debian 13 (Trixie, amd64)** verificados contra o índice oficial `Packages` da Docker.
- `docker-compose.yml` — stack completa offline (`pull_policy: never`, sem `build:`, sem `@sha256:` nos campos `image:`).
- `.env.example` — perfil 32 GB afinado para VM 20–24 GB RAM (placeholders `__AUTO_GERADO_PELO_INSTALADOR__`).
- `librechat.yaml`, `Caddyfile`, `licenses/AMALIA-9B-APACHE-2.0.txt`.
- `MANIFEST-v2.2.0.json` e `SHA256SUMS.txt` (SHA-256 de todos os ficheiros).
- `scripts/install-vm-offline.sh`, `download-models.sh`, `import-models-offline.sh`, `smoke-test-vm.sh`.
- `VM-SETUP-HYPERV-VMWARE-VBOX-PT.md` — criação da VM em Hyper-V, VMware Player e VirtualBox.

### Modelos LLM (à parte, com retoma e verificação SHA-256 obrigatória)

Por causa do espaço em disco e do tamanho total dos pesos (`~13 GB`), os modelos ficam fora do tarball core e são obtidos com `scripts/download-models.sh`:

| Modelo | Ficheiro | Tamanho | SHA-256 oficial (Hugging Face LFS) |
|---|---|---:|---|
| **AMALIA-9B (default 32 GB)** | `AMALIA-9B-0626-DPO-Q5_K_M.gguf` | 6,52 GB | `6a31fb0b1f631da4df693405d07f9f3c3244485d8c7961fe006f5c7acc5db308` |
| **AMALIA-9B (leve VM)** | `AMALIA-9B-0626-DPO-Q4_K_M.gguf` | 5,58 GB | `86b8e576153638b3bb638dd1e774f64750226deab6f86ddc4307e95c0236bcad` |
| **Embeddings RAG** | `bge-m3:567m` (Ollama) | ~1,20 GB | Puxado via `ollama pull bge-m3:567m` |

---

## 3. Como transferir deste PC para o outro notebook

1. Copia os **2 ficheiros** de `C:\Users\denio\Documents\Denio\Box\dist-vm-bundle\` para uma **pen USB formatada em exFAT ou NTFS** (nunca FAT32 — limite de 4 GB!):
   - `aegisbox-vm-bundle-v2.2.0.tar.gz`
   - `aegisbox-vm-bundle-v2.2.0.tar.gz.sha256`
2. No **outro notebook Windows 11**, verifica a integridade antes de extrair/copiar para a VM (PowerShell):
   ```powershell
   Get-FileHash .\aegisbox-vm-bundle-v2.2.0.tar.gz -Algorithm SHA256
   Get-Content .\aegisbox-vm-bundle-v2.2.0.tar.gz.sha256
   ```
   Os dois hashes têm de ser **exatamente iguais**.
3. _(Opcional, poupa download dentro da VM)_ Se tiveres internet rápida no outro notebook, podes descarregar previamente `AMALIA-9B-0626-DPO-Q5_K_M.gguf` (ou `Q4_K_M`) para a mesma pen USB e copiá-lo depois para `aegisbox-vm-bundle-v2.2.0/models/`.

---

## 4. Criar a VM no outro notebook

Segue o guia completo incluído no bundle: **`VM-SETUP-HYPERV-VMWARE-VBOX-PT.md`**.
Resumo dos valores exatos:
- **Sistema:** Debian 13 Minimal `x86_64` (sem desktop; apenas utilitários padrão + servidor SSH).
- **RAM:** **20–24 GB** (no Hyper-V **desligar Memória Dinâmica**).
- **CPU:** **6–8 vCPU**.
- **Disco:** **100 GB dinâmico** em SSD NVMe.
- **Rede:** **Bridged** (ou NAT com port-forward `8443 → 443`).
- **Snapshot #1:** imediatamente após instalar o Debian 13 limpo (`debian13-limpo`).

---

## 5. Instalar a AegisBox offline dentro da VM

1. Copia `aegisbox-vm-bundle-v2.2.0.tar.gz` e `.sha256` para `/opt/` na VM (por `scp`, pasta partilhada ou pen USB):
   ```bash
   # Exemplo a partir do PowerShell do outro notebook (substitui <IP_VM> e <USER>):
   scp aegisbox-vm-bundle-v2.2.0.tar.gz aegisbox-vm-bundle-v2.2.0.tar.gz.sha256 <USER>@<IP_VM>:/tmp/
   ```
2. Dentro da VM (via SSH ou consola):
   ```bash
   cd /tmp
   sha256sum -c aegisbox-vm-bundle-v2.2.0.tar.gz.sha256
   sudo tar -xzf aegisbox-vm-bundle-v2.2.0.tar.gz -C /opt
   cd /opt/aegisbox-vm-bundle-v2.2.0
   sudo bash scripts/install-vm-offline.sh
   ```
   O instalador é **idempotente**: valida `SHA256SUMS.txt`, instala o Docker offline a partir de `debs/`, carrega as 8 imagens via `docker load`, gera `.env` com segredos únicos (`chmod 600`), corre as migrations PostgreSQL/pgvector e sobe os 8 serviços com healthchecks.
3. **Sem internet na instalação:** confirma que nenhum passo executou `docker pull`.
4. **Snapshot #2:** assim que todos os serviços estiverem `healthy`, tira o snapshot **`aegisbox-v2.2.0-saudavel`** antes de testes destrutivos.

---

## 6. Carregar os modelos (`AMALIA-9B` + `bge-m3:567m`)

- **Opção A — Download com retoma + verificação SHA-256 (com rede temporária na VM):**
  ```bash
  cd /opt/aegisbox-vm-bundle-v2.2.0
  sudo bash scripts/download-models.sh --quant=Q5_K_M --pull-bgem3 --import
  # Alternativa mais leve para a VM:
  sudo bash scripts/download-models.sh --quant=Q4_K_M --pull-bgem3 --import
  ```
- **Opção B — Totalmente offline (GGUF já copiado para `./models/`):**
  ```bash
  cd /opt/aegisbox-vm-bundle-v2.2.0
  sudo bash scripts/import-models-offline.sh --quant=Q5_K_M
  ```
  _(Para 100% offline dos embeddings `bge-m3:567m`, exporta uma vez o volume `ollama_data` de uma máquina onde `bge-m3:567m` já tenha sido descarregado.)_

---

## 7. Primeiro acesso, Admin e fecho do registo

1. No browser do Windows, abre **`https://<IP_VM>`** (aceita o aviso do certificado HTTPS interno do Caddy).
2. Cria a **1.ª conta** — ela torna-se automaticamente **`ADMIN`**.
3. Ativa o **MFA/TOTP** obrigatório nas definições de segurança.
4. Fecha imediatamente o registo público:
   ```bash
   cd /opt/aegisbox-vm-bundle-v2.2.0
   sudo sed -i 's/^ALLOW_REGISTRATION=true/ALLOW_REGISTRATION=false/' .env
   sudo docker compose -p aegisbox up -d api
   ```

---

## 8. Smoke test pós-instalação (6 itens PASS/FAIL)

```bash
cd /opt/aegisbox-vm-bundle-v2.2.0
sudo ADMIN_EMAIL="admin@tuaempresa.pt" ADMIN_PASSWORD="tua-password" \
  SMOKE_AUTO_REGISTER=true \
  bash scripts/smoke-test-vm.sh
```
_(Se já tiveres fechado `ALLOW_REGISTRATION=false`, passa `USER_A_EMAIL`, `USER_A_PASSWORD`, `USER_B_EMAIL`, `USER_B_PASSWORD` em vez de `SMOKE_AUTO_REGISTER=true`.)_

Verifica os 6 itens:
1. Serviços UP & Healthy (8/8 + HTTPS Caddy `/health`).
2. Login Admin (JWT válido + `/api/documents`).
3. Talk to Data + documento de exemplo + citação `[1]`.
4. Geração de documento (template PT/UE + export `.docx` OOXML válido).
5. Gráfico de barras renderizado (SVG determinístico / tabela recuperada).
6. Cofre do funcionário (utilizador A isola de B e de ADMIN — HTTP `403/404`).

---

## 9. Segurança rápida na VM (não expor à internet)

Se quiseres reforçar com UFW (opcional, se tiveres `ufw` instalado):
```bash
sudo ufw default deny incoming
sudo ufw allow from 192.168.0.0/16 to any port 22,80,443 proto tcp
sudo ufw enable
```
_(Ajusta a sub-rede `192.168.0.0/16` à tua LAN, ex.: `10.0.0.0/8` ou `172.16.0.0/12`.)_
