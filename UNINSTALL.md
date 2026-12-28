# Desinstalação Segura da AegisBox Europe Linux Edition

## Parar o serviço sem apagar dados (Reversível)
```bash
sudo systemctl stop aegisbox.service aegisbox-watchdog.timer aegisbox-backup.timer aegisbox-security-scan.timer
docker compose -p aegisbox -f /opt/aegisbox/linux-edition/compose.linux.yaml stop
```

## Remover apenas contentores e redes (preservando todos os volumes de dados)
```bash
docker compose -p aegisbox -f /opt/aegisbox/linux-edition/compose.linux.yaml down
```

## Eliminação definitiva de dados (APENAS após confirmação explícita de backup externo)
1. Verifique os backups e checksums SHA-256 fora do servidor (`/var/backups/aegisbox`).
2. Remova explicitamente apenas os volumes do projeto `aegisbox` listados por:
   `docker volume ls --filter "label=com.docker.compose.project=aegisbox"`
3. **Nunca** execute `docker system prune` ou `docker volume prune` caso existam outros projetos no mesmo host.
