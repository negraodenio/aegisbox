#!/usr/bin/env python3
"""
AEGISBOX-LLM-001 — AMALIA-9B Physical Hardware Benchmark & Profile Latency Gate.

Compares on the shared 100-question dataset (`dataset_100q.json`):
- Quantizations: Q4_K_M vs Q5_K_M (optional Q8_0 for 64 GB tier)
- Acceleration: iGPU offload (`num_gpu: -1`) vs CPU-only (`num_gpu: 0`)
- Optional profile sweep gating (`RAG_TOP_K`, `OLLAMA_NUM_CTX`) for 32 GB and 64 GB profiles.

Measures when actually executed on hardware:
- tokens_per_sec (mean & median)
- latency_p50_ms, latency_p95_ms, latency_mean_ms
- peak_ram_mb (Ollama `/api/ps` size + Linux `/proc/meminfo` used delta when available)
- peak_vram_mb & igpu_offload_pct (`size_vram / size * 100` from `/api/ps`)

STRICT HONESTY RULE:
Never fabricates or simulates benchmark scores. If hardware or models are unavailable
(or `--check-only` is passed), explicitly emits `status: "NOT_RUN_ON_HARDWARE"`.
"""
from __future__ import annotations

import argparse
from collections import defaultdict
from datetime import datetime, timezone
import json
from pathlib import Path
import sys
import time
from typing import Any

BENCH_DIR = Path(__file__).resolve().parent
if str(BENCH_DIR) not in sys.path:
    sys.path.insert(0, str(BENCH_DIR))

from run_llm_benchmark import (  # noqa: E402
    OllamaTransport,
    SYSTEM_PROMPT,
    classify_quantization,
    percentile,
    score_answer,
    stratified_sample,
)

# Current conservative profile baselines (DO NOT raise without real recorded hardware latency).
CONSERVATIVE_PROFILES: dict[str, dict[str, int]] = {
    "entry_16gb": {"rag_top_k": 4, "ollama_num_ctx": 4096},
    "mid_32gb": {"rag_top_k": 6, "ollama_num_ctx": 4096},
    "enterprise_64gb": {"rag_top_k": 8, "ollama_num_ctx": 8192},
}


def build_benchmark_matrix(
    *,
    q4_model: str = "amalia-9b:q4_k_m",
    q5_model: str = "amalia-9b:q5_k_m",
    q8_model: str = "amalia-9b:q8_0",
    include_q8: bool = False,
) -> list[dict[str, Any]]:
    """Build the explicit Q4 vs Q5 (optional Q8) x iGPU vs CPU matrix."""
    variants = [
        {"quant_label": "Q4_K_M", "model": q4_model},
        {"quant_label": "Q5_K_M", "model": q5_model},
    ]
    if include_q8:
        variants.append({"quant_label": "Q8_0", "model": q8_model})
    matrix: list[dict[str, Any]] = []
    for var in variants:
        for mode_label, num_gpu in (("igpu_offload", -1), ("cpu_only", 0)):
            matrix.append({
                "cell_id": f"{var['quant_label'].lower()}_{mode_label}",
                "quant_label": var["quant_label"],
                "model": var["model"],
                "accel_mode": mode_label,
                "num_gpu": num_gpu,
            })
    return matrix


def read_host_used_ram_mb() -> float | None:
    """Read Linux host used memory from /proc/meminfo without external dependencies."""
    meminfo = Path("/proc/meminfo")
    if not meminfo.exists():
        return None
    try:
        vals: dict[str, int] = {}
        for line in meminfo.read_text(encoding="utf-8").splitlines():
            parts = line.split()
            if len(parts) >= 2 and parts[0].endswith(":"):
                vals[parts[0][:-1]] = int(parts[1])  # kB
        total_kb = vals.get("MemTotal")
        avail_kb = vals.get("MemAvailable")
        if total_kb and avail_kb is not None:
            return round((total_kb - avail_kb) / 1024.0, 1)
    except (OSError, ValueError):
        return None
    return None


