# O Seu ChatGPT Privado e Soberano (100% Local)

O **AegisBox Europe** oferece a experiência familiar do ChatGPT, mas com uma diferença crítica para equipas jurídicas, financeiras e executivas: **os seus documentos, prompts e respostas nunca saem da sua infraestrutura**.

Não existem chamadas a APIs externas nem treino de modelos terceiros com segredos comerciais ou dados pessoais de clientes.

---

## Arquitetura Soberana em 4 Pilares

| Camada | Tecnologia | Benefício Direto |
|---|---|---|
| **Interface & Chat** | LibreChat adaptado (PT-PT) | Experiência imediata para qualquer equipa, sem curva de aprendizagem |
| **Motor de IA Local** | Ollama (`amalia-9b` PT-PT · Apache 2.0) | Modelo soberano português único da edição PT (`Q5_K_M` em 32 GB) |
| **Memória & Pesquisa** | PostgreSQL + `pgvector` + FTS | Pesquisa híbrida (vetorial + lexical) e isolamento multi-tenant RLS |
| **Grafo & Ingestão** | Adaptive Ingestion + GraphRAG | Chunking jurídico/contratual inteligente com rastreabilidade ao parágrafo |

---

## Como Navegar na Barra Lateral

A barra lateral esquerda está organizada para reduzir cliques entre trabalhar nos documentos e conversar com a IA:

1. **Início / Documentos da Empresa** — Biblioteca Pessoal (`Meus Documentos`) + Base Corporativa partilhada, **Raio-X instantâneo**, **Validar Compliance**, **Estúdio `.DOCX`** e **Comparar Versões**.
2. **Centro de Controlo** — Monitorização em tempo real do runtime, ROI, modelos, ingestão, auditoria e governação.
3. **Curso (Academia AegisBox)** — Este guia prático; também acessível através de **Perfil → Ajuda → Guia / Academia AegisBox**.
4. **Projects & Chats** — Organização do histórico por cliente, processo ou departamento.
5. **Prompts, Memórias e Marcadores** — Reutilização de pedidos validados e marcação de respostas-chave.

---

## Tiers do Modelo Único na Edição Portugal (`AMALIA-9B`)

| Perfil | Quantização | Uso Recomendado |
|---|---|---|
| `entry-16gb` | `amalia-9b` (`Q4_K_M`) | Hardware limitado (16 GB RAM) |
| **`mid-32gb` (padrão)** | **`amalia-9b` (`Q5_K_M`)** | **Standard 32 GB DDR5 dual-channel + offload iGPU Vulkan/ROCm** |
| `enterprise-64gb` (Pro) | `amalia-9b` (`Q8_0`) | Máxima fidelidade em 64 GB+ RAM |
| `bge-m3:567m` | Embeddings multilingues | Indexação semântica local para RAG |

> **Dica de hardware:** Capacidade não é velocidade — priorize **memória dual-channel** e ative o overlay **`compose.igpu.yaml`** (Vulkan/ROCm), confirmando com `ollama ps` que não corre `100% CPU`.

---

## Prompt de Teste 01 — Confirmar Arranque Seguro

Copie o bloco abaixo para o chat com `Documentos da Empresa` selecionado:

```text
Resume em 5 pontos objetivos quais são as regras internas de confidencialidade e proteção de dados aplicáveis aos documentos carregados nesta organização, indicando o nome exato de cada documento consultado.
```

---

## Checklist do Módulo

- Confirmou que `Documentos da Empresa` (RAG) e o modelo `amalia-9b` estão disponíveis no seletor de topo.
- Executou o **Prompt de teste 01** sem erros de ligação.
- Localizou o atalho **Ajuda → Curso** no canto inferior esquerdo do perfil.
