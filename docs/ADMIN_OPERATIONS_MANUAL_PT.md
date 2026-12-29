# AegisBox Europe — Manual de Operações e Administração (PT-PT)

Versão: **v2.1.4 (Pilot-Ready)** · Plataforma alvo: **Debian 12 ("Bookworm") Minimal x86_64**

---

## 1. Instalação, Rede e Certificado CA Interna (Caddy HTTPS)

1. Execute `sudo ./scripts/install-aegisbox-linux.sh` para instalar/validar Docker Engine, `systemd` (`aegisbox.service`, `aegisbox-watchdog.timer`, `aegisbox-backup.timer`) e permissões.
2. Em `.env`, defina `AEGISBOX_SITE_ADDRESS` (ex.: `aegisbox.escritorio.pt` ou `:443`), `DOMAIN_CLIENT` e `DOMAIN_SERVER`.
3. Para eliminar avisos TLS nos browsers dos postos internos, exporte e instale a CA raiz local:
   ```bash
   docker compose -p aegisbox -f compose.linux.yaml cp caddy:/data/caddy/pki/authorities/local/root.crt ./aegisbox-lan-ca.crt
   ```

---

## 2. Autenticação, Registo Fechado e 2FA (TOTP)

- **Bootstrap obrigatório:** crie o 1.º utilizador logo após `first-boot-setup.sh` e feche imediatamente o registo com `./scripts/close-registration.sh`.
- **Reabertura auditada:** se precisar criar outra conta por registo direto, use `./scripts/reopen-registration.sh --confirm --reason "Motivo"` e feche de seguida com `./scripts/close-registration.sh`.
- **2FA / TOTP nativo:** o LibreChat v0.8.9 inclui suporte nativo a autenticação de dois fatores (`/api/auth/2fa/*` — ativável por cada utilizador em **Definições → Segurança**). Recomenda-se ativação obrigatória em contas `ADMIN` de escritórios e PMEs reguladas.
- **SSO / OIDC:** mantenha desativado em modo 100% offline; caso o cliente utilize um IdP interno (ex.: Keycloak/Authentik na LAN), configure exclusivamente após validação de segurança e política de rede.

---

## 3. Backups Cifrados (AES-256) e Rotação Automática

Crie um ficheiro de chave protegido fora do repositório (ex.: `/etc/aegisbox/backup.key`, `chmod 0400`) e execute:
```bash
export AEGISBOX_BACKUP_PASSPHRASE_FILE=/etc/aegisbox/backup.key
./scripts/backup-aegisbox.sh /var/backups/aegisbox --encrypt --keep=7
```
- Os 7 snapshots mais recentes são mantidos automaticamente (ajustável via `BACKUP_KEEP_COUNT`).
- **Restauro testado:**
```bash
export AEGISBOX_BACKUP_PASSPHRASE_FILE=/etc/aegisbox/backup.key
./scripts/restore-aegisbox.sh /var/backups/aegisbox/<STAMP>.tar.gz.enc --confirm
```
- Recomenda-se cifragem de disco completa (`LUKS`) no anfitrião Debian 12 e cópia periódica dos ficheiros `.tar.gz.enc` para NAS/armazenamento externo do cliente.

---

## 4. Política Offline & Firewall de Egress

A rede de dados (`aegisbox_data`: PostgreSQL, MongoDB, Ollama, `rag_api`, `scanner_worker`) já corre com `internal: true`.
Após concluir o download das imagens e modelos, bloqueie também o egress externo da rede `aegisbox_edge`:
```bash
sudo ./scripts/configure-offline-firewall.sh --apply
./scripts/verify-offline-mode.sh
```
Para reverter temporariamente durante uma janela de manutenção/atualização:
```bash
sudo ./scripts/configure-offline-firewall.sh --undo
```

---

## 5. Proveniência dos Modelos e Atualizações

- `scripts/install-eu-models.sh` grava `.models-provenance.json` com o repositório exato do Hugging Face, quantização e digest local.
- Para fixar a integridade do GGUF do AMALIA-9B, defina `AMALIA_GGUF_SHA256=<digest>` antes de executar o script.
- Antes de qualquer atualização (`./scripts/update-aegisbox.sh`), valide um backup cifrado recente.

---

## 6. Diagnóstico Rápido (Troubleshooting)

| Sintoma | Comando / Ação |
|---|---|
| Contentor não saudável | `docker compose -p aegisbox -f compose.linux.yaml ps` e `logs --tail=80 <svc>` |
| Erro TLS no browser | Instalar `aegisbox-lan-ca.crt` no repositório de certificados do SO |
| Upload acima do limite | Verificar `TTD_MAX_FILE_MB` no perfil `.env` (padrão 10/25/50 MB) |
| Respostas lentas em CPU | Confirmar perfil `mid_32gb` (RAM livre sem swap) ou selecionar `ministral-3:3b` para triagem rápida |
| Queda de energia | Confirmar BIOS `Restore on AC Power Loss -> Power On` + estado de `systemctl status aegisbox.service` |
| Checklist final de piloto | `./scripts/pilot-readiness-verify.sh` |
