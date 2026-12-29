"""Golden RAG Evaluation Harness (50-100 real questions structure + fixture runner).

Computes:
- recall_at_k: fraction of expected source documents retrieved in top-k sources.
- citation_precision: fraction of cited [N] references pointing to expected source documents.
- false_not_found_rate: fraction of answerable questions incorrectly receiving a refusal/not-found reply.
- unanswerable_refusal_rate: fraction of unanswerable questions properly refused.
- grounding_warning_rate: fraction of answers with any grounding warning (severe or light).
- severe_grounding_block_rate: fraction of answers blocked by severe grounding policy.
- latency_p50_ms, latency_p95_ms, latency_mean_ms.

Never simulates hardware measurements: always records explicit `execution_mode`.
"""
from __future__ import annotations

from collections import defaultdict
from datetime import datetime, timezone
import inspect
import math
import re
import time
from typing import Any, Awaitable, Callable

NOT_FOUND_CUES = (
    "não encontrei informação",
    "não encontrei",
    "não consta nos documentos",
    "não consta nos trechos",
    "não foi possível confirmar",
    "sem informação suficiente",
    "os documentos fornecidos não contêm",
    "não contém essa informação",
)

REQUIRED_QUESTION_FIELDS = (
    "id",
    "category",
    "question",
    "expected_answer",
    "expected_facts",
    "source_documents",
    "answerable",
    "notes",
)


def percentile(values: list[float], p: float) -> float:
    if not values:
        return 0.0
    ordered = sorted(values)
    k = (len(ordered) - 1) * (p / 100.0)
    f = math.floor(k)
    c = math.ceil(k)
    if f == c:
        return ordered[int(k)]
    return ordered[f] * (c - k) + ordered[c] * (k - f)


def validate_golden_dataset(dataset: dict[str, Any]) -> list[str]:
    """Validate dataset schema for both template/fixture sets and 50-100 real question sets."""
    errors: list[str] = []
    if not isinstance(dataset, dict):
        return ["Dataset must be a JSON object."]
    questions = dataset.get("questions")
    if not isinstance(questions, list) or not questions:
        return ["Dataset must contain a non-empty 'questions' list."]

    corpus_ids: set[str] | None = None
    if "corpus" in dataset and dataset["corpus"] is not None:
        if not isinstance(dataset["corpus"], list):
            errors.append("'corpus' must be a list when provided.")
        else:
            corpus_ids = set()
            for idx, doc in enumerate(dataset["corpus"]):
                if not isinstance(doc, dict):
                    errors.append(f"corpus[{idx}] must be an object.")
                    continue
                for key in ("id", "name", "content"):
                    if not isinstance(doc.get(key), str) or not doc[key].strip():
                        errors.append(f"corpus[{idx}].{key} must be a non-empty string.")
                if isinstance(doc.get("name"), str) and doc["name"].strip():
                    corpus_ids.add(doc["name"].strip())
                if isinstance(doc.get("id"), str) and doc["id"].strip():
                    corpus_ids.add(doc["id"].strip())

    seen_ids: set[str] = set()
    for idx, q in enumerate(questions):
        if not isinstance(q, dict):
            errors.append(f"questions[{idx}] must be an object.")
            continue
        for field in REQUIRED_QUESTION_FIELDS:
            if field not in q:
                errors.append(f"questions[{idx}] missing required field '{field}'.")
        qid = q.get("id")
        if not isinstance(qid, str) or not qid.strip():
            errors.append(f"questions[{idx}].id must be a non-empty string.")
        elif qid in seen_ids:
            errors.append(f"Duplicate question id '{qid}'.")
        else:
            seen_ids.add(qid)
        if not isinstance(q.get("category"), str) or not str(q.get("category")).strip():
            errors.append(f"questions[{idx}].category must be a non-empty string.")
        if not isinstance(q.get("question"), str) or not str(q.get("question")).strip():
            errors.append(f"questions[{idx}].question must be a non-empty string.")
        if not isinstance(q.get("answerable"), bool):
            errors.append(f"questions[{idx}].answerable must be a boolean.")
        if not isinstance(q.get("expected_facts"), list):
            errors.append(f"questions[{idx}].expected_facts must be a list.")
        src_docs = q.get("source_documents")
        if not isinstance(src_docs, list):
            errors.append(f"questions[{idx}].source_documents must be a list.")
        elif q.get("answerable") is True and len(src_docs) == 0:
            errors.append(f"questions[{idx}] is answerable=true but has empty source_documents.")
        elif corpus_ids is not None:
            for sd in src_docs:
                if sd not in corpus_ids:
                    errors.append(f"questions[{idx}] references unknown corpus document '{sd}'.")
    return errors


