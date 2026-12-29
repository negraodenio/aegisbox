# Third-Party Notices & License Inventory — AegisBox Europe v2.1.4

Este ficheiro resume os componentes de terceiros integrados ou descarregados durante a instalação da AegisBox Europe. Confirme sempre as licenças upstream antes de redistribuição comercial ou revenda em appliance.

| Componente | Licença Declarada | Forma de Integração | Notas de Conformidade / Ação |
|---|---|---|---|
| **LibreChat v0.8.9** | MIT License | Imagem oficial pinada por digest + patches locais | Aviso preservado em `librechat-integration/LICENSE-LibreChat.txt`. |
| **PostgreSQL 15 + pgvector 0.8.0** | PostgreSQL License | Contentor oficial `pgvector/pgvector` | Uso comercial permitido. |
| **Ollama** | MIT License | Contentor oficial `ollama/ollama` | `OLLAMA_NO_CLOUD=1` ativo; sem chamadas cloud. |
| **Caddy 2.8** | Apache License 2.0 | Contentor `caddy:2.8.4-alpine` | Proxy HTTPS/TLS 1.3 com CA interna persistente. |
| **MongoDB 8.0** | **SSPL v1** | Contentor oficial `mongo:8.0.20` | **Rever juridicamente** antes de revenda em appliance físico/embalado; considerar parecer jurídico ou alternativa caso redistribuído a terceiros. |
| **Syft / Grype / Trivy / Gitleaks** | Apache 2.0 / MIT | Instalados no build de `Dockerfile.scanner` | Ferramentas executadas localmente no `scanner_worker`. |
| **BGE-M3 (`bge-m3:567m`)** | MIT License | `ollama pull bge-m3:567m` | Embeddings locais 1024d. |
| **Mistral / Ministral (`ministral-3:3b`, `mistral:7b`)** | Apache License 2.0 | `ollama pull` local | Uso comercial permitido. |
| **AMALIA-9B (`AMALIA-9B-0626-DPO`)** | Apache License 2.0 (modelo base) | GGUF via `hf.co/duarteocarmo/AMALIA-9B-0626-DPO-GGUF` | **Proveniência:** repositório de quantização de terceiros no Hugging Face. Verificar hash (`AMALIA_GGUF_SHA256`) e arquivar licença antes de entrega comercial. |
| **Teuken-7B Commercial v0.4** *(opcional)* | Apache License 2.0 | `--with-teuken` apenas | Variante `v0.6` (`CC-BY-NC-4.0`) explicitamente bloqueada no instalador. |
| **FastAPI, httpx, PyJWT, pypdf, python-docx, openpyxl, cryptography** | MIT / BSD / Apache 2.0 | `backend/requirements.txt` | Dependências Python runtime padrão. |