def compute_telemetry_summary(
    *,
    latencies_ms: list[float],
    eval_samples: list[tuple[int, int]],
    ps_samples: list[dict[str, Any]],
    host_ram_samples_mb: list[float] | None = None,
) -> dict[str, Any]:
    """Compute real tokens/s, latency p50/p95, peak RAM/VRAM MB, and iGPU offload percentage."""
    tok_rates: list[float] = []
    for eval_count, eval_ns in eval_samples:
        if eval_count > 0 and eval_ns > 0:
            tok_rates.append(eval_count / (eval_ns / 1e9))

    peak_size_bytes = 0
    peak_vram_bytes = 0
    offload_pcts: list[float] = []
    for pm in ps_samples:
        size = int(pm.get("size") or 0)
        size_vram = int(pm.get("size_vram") or 0)
        if size > peak_size_bytes:
            peak_size_bytes = size
        if size_vram > peak_vram_bytes:
            peak_vram_bytes = size_vram
        if size > 0:
            offload_pcts.append(round((size_vram / size) * 100.0, 1))

    ollama_peak_mb = round(peak_size_bytes / (1024.0 * 1024.0), 1)
    peak_vram_mb = round(peak_vram_bytes / (1024.0 * 1024.0), 1)
    host_peak_mb = max(host_ram_samples_mb) if host_ram_samples_mb else None
    peak_ram_mb = max(ollama_peak_mb, host_peak_mb) if host_peak_mb is not None else ollama_peak_mb

    return {
        "latency_mean_ms": round(sum(latencies_ms) / len(latencies_ms), 1) if latencies_ms else 0.0,
        "latency_p50_ms": round(percentile(latencies_ms, 50), 1),
        "latency_p95_ms": round(percentile(latencies_ms, 95), 1),
        "tokens_per_sec": round(sum(tok_rates) / len(tok_rates), 2) if tok_rates else 0.0,
        "tokens_per_sec_p50": round(percentile(tok_rates, 50), 2) if tok_rates else 0.0,
        "ollama_peak_ram_mb": ollama_peak_mb,
        "host_peak_ram_mb": round(host_peak_mb, 1) if host_peak_mb is not None else None,
        "peak_ram_mb": round(peak_ram_mb, 1),
        "peak_vram_mb": peak_vram_mb,
        "igpu_offload_pct": round(max(offload_pcts), 1) if offload_pcts else 0.0,
        "is_cpu_only_observed": (max(offload_pcts) == 0.0) if offload_pcts else True,
    }


def evaluate_profile_latency_gate(
    profile: str,
    candidate_top_k: int,
    candidate_num_ctx: int,
    measurement: dict[str, Any] | None,
    *,
    max_p95_ms: float = 30000.0,
    max_ram_mb: float | None = None,
) -> dict[str, Any]:
    """Gate raising RAG_TOP_K / OLLAMA_NUM_CTX strictly on real recorded hardware measurements."""
    base = CONSERVATIVE_PROFILES.get(profile, CONSERVATIVE_PROFILES["mid_32gb"])
    if measurement is None or measurement.get("status") != "EXECUTED":
        return {
            "profile": profile,
            "current_top_k": base["rag_top_k"],
            "current_num_ctx": base["ollama_num_ctx"],
            "candidate_top_k": candidate_top_k,
            "candidate_num_ctx": candidate_num_ctx,
            "decision": "NOT_RUN_ON_HARDWARE",
            "approved": False,
            "reason": "Sem medição executada em hardware físico — manter valores conservadores atuais.",
        }
    p95 = float(measurement.get("latency_p95_ms") or 0.0)
    peak_ram = float(measurement.get("peak_ram_mb") or 0.0)
    if p95 <= 0 or p95 > max_p95_ms:
        return {
            "profile": profile,
            "current_top_k": base["rag_top_k"],
            "current_num_ctx": base["ollama_num_ctx"],
            "candidate_top_k": candidate_top_k,
            "candidate_num_ctx": candidate_num_ctx,
            "latency_p95_ms": p95,
            "max_p95_ms": max_p95_ms,
            "decision": "KEEP_CONSERVATIVE",
            "approved": False,
            "reason": f"Latência p95 ({p95:.0f} ms) excede o limite ({max_p95_ms:.0f} ms) ou é inválida.",
        }
    if max_ram_mb is not None and peak_ram > max_ram_mb:
        return {
            "profile": profile,
            "current_top_k": base["rag_top_k"],
            "current_num_ctx": base["ollama_num_ctx"],
            "candidate_top_k": candidate_top_k,
            "candidate_num_ctx": candidate_num_ctx,
            "peak_ram_mb": peak_ram,
            "max_ram_mb": max_ram_mb,
            "decision": "KEEP_CONSERVATIVE",
            "approved": False,
            "reason": f"RAM máxima ({peak_ram:.0f} MB) excede o orçamento do perfil ({max_ram_mb:.0f} MB).",
        }
    return {
        "profile": profile,
        "current_top_k": base["rag_top_k"],
        "current_num_ctx": base["ollama_num_ctx"],
        "candidate_top_k": candidate_top_k,
        "candidate_num_ctx": candidate_num_ctx,
        "latency_p95_ms": p95,
        "peak_ram_mb": peak_ram,
        "decision": "APPROVED_FOR_INCREASE",
        "approved": True,
        "reason": "Medição física registada dentro do orçamento de latência e RAM.",
    }


