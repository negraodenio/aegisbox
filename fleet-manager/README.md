# AegisBox Fleet Manager (Local — Lado do Operador)

Ferramenta **100% local**, executada exclusivamente na máquina do operador (Denio), **fora da caixa de qualquer cliente**.

## Garantias de Soberania
- **Sem ligação permanente** às caixas dos clientes.
- **Sem SaaS** nem base de dados na cloud.
- **Sem conteúdo do cliente**: rejeita automaticamente (fail-closed) qualquer JSON com chaves proibidas (`documents`, `messages`, `conversations`, `questions`, `filenames`, `file_content`, `content`, `raw_text`, `chunks`, `embeddings`, `temporary_code`, `private_key`).
- Apenas **Python stdlib** (`sqlite3`, `json`, `html`, `argparse`, `hashlib`).
- **Não** está incluído nem montado em `compose.linux.yaml`.

## Utilização Rápida

```bash
# Registar uma caixa de cliente
python fleet_registry.py --db frota.sqlite3 register \
  --box-id abx-0123456789ab \
  --client-name "Escritório Silva & Associados" \
  --plan standard

# Importar relatório mensal JSON enviado voluntariamente pelo cliente
python fleet_registry.py --db frota.sqlite3 import aegisbox-relatorio-2026-12.json \
  --client-name "Escritório Silva & Associados" --plan pro

# Importar pacote de diagnóstico sem conteúdo JSON enviado pelo cliente
python fleet_registry.py --db frota.sqlite3 import aegisbox-diagnostico-sem-conteudo.json \
  --box-id abx-0123456789ab

# Resumo da frota
python fleet_registry.py --db frota.sqlite3 summary

# Exportar painel HTML estático 100% offline (zero recursos externos)
python fleet_registry.py --db frota.sqlite3 export-html --output painel_frota.html
```

> **Nota:** nunca comite ficheiros `*.sqlite3` com dados reais de clientes nem relatórios enviados por clientes no repositório Git.
