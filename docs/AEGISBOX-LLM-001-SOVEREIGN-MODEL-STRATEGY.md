# AEGISBOX-LLM-001 — Sovereign Model Strategy

**ID:** AEGISBOX-LLM-001  
**Título:** Estratégia de Seleção, Validação Empírica e Licenciamento de Modelos Soberanos UE & Portugal  
**Estado:** `PROPOSED — PENDING 3-MODEL BENCHMARK & LICENSE VERIFICATION GATE`  
**Data:** 2026-12-14  
**Âmbito:** AegisBox Europe (`Talk to Data`, Chat Privado LibreChat, Document Intelligence, Perfis Linux 16 GB / 32 GB / 64 GB+)  
**Alteração arquitetural exigida:** Nenhuma (usa a abstração existente Ollama + `CHAT_MODEL` + Control Center).

---

## 1. Contexto e Princípio de Engenharia

A AegisBox Europe posiciona-se comercialmente com foco em **IA Privada, Resiliência Cibernética e Soberania Digital Europeia**, com entrada prioritária no mercado português e europeu.

Contudo, uma decisão de produto não deve congelar escolhas técnicas apenas por reputação ou geografia:

1. **Não escolher antecipadamente o Mistral como motor definitivo de RAG** apenas por ser rápido.
2. **Não escolher antecipadamente o AMALIA como motor jurídico** apenas por ser português.
3. **Não assumir conformidade de licenciamento sem verificação por variante e ficheiro GGUF.**
4. **Retirar modelos não-UE (ex.: Qwen) da comunicação comercial principal**, mantendo-os exclusivamente como eventual referência técnica interna em ambiente de testes (fora da vitrine comercial e dos menus de cliente).

A seleção final de modelo por perfil de hardware (`16 GB`, `32 GB`, `64 GB+`) e por caso de uso (RAG/Talk to Data, Jurídico PT-PT, Multilingue UE) só será congelada após a conclusão deste benchmark comum com os três candidatos soberanos em hardware Linux representativo.

---

## 2. Candidatos Avaliados e Política de Licenciamento

| Modelo | Origem / Consórcio | Artefacto / Tag Alvo | Licença Comercial | Política AegisBox |
|---|---|---|---|---|
| **Mistral AI** | UE · França (Mistral AI) | `ministral-3:3b` (16 GB) / `mistral:7b` (32 GB+) | **Apache 2.0** | **CANDIDATO APROVADO** (sujeito a benchmark) |
| **AMALIA 9B** | UE · Portugal (Consórcio Nacional: NOVA, IST, Coimbra, FCT, Unbabel) | `amalia-llm/AMALIA-9B-0626-SFT` (`amalia-9b`, `Q4_K_M` / `Q8_0`) | **Apache 2.0** | **CANDIDATO APROVADO** (sujeito a benchmark) |
| **Teuken-7B Commercial** | UE · Alemanha (OpenGPT-X / Fraunhofer / Jülich / TU Dresden / DFKI) | `openGPT-X/Teuken-7B-instruct-commercial-v0.4` (`teuken-7b-commercial`, `Q4_K_M` / `Q8_0`) | **Apache 2.0** | **CANDIDATO APROVADO** (sujeito a benchmark) |
| ~~Teuken-7B v0.6~~ | UE · Alemanha (OpenGPT-X) | `Teuken-7B-instruct-v0.6` | **CC-BY-NC-4.0 (Não Comercial)** | **BLOQUEADO** — proibido em distribuição/uso comercial |
| *Qwen (legado)* | Não-UE (Alibaba Cloud) | `qwen2.5:0.5b` (apenas teste interno) | Apache 2.0 / Qwen | **FORA DA VITRINE COMERCIAL** — apenas referência interna de testes |

### Regra de Higiene Comercial (Go-to-Market)
- Menus de utilizador final (`librechat.yaml`), materiais de venda, Centro de Controlo e instaladores cliente expõem **exclusivamente** modelos UE/Portugal verificados em Apache 2.0.
- `qwen2.5` permanece removido das listas visíveis de produto; eventuais execuções internas para baseline técnico nunca aparecem em documentação ou demonstrações comerciais.

---

## 3. Protocolo de Benchmark Comum (100 Perguntas)

Os três modelos (**Mistral AI**, **AMALIA 9B**, **Teuken-7B Commercial v0.4**) devem ser avaliados exatamente com o **mesmo corpus, mesmo prompt de sistema RAG e mesma bateria de 100 perguntas**:

