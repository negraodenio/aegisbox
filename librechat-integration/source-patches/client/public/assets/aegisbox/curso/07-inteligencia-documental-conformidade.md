# Centro de Controlo, ROI, Grafo & Conformidade

O **Centro de Controlo** reúne na mesma interface a saúde da infraestrutura local, o retorno operacional da IA e toda a governação documental e regulatória.

---

## Visão Geral, Cartão de ROI & Modelos IA

- **Estado da Plataforma & Infraestrutura**: valida serviços ativos, PostgreSQL/`pgvector`, Ollama e isolamento do socket Docker.
- **Cartão de ROI / Produtividade**: acompanha métricas reais de uso — documentos processados, consultas fundamentadas e estimativa de horas poupadas pela equipa.
- **Modelos IA**: mostra o catálogo da edição ativa (**Edição Portugal: `amalia-9b`** + `bge-m3:567m`), a quantização configurada (`Q4_K_M` / `Q5_K_M` / `Q8_0`) e o estado de **offload GPU/iGPU** (`ollama ps`).

---

## Ingestão Adaptativa (Resource-Aware)

Na secção **Ingestão Adaptativa**, o administrador monitoriza a fila em tempo real e ajusta o consumo ao hardware da máquina:

| Perfil | Hardware Típico | Comportamento |
|---|---|---|
| **Economy** | 16 GB RAM | Batches conservadores (`1–2`), baixa concorrência, protege memória para o chat |
| **Balanced** | 32 GB RAM | Batches adaptativos (`2–8`), equilíbrio ideal para servidores/Micro-PC sem GPU |
| **Performance** | 64 GB RAM | Paralelismo controlado para cargas documentais intensas |

- **Deduplicação incremental (SHA-256)**: ao reenviar uma versão ligeiramente alterada, os chunks inalterados reutilizam os embeddings existentes sem reprocessar todo o ficheiro.
- **Pausa / Retoma e Prioridades (1 a 4)**: documentos urgentes passam à frente de reindexações de manutenção, protegendo o chat RAG contra OOM.

---

## Inteligência Documental & Grafo de Conhecimento (GraphRAG)

- **Revisão Humana (*Human-in-the-Loop*)**: na secção **Inteligência Documental**, cada achado ou recomendação gerada exige decisão explícita (**`Aprovar`**, **`Rever`** ou **`Ignorar`**) — garantindo responsabilidade organizacional.
- **Grafo de Conhecimento**: combina relações extraídas entre documentos, contratos e frameworks (`RGPD`, `NIS2`, `DORA`) utilizando as estratégias `VECTOR_ONLY`, `HYBRID`, `GRAPH_EXPANDED`, `GRAPH_FIRST` e `AUTO`.

---

## Prompt de Diagnóstico de Conformidade para Gestão

```text
Com base nos documentos corporativos e achados de conformidade disponíveis:
1. Lista as 3 principais lacunas regulatórias em aberto (RGPD, NIS2 ou DORA).
2. Indica o documento de referência onde cada requisito está ou deveria estar coberto.
3. Propõe uma ordem de correção de 30 dias por impacto e esforço.
```