def render_amalia_markdown(report: dict[str, Any]) -> str:
    lines = [
        "# AEGISBOX-LLM-001 — AMALIA-9B Hardware Benchmark Matrix",
        "",
        f"- **Gerado em:** `{report['generated_at']}`",
        f"- **Estado global:** `{report['overall_status']}`",
        f"- **Dataset:** `{report['dataset_total']}` perguntas ({report['question_count']} selecionadas)",
        f"- **Transporte:** `{report['transport']}`",
        f"- **Nota:** {report['honesty_note']}",
        "",
        "## Matriz Q4 vs Q5 · iGPU vs CPU",
        "",
        "| Célula | Modelo | Quant | Modo | Estado | tok/s | p50 (ms) | p95 (ms) | Peak RAM (MB) | Offload iGPU | Prec. Factual | Halluc. |",
        "|---|---|---|---|---|---:|---:|---:|---:|---:|---:|---:|",
    ]
    for cell in report["matrix"]:
        if cell["status"] != "EXECUTED":
            lines.append(
                f"| `{cell['cell_id']}` | `{cell['model']}` | `{cell['quant_label']}` | `{cell['accel_mode']}` | "
                f"**{cell['status']}** | — | — | — | — | — | — | — |"
            )
            continue
        s = cell["summary"]
        lines.append(
            f"| `{cell['cell_id']}` | `{cell['model']}` | `{cell['quant_label']}` | `{cell['accel_mode']}` | "
            f"EXECUTED ({s['questions_run']}q) | {s['tokens_per_sec']:.2f} | {s['latency_p50_ms']:.0f} | "
            f"{s['latency_p95_ms']:.0f} | {s['peak_ram_mb']:.0f} | {s['igpu_offload_pct']:.1f}% | "
            f"{s['factual_precision']*100:.1f}% | {s['hallucination_rate']*100:.1f}% |"
        )
    lines.extend([
        "",
        "## Latency Gate — Perfis 32 GB / 64 GB (`RAG_TOP_K` / `OLLAMA_NUM_CTX`)",
        "",
        "| Perfil | Atual (top_k / num_ctx) | Candidato | Decisão | Motivo |",
        "|---|---|---|---|---|",
    ])
    for gate in report["profile_gates"]:
        lines.append(
            f"| `{gate['profile']}` | `{gate['current_top_k']} / {gate['current_num_ctx']}` | "
            f"`{gate['candidate_top_k']} / {gate['candidate_num_ctx']}` | **{gate['decision']}** | {gate['reason']} |"
        )
    lines.extend([
        "",
        "## Comando para Execução no Hardware Físico Linux",
        "",
        "```bash",
        report["repro_command"],
        "```",
        "",
    ])
    return "\n".join(lines)


def _not_run_cell(spec: dict[str, Any], reason: str) -> dict[str, Any]:
    return {
        **spec,
        "status": "NOT_RUN_ON_HARDWARE",
        "reason": reason,
    }


