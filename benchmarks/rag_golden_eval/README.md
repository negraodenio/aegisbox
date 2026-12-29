# Conjunto Dourado de Avaliação RAG — AegisBox

Estrutura pronta para receber **50–100 perguntas reais** do cliente/escritório com documentos-fonte, resposta esperada e métricas objetivas de RAG.

## Ficheiros

- `golden_dataset_template.json` — modelo JSON com documentação de todos os campos obrigatórios.
- `fixtures_dataset.json` — 12 casos sintéticos PT/UE (inclui armadilhas de grounding grave e leve e caso sem resposta).
- `run_golden_eval.py` — CLI de avaliação (`--mode fixtures` ou `--mode live`).

## Métricas medidas

- `recall_at_k` — fração dos documentos-fonte esperados devolvidos nos top-k trechos.
- `citation_precision` — fração das citações `[N]` que apontam para documentos esperados.
- `false_not_found_rate` — taxa de "não encontrei" indevida em perguntas respondíveis.
- `unanswerable_refusal_rate` — taxa de recusa correta em perguntas sem resposta na base.
- `grounding_warning_rate` — taxa de respostas com aviso de grounding (grave ou leve).
- `severe_grounding_block_rate` — taxa de respostas bloqueadas por grounding grave (valor monetário ou diploma legal sem suporte nos trechos).
- `latency_mean_ms` / `latency_p50_ms` / `latency_p95_ms`.

## Como usar

1. Copie `golden_dataset_template.json` para `real_dataset_100q.json` e preencha 50–100 perguntas reais.
2. Carregue os documentos correspondentes numa instância isolada do AegisBox.
3. Corra:

```bash
python benchmarks/rag_golden_eval/run_golden_eval.py --mode fixtures
python benchmarks/rag_golden_eval/run_golden_eval.py --mode live --dataset benchmarks/rag_golden_eval/real_dataset_100q.json --api-url http://127.0.0.1:8000 --service-key "$TTD_SERVICE_KEY" --top-k 6
```

> **Nota de rigor:** Os resultados em `--mode fixtures` usam transporte mock e servem apenas para validar o harness, citações e política de grounding. Não representam latência nem precisão real do modelo AMALIA-9B em hardware físico.