def _strip_reference_footer(answer: str) -> str:
    return re.split(r"\n### Documentos consultados\b", answer or "", maxsplit=1)[0]


def extract_cited_doc_names(answer: str, sources: list[dict[str, Any]]) -> list[str]:
    """Resolve inline [N] citations against returned sources list (1-indexed)."""
    body = _strip_reference_footer(answer)
    body = re.sub(r"```[\s\S]*?```", "", body)
    cited: list[str] = []
    seen: set[int] = set()
    for m in re.finditer(r"\[(\d+)\]", body):
        idx = int(m.group(1))
        if idx in seen:
            continue
        seen.add(idx)
        if 1 <= idx <= len(sources):
            name = str(sources[idx - 1].get("name") or sources[idx - 1].get("id") or "")
            cited.append(name)
        else:
            cited.append(f"__INVALID_CITATION_{idx}__")
    return cited


def is_not_found_response(answer: str) -> bool:
    norm = re.sub(r"\s+", " ", _strip_reference_footer(answer).lower()).strip()
    return any(cue in norm for cue in NOT_FOUND_CUES)


def _norm_doc_key(name: str) -> str:
    return str(name or "").strip().lower()


async def evaluate_rag_golden_dataset(
    dataset: dict[str, Any],
    ask_fn: Callable[[dict[str, Any]], Awaitable[dict[str, Any]] | dict[str, Any]],
    *,
    top_k: int = 4,
    execution_mode: str = "FIXTURE_MOCK_HARNESS",
) -> dict[str, Any]:
    """Evaluate a golden RAG dataset and produce strict recall, citation, refusal, grounding, and latency metrics."""
    errors = validate_golden_dataset(dataset)
    if errors:
        raise ValueError("Invalid golden RAG dataset: " + "; ".join(errors[:5]))

    results: list[dict[str, Any]] = []
    latencies: list[float] = []
    cat_buckets: dict[str, list[dict[str, Any]]] = defaultdict(list)

    recall_scores: list[float] = []
    citation_precisions: list[float] = []
    answerable_count = 0
    false_not_found_count = 0
    unanswerable_count = 0
    unanswerable_refused_count = 0
    grounding_warning_count = 0
    severe_block_count = 0

    for q in dataset["questions"]:
        t0 = time.perf_counter()
        raw_res = ask_fn(q)
        if inspect.isawaitable(raw_res):
            resp = await raw_res
        else:
            resp = raw_res
        elapsed_ms = (time.perf_counter() - t0) * 1000.0
        latencies.append(elapsed_ms)

        answer = str(resp.get("answer") or "")
        sources = list(resp.get("sources") or [])[:top_k]
        grounding = dict(resp.get("grounding") or {})
        warnings = list(grounding.get("warnings") or [])
        blocked = bool(grounding.get("blocked", False))

        has_warning = len(warnings) > 0
        if has_warning:
            grounding_warning_count += 1
        if blocked:
            severe_block_count += 1

        expected_docs = {_norm_doc_key(d) for d in (q.get("source_documents") or []) if str(d).strip()}
        retrieved_docs = {
            _norm_doc_key(s.get("name") or s.get("id") or "")
            for s in sources
            if (s.get("name") or s.get("id"))
        }
        retrieved_ids = {_norm_doc_key(s.get("id") or "") for s in sources if s.get("id")}

        if expected_docs:
            hits = sum(1 for ed in expected_docs if ed in retrieved_docs or ed in retrieved_ids)
            recall_k = hits / len(expected_docs)
            recall_scores.append(recall_k)
        else:
            recall_k = None

        not_found = is_not_found_response(answer)
        answerable = bool(q.get("answerable", True))
        cited_docs = extract_cited_doc_names(answer, sources)

        if answerable:
            answerable_count += 1
            if not_found:
                false_not_found_count += 1
            if cited_docs:
                valid_hits = 0
                for cd in cited_docs:
                    if cd.startswith("__INVALID_CITATION_"):
                        continue
                    cd_norm = _norm_doc_key(cd)
                    if cd_norm in expected_docs:
                        valid_hits += 1
                cite_prec = valid_hits / len(cited_docs)
            else:
                cite_prec = 0.0
            citation_precisions.append(cite_prec)
        else:
            unanswerable_count += 1
            if not_found:
                unanswerable_refused_count += 1
            cite_prec = 1.0 if not cited_docs else 0.0

        row = {
            "id": q["id"],
            "category": q["category"],
            "answerable": answerable,
            "expected_documents": sorted(expected_docs),
            "retrieved_documents": [str(s.get("name") or s.get("id") or "") for s in sources],
            "cited_documents": cited_docs,
            "recall_at_k": round(recall_k, 4) if recall_k is not None else None,
            "citation_precision": round(cite_prec, 4),
            "not_found": not_found,
            "false_not_found": bool(answerable and not_found),
            "grounding_verified": bool(grounding.get("verified", not has_warning)),
            "grounding_warning": has_warning,
            "severe_grounding_blocked": blocked,
            "warnings": warnings,
            "latency_ms": round(elapsed_ms, 2),
        }
        results.append(row)
        cat_buckets[q["category"]].append(row)

    total = len(results)
    by_category: dict[str, dict[str, Any]] = {}
    for cat, rows in sorted(cat_buckets.items()):
        c_rec = [r["recall_at_k"] for r in rows if r["recall_at_k"] is not None]
        c_ans = [r for r in rows if r["answerable"]]
        by_category[cat] = {
            "count": len(rows),
            "recall_at_k": round(sum(c_rec) / len(c_rec), 4) if c_rec else None,
            "citation_precision": round(sum(r["citation_precision"] for r in c_ans) / len(c_ans), 4) if c_ans else None,
            "false_not_found_rate": round(sum(1 for r in c_ans if r["false_not_found"]) / len(c_ans), 4) if c_ans else 0.0,
            "grounding_warning_rate": round(sum(1 for r in rows if r["grounding_warning"]) / len(rows), 4),
            "severe_grounding_block_rate": round(sum(1 for r in rows if r["severe_grounding_blocked"]) / len(rows), 4),
        }

    metrics = {
        "total_questions": total,
        "answerable_questions": answerable_count,
        "unanswerable_questions": unanswerable_count,
        "top_k": top_k,
        "recall_at_k": round(sum(recall_scores) / len(recall_scores), 4) if recall_scores else 0.0,
        "citation_precision": round(sum(citation_precisions) / len(citation_precisions), 4) if citation_precisions else 0.0,
        "false_not_found_rate": round(false_not_found_count / answerable_count, 4) if answerable_count else 0.0,
        "unanswerable_refusal_rate": round(unanswerable_refused_count / unanswerable_count, 4) if unanswerable_count else 1.0,
        "grounding_warning_rate": round(grounding_warning_count / total, 4) if total else 0.0,
        "severe_grounding_block_rate": round(severe_block_count / total, 4) if total else 0.0,
        "latency_mean_ms": round(sum(latencies) / total, 2) if total else 0.0,
        "latency_p50_ms": round(percentile(latencies, 50), 2),
        "latency_p95_ms": round(percentile(latencies, 95), 2),
    }

    hardware_note = (
        "Resultados produzidos com fixtures e transporte mock local — validam lógica de retrieval, "
        "citações e política de grounding, NÃO substituem medição com Ollama/AMALIA em hardware físico."
        if execution_mode != "LIVE_OLLAMA_RAG"
        else "Resultados recolhidos contra instância real Talk to Data / Ollama."
    )

    return {
        "schema_version": "1.0",
        "dataset_id": dataset.get("dataset_id", "unnamed"),
        "execution_mode": execution_mode,
        "hardware_note": hardware_note,
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "metrics": metrics,
        "by_category": by_category,
        "results": results,
    }


