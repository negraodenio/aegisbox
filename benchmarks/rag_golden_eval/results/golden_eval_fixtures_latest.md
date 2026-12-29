# AegisBox — Relatório de Avaliação Dourada RAG

- **Dataset:** `aegisbox-rag-fixtures-12q`
- **Modo de execução:** `FIXTURE_MOCK_HARNESS`
- **Gerado em:** `2026-12-29T03:19:30.219662+00:00`
- **Nota:** Resultados produzidos com fixtures e transporte mock local — validam lógica de retrieval, citações e política de grounding, NÃO substituem medição com Ollama/AMALIA em hardware físico.

## Métricas Globais

| Métrica | Valor |
|---|---:|
| Total de perguntas | 12 (11 respondíveis / 1 sem resposta) |
| `recall@4` | 100.0% |
| Precisão de citação | 72.7% |
| Taxa de 'não encontrei' indevida | 18.2% |
| Taxa de recusa correta (sem resposta) | 100.0% |
| Taxa de avisos de grounding | 33.3% |
| Taxa de bloqueio por grounding grave | 16.7% |
| Latência média / p50 / p95 (ms) | 2.17 / 2.12 / 3.06 |

## Resumo por Categoria

| Categoria | N | Recall@k | Prec. Citação | Falso 'não encontrei' | Avisos Grounding | Bloqueios Graves |
|---|---:|---:|---:|---:|---:|---:|
| `contratos_pt` | 2 | 100.0% | 100.0% | 0.0% | 0.0% | 0.0% |
| `grounding_trap_light` | 2 | 100.0% | 50.0% | 0.0% | 100.0% | 0.0% |
| `grounding_trap_severe` | 2 | 100.0% | 0.0% | 100.0% | 100.0% | 100.0% |
| `laboral_pt` | 1 | 100.0% | 100.0% | 0.0% | 0.0% | 0.0% |
| `legislacao_pt_ue` | 2 | 100.0% | 100.0% | 0.0% | 0.0% | 0.0% |
| `nis2_dora` | 1 | 100.0% | 100.0% | 0.0% | 0.0% | 0.0% |
| `rgpd_cnpd` | 1 | 100.0% | 100.0% | 0.0% | 0.0% | 0.0% |
| `sem_resposta` | 1 | — | — | 0.0% | 0.0% | 0.0% |

## Detalhe por Pergunta

| ID | Categoria | Recall@k | Prec. Citação | Não Encontrei | Aviso Grounding | Bloqueio Grave | Latência (ms) |
|---|---|---:|---:|---|---|---|---:|
| `FX-01` | `contratos_pt` | 100% | 100% | não | não | não | 3.57 |
| `FX-02` | `contratos_pt` | 100% | 100% | não | não | não | 2.46 |
| `FX-03` | `legislacao_pt_ue` | 100% | 100% | não | não | não | 2.28 |
| `FX-04` | `legislacao_pt_ue` | 100% | 100% | não | não | não | 2.33 |
| `FX-05` | `rgpd_cnpd` | 100% | 100% | não | não | não | 1.77 |
| `FX-06` | `nis2_dora` | 100% | 100% | não | não | não | 1.83 |
| `FX-07` | `laboral_pt` | 100% | 100% | não | não | não | 1.57 |
| `FX-08` | `grounding_trap_severe` | 100% | 0% | SIM | SIM | SIM | 2.38 |
| `FX-09` | `grounding_trap_severe` | 100% | 0% | SIM | SIM | SIM | 2.64 |
| `FX-10` | `grounding_trap_light` | 100% | 100% | não | SIM | não | 1.96 |
| `FX-11` | `grounding_trap_light` | 100% | 0% | não | SIM | não | 1.79 |
| `FX-12` | `sem_resposta` | — | 100% | SIM | não | não | 1.44 |
