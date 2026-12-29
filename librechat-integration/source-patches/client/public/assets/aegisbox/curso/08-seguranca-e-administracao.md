# Segurança, Permissões, Appliance Linux & Admin

O AegisBox foi desenhado para ambientes empresariais exigentes onde a facilidade de utilização dos colaboradores convive com isolamento rigoroso por organização.

---

## Matriz de Permissões (`USER` vs. `ADMIN`)

Todos os colaboradores têm autonomia total nas ferramentas de produtividade; apenas a governação global pertence ao administrador:

| Funcionalidade | Utilizador (`USER`) | Administrador (`ADMIN`) |
|---|---|---|
| Chat soberano, `amalia-9b`, Prompts & Marcadores | Permitido | Permitido |
| `Meus Documentos`, Raio-X, Validar Compliance & Parecer `.DOCX` | Permitido | Permitido |
| Estúdio Documental (criar, editar, comparar & exportar `.DOCX`) | Permitido | Permitido |
| Carregar / remover ficheiros na **`Base Corporativa`** | Bloqueado | **Exclusivo** |
| Gerir **`Utilizadores & Acessos`**, perfis globais e pausa de ingestão | Bloqueado | **Exclusivo** |

> **Primeiro acesso:** O primeiro utilizador criado na instalação assume o papel de administrador inicial e pode promover outros administradores em **Utilizadores & Acessos**.

---

## Isolamento Multi-Tenant e Auditoria Verificável

- **PostgreSQL Row Level Security (`ENABLE` + `FORCE RLS`)**: todas as tabelas multi-tenant exigem contexto transacional (`SET LOCAL app.current_tenant_id`); sem tenant válido, a base falha de forma fechada (*fail-closed*).
- **Cache de embeddings e ficheiros isolados**: a deduplicação e a cache consideram sempre `tenant_id + content_hash + model_id`, impedindo qualquer fuga entre organizações.
- **Cadeia de auditoria SHA-256 por tenant**: cada operação relevante fica encadeada cronologicamente para verificação de integridade.

---

## Operação na Appliance Linux (On-Premise)

Para instalações definitivas em servidor ou Micro-PC Debian/Linux, a edição de produção inclui endurecimento pronto para cliente:

1. **Fecho controlado do registo (`close-registration.sh`)**: após criar o primeiro administrador no `first-boot-setup.sh`, fecha o registo aberto por HTTP e persiste o estado contra reinícios.
2. **Caddy HTTPS integrado (`compose.linux.yaml`)**: proxy reverso automático com TLS pronto para rede interna sem configuração manual complexa.
3. **Recuperação automática (`systemd` + BIOS)**: `aegisbox.service`, `aegisbox-watchdog.timer` e `aegisbox-backup.timer` garantem monitorização e reinício dos serviços, devendo a BIOS ser configurada com **`Restore on AC Power Loss → Power On`**.
4. **Dimensionamento & Offload iGPU**: **`32 GB DDR5 dual-channel`** é o padrão (`amalia-9b Q5_K_M`), **`64 GB`** é o tier Pro (`Q8_0`) e `16 GB` fica para hardware limitado (`Q4_K_M`). Use `compose.igpu.yaml` (Vulkan/ROCm) e confirme com `ollama ps` que não está `100% CPU`.

---

## Checklist Final do Administrador

- Confirmou o fecho do registo público (`ALLOW_REGISTRATION=false`) após criar a equipa inicial.
- Validou na secção **Soberania Digital / Segurança** que zero provedores cloud externos estão ativos.
- Definiu o perfil de ingestão adequado à RAM real do equipamento (`Economy` / `Balanced` / `Performance`).
- Confirmou a rotina de cópia de segurança e a opção de arranque automático após falha elétrica.