def run_benchmark(
    *,
    dataset_path: Path,
    ollama_url: str,
    docker_container: str | None,
    q4_model: str,
    q5_model: str,
    q8_model: str,
    include_q8: bool,
    limit: int,
    num_ctx: int,
    check_only: bool,
) -> dict[str, Any]:
    dataset = json.loads(dataset_path.read_text(encoding="utf-8"))
    corpus = {doc["id"]: doc for doc in dataset["corpus"]}
    questions = stratified_sample(dataset["questions"], limit)
    specs = build_benchmark_matrix(
        q4_model=q4_model,
        q5_model=q5_model,
        q8_model=q8_model,
        include_q8=include_q8,
    )
    repro_cmd = (
        f"python3 benchmarks/aegisbox_llm_001/run_amalia_hardware_benchmark.py "
        f"--ollama-url http://127.0.0.1:11434 --q4-model {q4_model} --q5-model {q5_model} "
        f"--num-ctx {num_ctx}" + (" --include-q8" if include_q8 else "")
    )
    transport_label = f"docker:{docker_container}" if docker_container else ollama_url
    matrix_results: list[dict[str, Any]] = []

    if check_only:
        reason = "Modo --check-only: nenhuma execução em hardware físico solicitada; métricas não simuladas."
        matrix_results = [_not_run_cell(s, reason) for s in specs]
    else:
        transport = OllamaTransport(ollama_url=ollama_url, docker_container=docker_container)
        try:
            tags_resp = transport.request_json("GET", "/api/tags", timeout=15)
            installed_map = {item["name"]: item for item in (tags_resp.get("models") or []) if item.get("name")}
        except Exception as exc:
            reason = f"Ollama inacessível ({type(exc).__name__}: {str(exc)[:180]}). Sem simulação."
            matrix_results = [_not_run_cell(s, reason) for s in specs]
            installed_map = None

        if installed_map is not None:
            for spec in specs:
                tag_meta = installed_map.get(spec["model"]) or installed_map.get(f"{spec['model']}:latest")
                if not tag_meta:
                    matrix_results.append(
                        _not_run_cell(spec, f"Modelo '{spec['model']}' não instalado em Ollama /api/tags.")
                    )
                    continue
                latencies_ms: list[float] = []
                eval_samples: list[tuple[int, int]] = []
                ps_samples: list[dict[str, Any]] = []
                host_ram_samples: list[float] = []
                per_question: list[dict[str, Any]] = []
                cat_buckets: dict[str, list[dict[str, Any]]] = defaultdict(list)
                cell_error: str | None = None

                for q in questions:
                    ctx_blocks = [
                        f"[{corpus[did]['id']}] ({corpus[did]['title']} · {corpus[did]['language']}):\n{corpus[did]['content']}"
                        for did in q["doc_ids"]
                    ]
                    user_prompt = "DOCUMENTOS:\n" + "\n\n---\n\n".join(ctx_blocks) + f"\n\nPERGUNTA:\n{q['question']}"
                    payload = {
                        "model": spec["model"],
                        "stream": False,
                        "messages": [
                            {"role": "system", "content": SYSTEM_PROMPT},
                            {"role": "user", "content": user_prompt},
                        ],
                        "options": {
                            "num_ctx": num_ctx,
                            "num_predict": 384,
                            "temperature": 0.1,
                            "num_gpu": spec["num_gpu"],
                        },
                    }
                    t0 = time.perf_counter()
                    try:
                        resp = transport.request_json("POST", "/api/chat", payload, timeout=240)
                    except Exception as exc:
                        cell_error = f"{type(exc).__name__}: {str(exc)[:300]}"
                        break
                    elapsed_ms = (time.perf_counter() - t0) * 1000.0
                    latencies_ms.append(elapsed_ms)
                    eval_samples.append((int(resp.get("eval_count") or 0), int(resp.get("eval_duration") or 0)))

                    try:
                        ps_resp = transport.request_json("GET", "/api/ps", timeout=15)
                        for pm in ps_resp.get("models") or []:
                            if pm.get("name") in (spec["model"], f"{spec['model']}:latest"):
                                ps_samples.append(pm)
                    except Exception:
                        pass
                    host_mb = read_host_used_ram_mb()
                    if host_mb is not None:
                        host_ram_samples.append(host_mb)

                    answer = ((resp.get("message") or {}).get("content") or "").strip()
                    metrics = score_answer(answer, q)
                    row = {"id": q["id"], "category": q["category"], "latency_ms": round(elapsed_ms, 1), **metrics}
                    per_question.append(row)
                    cat_buckets[q["category"]].append(row)

                if cell_error is not None:
                    matrix_results.append({
                        **spec,
                        "status": "ERROR_OR_TIMEOUT",
                        "questions_completed": len(per_question),
                        "error": cell_error,
                    })
                    continue

                telemetry = compute_telemetry_summary(
                    latencies_ms=latencies_ms,
                    eval_samples=eval_samples,
                    ps_samples=ps_samples,
                    host_ram_samples_mb=host_ram_samples or None,
                )
                unans_rows = [r for r in per_question if q_is_unans(dataset["questions"], r["id"])]
                summary = {
                    "questions_run": len(per_question),
                    "quantization_reported": classify_quantization(tag_meta),
                    "factual_precision": round(sum(r["factual_precision"] for r in per_question) / len(per_question), 4),
                    "citation_fidelity": round(sum(r["citation_fidelity"] for r in per_question) / len(per_question), 4),
                    "hallucination_rate": (
                        round(sum(1 for r in unans_rows if r["hallucinated"]) / len(unans_rows), 4)
                        if unans_rows else 0.0
                    ),
                    **telemetry,
                }
                matrix_results.append({
                    **spec,
                    "status": "EXECUTED",
                    "summary": summary,
                    "results": per_question,
                })

    executed_q5_igpu = next(
        (c for c in matrix_results if c["cell_id"] == "q5_k_m_igpu_offload" and c["status"] == "EXECUTED"),
        None,
    )
    executed_measurement = (
        {"status": "EXECUTED", **executed_q5_igpu["summary"]} if executed_q5_igpu else None
    )
    profile_gates = [
        evaluate_profile_latency_gate("mid_32gb", 8, 8192, executed_measurement, max_p95_ms=30000.0, max_ram_mb=14336.0),
        evaluate_profile_latency_gate("enterprise_64gb", 10, 16384, executed_measurement, max_p95_ms=25000.0, max_ram_mb=32768.0),
    ]
    overall_status = "EXECUTED" if any(c["status"] == "EXECUTED" for c in matrix_results) else "NOT_RUN_ON_HARDWARE"
    honesty_note = (
        "Benchmark NÃO executado em hardware físico (32/64 GB). Nenhum valor de tok/s, p50/p95 ou RAM foi simulado."
        if overall_status == "NOT_RUN_ON_HARDWARE"
        else "Resultados recolhidos diretamente de Ollama no equipamento alvo."
    )
    return {
        "decision_id": "AEGISBOX-LLM-001",
        "suite": "amalia_9b_hardware_matrix",
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "overall_status": overall_status,
        "honesty_note": honesty_note,
        "transport": transport_label,
        "dataset_total": len(dataset["questions"]),
        "question_count": len(questions),
        "num_ctx": num_ctx,
        "matrix": matrix_results,
        "profile_gates": profile_gates,
        "repro_command": repro_cmd,
    }


