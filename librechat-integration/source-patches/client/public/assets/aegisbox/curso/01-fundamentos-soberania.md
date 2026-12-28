# O Seu ChatGPT Privado e Soberano (100% Local)

O **AegisBox Europe** oferece a experiência familiar do ChatGPT, mas com uma diferença crítica para equipas jurídicas, financeiras e executivas: **os seus documentos, prompts e respostas nunca saem da sua infraestrutura**.

Não existem chamadas a APIs externas nem treino de modelos terceiros com segredos comerciais ou dados pessoais de clientes.

---

## Arquitetura Soberana em 4 Pilares

| Camada | Tecnologia | Benefício Direto |
|---|---|---|
| **Interface & Chat** | LibreChat adaptado (PT-PT) | Experiência imediata para qualquer equipa, sem curva de aprendizagem |
| **Motor de IA Local** | Ollama (`amalia-9b` + `ministral-3:3b`) | Modelos europeus sob licença Apache 2.0, selecionáveis por conversa |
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

## Escolher o Modelo Certo em Cada Tarefa

| Modelo | Perfil | Quando Usar |
|---|---|---|
| `amalia-9b` | Português Europeu (PT-PT) por omissão | Redação jurídica, pareceres, contratos, análise minuciosa de conformidade PT/UE |
| `ministral-3:3b` | Rápido em CPU (~2x mais ágil) | Resumos rápidos, triagem de anexos longos, brainstorm e comparação inicial |
| `bge-m3:567m` | Embeddings multilingues | Indexação semântica na appliance Linux (em staging leve pode correr `all-minilm:22m`) |

> **Dica de hardware:** Sem GPU dedicada, **32 GB de RAM DDR5 Dual-Channel** garantem execução confortável de `amalia-9b`, `ministral-3:3b` e embeddings em RAM sem paginação em disco.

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
