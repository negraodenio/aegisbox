# AEGISBOX-LLM-001 — AMALIA-9B Hardware Benchmark Matrix

- **Gerado em:** `2026-12-29T03:18:44.425718+00:00`
- **Estado global:** `NOT_RUN_ON_HARDWARE`
- **Dataset:** `100` perguntas (100 selecionadas)
- **Transporte:** `http://127.0.0.1:11434`
- **Nota:** Benchmark NÃO executado em hardware físico (32/64 GB). Nenhum valor de tok/s, p50/p95 ou RAM foi simulado.

## Matriz Q4 vs Q5 · iGPU vs CPU

| Célula | Modelo | Quant | Modo | Estado | tok/s | p50 (ms) | p95 (ms) | Peak RAM (MB) | Offload iGPU | Prec. Factual | Halluc. |
|---|---|---|---|---|---:|---:|---:|---:|---:|---:|---:|
| `q4_k_m_igpu_offload` | `amalia-9b:q4_k_m` | `Q4_K_M` | `igpu_offload` | **NOT_RUN_ON_HARDWARE** | — | — | — | — | — | — | — |
| `q4_k_m_cpu_only` | `amalia-9b:q4_k_m` | `Q4_K_M` | `cpu_only` | **NOT_RUN_ON_HARDWARE** | — | — | — | — | — | — | — |
| `q5_k_m_igpu_offload` | `amalia-9b:q5_k_m` | `Q5_K_M` | `igpu_offload` | **NOT_RUN_ON_HARDWARE** | — | — | — | — | — | — | — |
| `q5_k_m_cpu_only` | `amalia-9b:q5_k_m` | `Q5_K_M` | `cpu_only` | **NOT_RUN_ON_HARDWARE** | — | — | — | — | — | — | — |

## Latency Gate — Perfis 32 GB / 64 GB (`RAG_TOP_K` / `OLLAMA_NUM_CTX`)

| Perfil | Atual (top_k / num_ctx) | Candidato | Decisão | Motivo |
|---|---|---|---|---|
| `mid_32gb` | `6 / 4096` | `8 / 8192` | **NOT_RUN_ON_HARDWARE** | Sem medição executada em hardware físico — manter valores conservadores atuais. |
| `enterprise_64gb` | `8 / 8192` | `10 / 16384` | **NOT_RUN_ON_HARDWARE** | Sem medição executada em hardware físico — manter valores conservadores atuais. |

## Comando para Execução no Hardware Físico Linux

```bash
python3 benchmarks/aegisbox_llm_001/run_amalia_hardware_benchmark.py --ollama-url http://127.0.0.1:11434 --q4-model amalia-9b:q4_k_m --q5-model amalia-9b:q5_k_m --num-ctx 4096
```
