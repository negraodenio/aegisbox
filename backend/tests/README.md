# Testes do backend e da ponte nativa

Executar a partir de `talk-to-data-integrado/backend`, com as dependências Python de desenvolvimento já instaladas:

```bash
PYTHONPATH=. python3 -m pytest -q tests
node --test --test-reporter=spec tests/test_company_data_proxy.cjs
```

Os testes foram executados com Python 3.12 e Node 24.22.3 no sandbox. A ponte não requer Express para estes testes. Os resultados exatos, incluindo o frontend e os scripts de instalação, estão em `../../VALIDATION.md`.

`test_backend.py` conserva os contratos anteriores e ativa autenticação de compatibilidade apenas nas fixtures que a testam. A configuração de produção não ativa outro login. `test_native_backend.py` verifica validação de bearer em cada pedido através de `/api/user`, tokens inválidos/revogados, falhas da autoridade, mudança imediata de permissões, download por leitores, recusa de mutações, precedência de bearer inválido sobre cookies antigos, origem/CSRF, pesquisa obrigatória, referências nativas e recuperação persistente de originais/fila. LibreChat, RAG API e Ollama usam `httpx.MockTransport`; SQLite, ficheiros, multipart, a aplicação e transições da fila são reais.

Os testes de gráficos usam pequenas tabelas fictícias apenas como fixtures de regressão, nunca como resultados empresariais reais. Verificam a presença literal dos valores recuperados, formatos numéricos seguros, limites, identificação da fonte e recusa de dados insuficientes ou ambíguos. Não validam a qualidade da seleção documental com dados reais.

`test_company_data_proxy.cjs` usa servidores HTTP locais reais para backend de teste e ponte. Verifica preservação binária de multipart/download, isolamento de headers/credenciais, allowlist de rotas/métodos/IDs, origem/CSRF, limites declarados e chunked, timeouts, interrupções e erros seguros. Um teste transmite 106 MiB para confirmar o teto de 105 MiB; o stub descarta os bytes em vez de os guardar em memória. Outro verifica que uma montagem errada, depois de consumir o corpo, falha de forma segura. Os pedidos e a limpeza dos servidores têm deadlines finitos.

A ponte deve ser montada antes dos parsers JSON, URL-encoded e multipart:

```js
app.use('/api/company-data', require('./company-data-proxy.cjs')());
```

O backend não serve HTML, assets, uma página de login independente ou outro chat. As fontes apontam para `http://localhost:3080/company-documents?document=<ID-32-hex>`. Os tokens não aparecem nas ligações; o download usa a API nativa autenticada.

Estes testes não executam imagens LibreChat/MongoDB/RAG/Ollama, Docker Desktop, Windows ou uma sessão end-to-end de browser. Essas verificações reais permanecem necessárias no aparelho.