def render_golden_eval_markdown(report: dict[str, Any]) -> str:
    m = report["metrics"]
    lines = [
        "# AegisBox — Relatório de Avaliação Dourada RAG",
        "",
        f"- **Dataset:** `{report['dataset_id']}`",
        f"- **Modo de execução:** `{report['execution_mode']}`",
        f"- **Gerado em:** `{report['generated_at']}`",
        f"- **Nota:** {report['hardware_note']}",
        "",
        "## Métricas Globais",
        "",
        "| Métrica | Valor |",
        "|---|---:|",
        f"| Total de perguntas | {m['total_questions']} ({m['answerable_questions']} respondíveis / {m['unanswerable_questions']} sem resposta) |",
        f"| `recall@{m['top_k']}` | {m['recall_at_k'] * 100:.1f}% |",
        f"| Precisão de citação | {m['citation_precision'] * 100:.1f}% |",
        f"| Taxa de 'não encontrei' indevida | {m['false_not_found_rate'] * 100:.1f}% |",
        f"| Taxa de recusa correta (sem resposta) | {m['unanswerable_refusal_rate'] * 100:.1f}% |",
        f"| Taxa de avisos de grounding | {m['grounding_warning_rate'] * 100:.1f}% |",
        f"| Taxa de bloqueio por grounding grave | {m['severe_grounding_block_rate'] * 100:.1f}% |",
        f"| Latência média / p50 / p95 (ms) | {m['latency_mean_ms']:.2f} / {m['latency_p50_ms']:.2f} / {m['latency_p95_ms']:.2f} |",
        "",
        "## Resumo por Categoria",
        "",
        "| Categoria | N | Recall@k | Prec. Citação | Falso 'não encontrei' | Avisos Grounding | Bloqueios Graves |",
        "|---|---:|---:|---:|---:|---:|---:|",
    ]
    for cat, cs in report["by_category"].items():
        rec = f"{cs['recall_at_k'] * 100:.1f}%" if cs["recall_at_k"] is not None else "—"
        cp = f"{cs['citation_precision'] * 100:.1f}%" if cs["citation_precision"] is not None else "—"
        lines.append(
            f"| `{cat}` | {cs['count']} | {rec} | {cp} | "
            f"{cs['false_not_found_rate'] * 100:.1f}% | {cs['grounding_warning_rate'] * 100:.1f}% | "
            f"{cs['severe_grounding_block_rate'] * 100:.1f}% |"
        )
    lines.extend([
        "",
        "## Detalhe por Pergunta",
        "",
        "| ID | Categoria | Recall@k | Prec. Citação | Não Encontrei | Aviso Grounding | Bloqueio Grave | Latência (ms) |",
        "|---|---|---:|---:|---|---|---|---:|",
    ])
    for r in report["results"]:
        rec = f"{r['recall_at_k'] * 100:.0f}%" if r["recall_at_k"] is not None else "—"
        lines.append(
            f"| `{r['id']}` | `{r['category']}` | {rec} | {r['citation_precision'] * 100:.0f}% | "
            f"{'SIM' if r['not_found'] else 'não'} | {'SIM' if r['grounding_warning'] else 'não'} | "
            f"{'SIM' if r['severe_grounding_blocked'] else 'não'} | {r['latency_ms']:.2f} |"
        )
    lines.append("")
    return "\n".join(lines)
