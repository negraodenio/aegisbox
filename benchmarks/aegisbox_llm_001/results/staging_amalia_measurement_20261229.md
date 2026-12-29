# AEGISBOX-LLM-001 — Staging Hardware Measurement (`amalia-9b`, 2026-12-29)

- **Environment:** `aegisbox-staging-21-ollama` (`mem_limit: 6g`, CPU-only inside Windows Docker Desktop VM)
- **Command:** `run_llm_benchmark.py --ollama-url http://ollama:11434 --docker-container aegisbox-staging-21-talk_data --models amalia-9b,ministral-3:3b --limit 8`
- **Status:** **TIMED_OUT (`240s`, HTTP `500`)** — no scores fabricated or simulated.

## Exact Measured Telemetry

| Metric | Observed Value |
|---|---|
| Model | `amalia-9b:latest` (`f103d6b8589e`, `llamacpp`, `Q4_K_M`) |
| Loaded Footprint (`ollama ps`) | **`5.9 GB`** (`100% CPU`, `CONTEXT 4096`) |
| Container Memory (`docker stats`) | **`5.465 GiB / 6 GiB` (`91.09%`)** |
| CPU Usage | **`605.92%`** |
| Container Block I/O | **`155 GB read / 11.1 GB write`** (severe page thrashing / disk swapping under `6 GiB` cap) |
| First Prompt Tokens | `592` (`POST /api/chat`) |
| Outcome | HTTP `500` after **`4m0s` (`240s`) timeout** |
| Tokenizer Notice | `Added a BOS token to the prompt as specified by the model but the prompt also starts with a BOS token.` |

## Engineering Conclusion

- **`amalia-9b` (`5.9 GB` loaded at `n_ctx=4096`) cannot run reliably inside a `6 GiB` container limit** — it saturates RAM, triggers continuous disk paging, and times out on CPU.
- **Recommended Deployment:**
  - **`mid-32gb` (32 GB DDR5 Dual-Channel, `OLLAMA_MEM=14g`):** required baseline for `amalia-9b` on CPU without swap.
  - **Constrained `<= 6–8 GB` containers:** use `ministral-3:3b` (`2.75 GB` loaded; prior 8-question staging run recorded `p50 20.5 s / p95 57.6 s`, `100%` factual precision, `0%` hallucination).
- **Next Field Action:** run the full 100-question `AEGISBOX-LLM-001` benchmark (`amalia-9b`, `mistral:7b`, `ministral-3:3b`) on the physical 32 GB Debian 12 mini-PC.
