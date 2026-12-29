# Guia de Criação da VM Debian 13 Minimal — AegisBox v2.2.0

Valores exatos e ecrãs críticos para **Hyper-V**, **VMware Workstation Player** e **VirtualBox** num notebook Windows 11 com **32 GB de RAM**.

## 1. Especificações exatas da VM (comuns aos 3 hipervisores)

| Parâmetro | Valor recomendado | Justificação |
|---|---|---|
| **ISO Guest** | **Debian 13 Minimal (`amd64` netinst)**, **sem desktop** | Menor consumo de RAM/CPU; mais fiel ao servidor real. |
| **RAM** | **20–24 GB** _(Windows fica com 8–12 GB)_ | Suficiente para a stack (`~8 GB`) + `AMALIA-9B Q5_K_M` + `bge-m3` em CPU. |
| **CPU** | **6–8 vCPU** | Boa margem para Ollama em CPU sem travar o Windows. |
| **Disco** | **100 GB dinâmico** em SSD NVMe | Imagens (`~19 GB`) + volumes + modelos (`~8–14 GB`) + folga. |
| **Rede** | **Bridged** (preferencial) ou **NAT + port-forward** | Bridged dá IP próprio na LAN; acesso direto em `https://<IP_VM>`. |
| **Snapshots** | **2 obrigatórios** (`debian13-limpo` e `aegisbox-v2.2.0-saudavel`) | Permite repetir testes limpos sem reinstalar tudo. |

### Instalação do Debian 13 Minimal (ecrãs críticos)
1. Arranque pela ISO `debian-13.*-amd64-netinst.iso` → **Install** (não Graphical Install necessário).
2. **Particionamento:** `Guiado - utilizar o disco inteiro` → `Todos os ficheiros numa partição`.
3. **Seleção de software (`tasksel`) — ECRÃ CRÍTICO:**
   - **DESMARCAR** `Debian desktop environment`, `GNOME`, `Xfce`, etc.
   - **MARCAR** apenas: `SSH server` e `standard system utilities`.
4. Após reiniciar, confirma rede e instala utilitários mínimos (com internet temporária, antes do teste offline):
   ```bash
   sudo apt update && sudo apt install -y curl openssl ca-certificates iptables
   ```
5. **Tira o Snapshot #1 (`debian13-limpo`)** agora!

---

## 2. Hyper-V (Windows 11 Pro / Enterprise)

> Pré-requisito: ativar `Hyper-V` em *Ativar ou desativar funcionalidades do Windows* e reiniciar.

1. **Criar Switch Virtual Externo (Bridged):**
   - *Gestor de Hyper-V → Gestor de Comutador Virtual → Novo comutador de rede virtual → **Externo*** → selecionar a placa Wi-Fi ou Ethernet ativa → nomear `AegisBox-LAN`.
2. **Nova Máquina Virtual:**
   - **Geração:** **Geração 2** (UEFI).
   - **Memória — ECRÃ CRÍTICO:** `20480 MB` (20 GB) ou `24576 MB` (24 GB) e **DESMARCAR "Utilizar Memória Dinâmica"** (o Ollama precisa de RAM reservada estável).
   - **Rede:** escolher `AegisBox-LAN`.
   - **Disco rígido virtual:** `100 GB` dinâmico (`.vhdx`), gravado no SSD NVMe.
   - **Opções de instalação:** apontar para a ISO Debian 13 `netinst`.
3. **Ajustes obrigatórios antes de arrancar (*Definições da VM*):**
   - **Segurança → Arranque Seguro (Secure Boot):** selecionar modelo **Microsoft UEFI Certificate Authority** (senão o Debian pode não arrancar).
   - **Processador:** **6 ou 8 processadores virtuais**.
   - **Pontos de Controlo:** manter `Padrão` (permite tirar os snapshots #1 e #2).
4. **Descobrir o IP da VM:**
   ```bash
   hostname -I
   ```
   Acede pelo browser do Windows em **`https://<IP_VM>`**.

---

## 3. VMware Workstation Player (Windows 11)

1. **Create a New Virtual Machine** → *Installer disc image file (iso)* → selecionar Debian 13 `amd64-netinst.iso`.
2. **Guest OS:** `Linux` → `Debian 12/13 64-bit`.
3. **Disk Capacity:** `100 GB`, escolher **Store virtual disk as a single file** ou *split into multiple files* (dinâmico, só ocupa o usado no NVMe).
4. **Customize Hardware — ECRÃS CRÍTICOS:**
   - **Memory:** `20480 MB` ou `24576 MB`.
   - **Processors:** `6` ou `8` cores (ativar *Virtualize Intel VT-x/EPT or AMD-V/RVI* apenas se necessário; não obrigatório).
   - **Network Adapter:** **Bridged** *(Connected directly to the physical network)*. Se estiveres num Wi-Fi empresarial que bloqueie Bridged, usa **NAT** (ver secção 5).
5. **Snapshots:** *Nota:* no VMware Workstation Player gratuito não há gestor gráfico de snapshots; se precisares de rollback instantâneo, faz cópia da pasta da VM com ela desligada (`debian13-limpo`) ou usa **Hyper-V / VirtualBox**.

---

## 4. Oracle VirtualBox

1. **Nova VM:**
   - Tipo: `Linux`, Versão: `Debian (64-bit)`.
   - ISO: Debian 13 `amd64-netinst.iso`.
   - **Desmarcar** *Skip Unattended Installation* apenas se quiseres instalação guiada manual (recomendado: **marcar** para controlar o `tasksel` sem desktop).
2. **Hardware — ECRÃS CRÍTICOS:**
   - **Memória Base:** `20480 MB` ou `24576 MB`.
   - **Processadores:** `6` ou `8` CPUs.
   - **Disco Virtual:** `100 GB` VDI alocado dinamicamente (no SSD NVMe).
3. **Rede:**
   - *Definições → Rede → Placa 1 → Ligado a:* **Placa em Ponte (Bridged Adapter)** → selecionar a placa física ativa.
4. **Snapshots:**
   - Botão *Snapshots → Tirar* após instalar o Debian (`debian13-limpo`) e novamente após a stack saudável (`aegisbox-v2.2.0-saudavel`).

---

## 5. Alternativa NAT (quando Bridged não funciona em Wi-Fi corporativo)

Se usares **NAT**, o IP da VM fica isolado do host; configura **encaminhamento de portas (port-forward)**:
- `Host 127.0.0.1:8443 → Guest <IP_VM>:443` (HTTPS AegisBox)
- `Host 127.0.0.1:2222 → Guest <IP_VM>:22` (SSH)

Descobrir o IP interno da VM:
```bash
ip -4 a show scope global
# ou
hostname -I
```
Acesso pelo Windows:
- SSH: `ssh -p 2222 <USER>@127.0.0.1`
- Browser: **`https://127.0.0.1:8443`**
- No `.env` da VM, ajusta `DOMAIN_CLIENT=https://127.0.0.1:8443` e `DOMAIN_SERVER=https://127.0.0.1:8443`, depois corre `sudo docker compose -p aegisbox up -d api`.

---

## 6. Limites honestos da VM

- **Sem GPU/iGPU passthrough:** inferência 100% CPU (mais lenta que mini-PC físico 32 GB com iGPU).
- **Objetivo da VM:** provar instalação offline, saúde da stack, fluxos funcionais, geração `.docx`, gráficos e isolamento do cofre — **não** medir performance final de venda.
