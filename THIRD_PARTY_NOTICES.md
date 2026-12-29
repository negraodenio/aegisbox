# Third-Party Notices & License Inventory — AegisBox Europe (Edição PT)

Este ficheiro resume os componentes de terceiros integrados ou descarregados durante a instalação da AegisBox Europe (edição PT). Confirme sempre as licenças upstream antes de redistribuição comercial ou revenda em appliance.

| Componente | Licença Declarada | Forma de Integração | Notas de Conformidade / Ação |
|---|---|---|---|
| **LibreChat v0.8.9** | MIT License | Imagem oficial pinada por digest + patches locais | Aviso preservado em `librechat-integration/LICENSE-LibreChat.txt`. |
| **Mermaid (`mermaid@11.17.2`)** | MIT License | Empacotado offline no frontend LibreChat | Renderiza localmente blocos `xychart-beta` para gráficos de barras (sanitizado via DOMPurify). |
| **PostgreSQL 15 + pgvector 0.8.0** | PostgreSQL License | Contentor oficial `pgvector/pgvector` | Uso comercial permitido. |
| **Ollama** | MIT License | Contentor oficial `ollama/ollama` | `OLLAMA_NO_CLOUD=1` ativo; sem chamadas cloud. |
| **Caddy 2.8** | Apache License 2.0 | Contentor `caddy:2.8.4-alpine` | Proxy HTTPS/TLS 1.3 com CA interna persistente. |
| **MongoDB 8.0** | **SSPL v1** | Contentor oficial `mongo:8.0.20` | **Rever juridicamente** antes de revenda em appliance físico/embalado; considerar parecer jurídico ou alternativa caso redistribuído a terceiros. |
| **Syft / Grype / Trivy / Gitleaks** | Apache 2.0 / MIT | Instalados no build de `Dockerfile.scanner` | Ferramentas executadas localmente no `scanner_worker`. |
| **BGE-M3 (`bge-m3:567m`)** | MIT License | `ollama pull bge-m3:567m` | Embeddings locais 1024d. |
| **AMALIA-9B (`AMALIA-9B-0626-DPO`)** | Apache License 2.0 (modelo base) | GGUF via `hf.co/duarteocarmo/AMALIA-9B-0626-DPO-GGUF` | **Modelo principal da edição PT.** Em modo `--production`, `install-eu-models.sh` falha se `AMALIA_GGUF_SHA256` não estiver definido, e arquiva licença Apache 2.0 + hash em `.models-provenance.json`. |
| **EuroLLM-1.7B** *(opcional, atrás de flag)* | Apache License 2.0 | Instalado apenas com flag explícita | Não instalado por omissão; uso condicionado ao benchmark. |
| **Mistral / Ministral** *(não incluído na edição PT)* | Apache License 2.0 | Reservado para futura edição França (`AEGISBOX_EDITION=fr`) | Removido dos defaults, perfis, instalador e UI da edição portuguesa. |
| **FastAPI, httpx, PyJWT, pypdf, python-docx, openpyxl, cryptography** | MIT / BSD / Apache 2.0 | `backend/requirements.txt` | Dependências Python runtime padrão. |