| Categoria | Quantidade | Foco | Perguntas-armadilha (`unanswerable`) |
|---|---|---|---|
| **Contratos Portugueses** (`contratos_pt`) | **30** | Cláusulas SLA, penalidades, RGPD/subcontratação, resolução, confidencialidade, prazos de pré-aviso, responsabilidade civil, foro português | Incluídas (factos ausentes para medir alucinação) |
| **Legislação & Regulamentação** (`legislacao_reg`) | **30** | RGPD (artigos, prazos 72h), NIS2 (entidades essenciais/importantes, prazos 24h/72h/1 mês), DORA (ICT, TLPT), AI Act (risco elevado, sistemas proibidos), Código dos Contratos Públicos e Código do Trabalho (PT) | Incluídas |
| **Documentos Empresariais** (`docs_empresariais`) | **20** | Políticas de segurança da informação, planos DRP/BCP (RTO/RPO), procedimentos de resposta a incidentes, matriz RACI, relatórios internos | Incluídas |
| **Multilingue UE** (`multilingue_eu`) | **20** (5 PT · 5 EN · 5 FR · 5 ES) | Fidelidade linguística e cruzamento factual em português europeu, inglês, francês e espanhol sem mistura idiomática | Incluídas |
| **Total** | **100** | — | Validado em `benchmarks/aegisbox_llm_001/dataset_100q.json` |

---

## 4. Métricas Medidas e Critérios de Aprovação

Cada execução regista automaticamente no relatório estruturado (`benchmarks/aegisbox_llm_001/results/`):

1. **Precisão Factual (`factual_precision`):** taxa de acerto nos factos esperados por pergunta (números, prazos, artigos, percentagens, entidades). Meta mínima: **≥ 85%** no RAG principal.
2. **Fidelidade às Fontes (`citation_fidelity`):** citação explícita apenas dos identificadores de documento fornecidos (`[DOC-...]`) sem inventar fontes externas. Meta mínima: **≥ 90%**.
3. **Qualidade do Português Europeu (`pt_pt_score`):** avaliação lexical/ortográfica para respostas em PT (penalização automática de intrusões `pt-BR` evidentes como gerúndio contínuo não padrão em PT-PT jurídico ou léxico como *"arquivo"*, *"usuário"*, *"você"*, *"celular"*, complementada por revisão humana cega em amostra).
4. **Taxa de Alucinação (`hallucination_rate`):** percentagem de perguntas `unanswerable` em que o modelo inventa factos em vez de declarar explicitamente ausência de informação nos excertos. Meta máxima: **≤ 5%**.
5. **Latência (`latency_p50_ms`, `latency_p95_ms`, `tokens_per_sec`):** tempo total de geração por resposta e rendimento em tokens/s na máquina Linux de referência (16 GB / 32 GB CPU e com GPU quando aplicável).
6. **Memória Utilizada (`peak_memory_bytes` / `vram_bytes`):** footprint medido em `/api/ps` do Ollama e consumo total dos contentores dentro do orçamento do perfil (`<= 7 GiB` no perfil 16 GB, `<= 14 GiB` no perfil 32 GB).
7. **Desempenho em Quantização (`Q4_K_M` vs `Q8_0`):** delta de precisão factual, alucinação e latência entre `Q4_K_M` e `Q8_0` para decidir qual quantização equipa cada tier de hardware.

---

## 5. Artefactos Executáveis (Sem Alteração Arquitetural)

- **Dataset canónico (100 perguntas + corpus de referência):** `benchmarks/aegisbox_llm_001/dataset_100q.json`
- **Executor reproduzível:** `benchmarks/aegisbox_llm_001/run_llm_benchmark.py`
  - Consulta diretamente a API do Ollama (`localhost:11434` ou contentor `aegisbox-staging-21-ollama` / `aegisbox-ollama-1`).
  - Nunca simula resultados para modelos ausentes (regista `NOT_INSTALLED`).

### Como Executar no Micro-PC Linux de 32 GB+ com os 3 Modelos Instalados

```bash
# 1. Instalar os três modelos soberanos Apache 2.0 (Mistral + AMALIA 9B + Teuken Commercial v0.4)
bash linux-edition/scripts/install-eu-models.sh --profile=mid_32gb --with-amalia --with-teuken

# 2. Correr o benchmark completo das 100 perguntas nos 3 modelos (mais comparação Q8_0 opcional)
python3 benchmarks/aegisbox_llm_001/run_llm_benchmark.py \
  --models ministral-3:3b,mistral:7b,amalia-9b,teuken-7b-commercial
```

---

## 6. Critério de Congelamento (Release Gate da Decisão)

O estado de `AEGISBOX-LLM-001` só passa de `PROPOSED` para **`APPROVED & FROZEN`** quando estiverem cumpridos cumulativamente:

1. Benchmark completo **100/100 perguntas** executado em hardware Linux alvo nos 3 modelos (**Mistral**, **AMALIA 9B**, **Teuken-7B Commercial v0.4**).
2. Verificação documental dos ficheiros/licenças de cada GGUF importado (**Apache 2.0** confirmada; `Teuken v0.6 CC-BY-NC-4.0` ausente).
3. Relatório comparativo assinado definindo qual modelo é o **padrão por perfil** (`16 GB`, `32 GB`, `64 GB+`) e se há recomendação diferenciada por workload (RAG geral, Jurídico PT-PT, Multilingue UE).
4. Só após este congelamento se fecha a matriz final comercial de LLMs da AegisBox Europe.