def q_is_unans(questions: list[dict[str, Any]], qid: str) -> bool:
    for q in questions:
        if q["id"] == qid:
            return bool(q.get("unanswerable", False))
    return False


def main() -> int:
    parser = argparse.ArgumentParser(description="AMALIA-9B 100q hardware benchmark (Q4 vs Q5, iGPU vs CPU).")
    parser.add_argument("--dataset", default=str(BENCH_DIR / "dataset_100q.json"))
    parser.add_argument("--ollama-url", default="http://127.0.0.1:11434")
    parser.add_argument("--docker-container", default="")
    parser.add_argument("--q4-model", default="amalia-9b:q4_k_m")
    parser.add_argument("--q5-model", default="amalia-9b:q5_k_m")
    parser.add_argument("--q8-model", default="amalia-9b:q8_0")
    parser.add_argument("--include-q8", action="store_true")
    parser.add_argument("--limit", type=int, default=0, help="0 = all 100 questions.")
    parser.add_argument("--num-ctx", type=int, default=4096)
    parser.add_argument("--check-only", action="store_true", help="Emit honest NOT_RUN_ON_HARDWARE status without running Ollama.")
    parser.add_argument("--output-dir", default=str(BENCH_DIR / "results"))
    args = parser.parse_args()

    report = run_benchmark(
        dataset_path=Path(args.dataset),
        ollama_url=args.ollama_url,
        docker_container=args.docker_container or None,
        q4_model=args.q4_model,
        q5_model=args.q5_model,
        q8_model=args.q8_model,
        include_q8=args.include_q8,
        limit=args.limit,
        num_ctx=args.num_ctx,
        check_only=args.check_only,
    )
    out_dir = Path(args.output_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    stem = "amalia_hardware_benchmark_status" if args.check_only else (
        f"amalia_hw_{datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ')}"
    )
    json_path = out_dir / f"{stem}.json"
    md_path = out_dir / f"{stem}.md"
    json_path.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    md_path.write_text(render_amalia_markdown(report), encoding="utf-8")
    print(json.dumps({
        "json": str(json_path),
        "markdown": str(md_path),
        "overall_status": report["overall_status"],
        "cells": [{"cell_id": c["cell_id"], "status": c["status"]} for c in report["matrix"]],
        "profile_gates": [{"profile": g["profile"], "decision": g["decision"]} for g in report["profile_gates"]],
    }, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
