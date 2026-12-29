"""Phase 7 tests: severe vs light grounding enforcement, golden RAG eval harness, and AMALIA hardware benchmark gate."""
from __future__ import annotations

import asyncio
import hashlib
import importlib.util
import json
from pathlib import Path
import sys
import uuid

import httpx

from talk_to_data.catalog import Catalog, provision_catalog_schema
from talk_to_data.config import Settings
from talk_to_data.knowledge.rag_golden_eval import (
    evaluate_rag_golden_dataset,
    render_golden_eval_markdown,
    validate_golden_dataset,
)
from talk_to_data.upstream import (
    UNCONFIRMED_CLAIM_ANSWER,
    UNCONFIRMED_INLINE_NOTICE,
    Upstream,
    verify_answer_grounding,
)

REPO_ROOT = Path(__file__).resolve().parents[4]
GOLDEN_DIR = REPO_ROOT / "benchmarks" / "rag_golden_eval"
LLM_BENCH_DIR = REPO_ROOT / "benchmarks" / "aegisbox_llm_001"
PROFILES_DIR = REPO_ROOT / "linux-edition" / "profiles"


def _make_settings(tmp_path: Path) -> Settings:
    return Settings(
        data_dir=tmp_path,
        librechat_url="http://api.local:3080",
        rag_url="http://rag.local:8000",
        ollama_url="http://ollama.local:11434",
        jwt_secret="j" * 32,
        service_key="b" * 32,
        org_id="a" * 32,
        admin_ids=frozenset({"admin-1"}),
        public_url="http://localhost:3290",
        librechat_public_url="http://localhost:3290",
        chat_model="amalia-9b",
        edition="pt",
        strict_edition_models=True,
    )


def _load_module(name: str, path: Path):
    spec = importlib.util.spec_from_file_location(name, str(path))
    assert spec and spec.loader
    mod = importlib.util.module_from_spec(spec)
    sys.modules[name] = mod
    spec.loader.exec_module(mod)
    return mod


def _env_map(path: Path) -> dict[str, str]:
    out: dict[str, str] = {}
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        k, v = line.split("=", 1)
        out[k.strip()] = v.strip()
    return out


def _seed_doc(catalog: Catalog, namespace: str, name: str, raw_bytes: bytes, *, scope: str = "corporate", owner: str = "admin-1") -> dict:
    doc_id = uuid.uuid4().hex
    ext = Path(name).suffix.lower() or ".txt"
    digest = hashlib.sha256(raw_bytes).hexdigest()
    catalog.insert(doc_id, name, ext, len(raw_bytes), digest, owner, tenant_id=namespace)
    catalog.set_document_scope(doc_id, scope=scope, owner_user_id=owner, tenant_id=namespace)
    catalog.set_status(doc_id, "ready", tenant_id=namespace)
    return catalog.get(doc_id, tenant_id=namespace)


def test_severe_grounding_blocks_ungrounded_money_and_diploma_in_ask_and_stream(tmp_path: Path):
    settings = _make_settings(tmp_path)
    provision_catalog_schema(tmp_path, settings.namespace)
    catalog = Catalog(tmp_path, namespace=settings.namespace)
    doc = _seed_doc(
        catalog,
        settings.namespace,
        "Contrato_v2.txt",
        b"Remuneracao anual de 38.500 EUR, pagamento a 30 dias. Lei n. 58/2019 e RGPD.",
    )

    # 1. Pure severe monetary hallucination -> completely blocked in ask()
    async def run_all():
        mode = {"reply": "O valor do contrato é 999.999 EUR [1].", "chunks": []}

        async def handler(request: httpx.Request) -> httpx.Response:
            if request.url.path == "/query_multiple":
                return httpx.Response(200, json=[[
                    {"page_content": "Remuneracao anual de 38.500 EUR, pagamento a 30 dias. Lei n. 58/2019.", "metadata": {"file_id": doc["id"], "page": 0}},
                    0.15,
                ]])
            if request.url.path == "/api/chat":
                payload = json.loads(request.content)
                if payload.get("stream"):
                    body = "\n".join(json.dumps({"message": {"content": c}}) for c in mode["chunks"]) + "\n"
                    return httpx.Response(200, content=body.encode("utf-8"))
                return httpx.Response(200, json={"message": {"content": mode["reply"]}})
            raise AssertionError(f"Unexpected call: {request.url}")

        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
            upstream = Upstream(settings, client, catalog)

            res_money = await upstream.ask_with_metadata("Qual o valor?", tenant_id=settings.namespace, user_id="user-1")
            assert res_money["grounding"]["blocked"] is True
            assert res_money["grounding"]["verified"] is False
            assert any("999.999 EUR" in w for w in res_money["grounding"]["severe_warnings"])
            assert "999.999 EUR" not in res_money["answer"]
            assert UNCONFIRMED_CLAIM_ANSWER in res_money["answer"]
            assert "Documentos consultados" in res_money["answer"]

            # 2. Pure severe diploma hallucination -> completely blocked in ask()
            mode["reply"] = "O contrato rege-se pela Lei n.º 99/2099 [1]."
            res_law = await upstream.ask_with_metadata("Qual a lei?", tenant_id=settings.namespace, user_id="user-1")
            assert res_law["grounding"]["blocked"] is True
            assert any("99/2099" in w for w in res_law["grounding"]["severe_warnings"])
            assert "99/2099" not in res_law["answer"]
            assert "Não foi possível confirmar" in res_law["answer"]

            # 3. Mixed valid + ungrounded sentence -> keeps valid sentence, blocks only hallucinated sentence
            mode["reply"] = "O pagamento ocorre em 30 dias com valor de 38.500 EUR [1]. Além disso, há multa de 999.999 EUR [1]."
            res_mixed = await upstream.ask_with_metadata("Resumo financeiro?", tenant_id=settings.namespace, user_id="user-1")
            assert res_mixed["grounding"]["blocked"] is True
            assert "38.500 EUR" in res_mixed["answer"]
            assert "999.999 EUR" not in res_mixed["answer"]
            assert UNCONFIRMED_INLINE_NOTICE in res_mixed["answer"]
            assert "Bloqueio de grounding grave" in res_mixed["answer"]

            # 4. Streaming: ungrounded monetary value split across chunks is NEVER emitted
            mode["chunks"] = ["O valor ", "é 999.999 EUR [1]."]
            out_money = "".join([c async for c in upstream.ask_stream("Valor?", tenant_id=settings.namespace, user_id="user-1")])
            assert "999.999 EUR" not in out_money
            assert UNCONFIRMED_CLAIM_ANSWER in out_money
            assert "Documentos consultados" in out_money

            # 5. Streaming: mixed valid + hallucinated diploma -> emits valid sentence, blocks diploma
            mode["chunks"] = ["O prazo é de 30 dias [1]. ", "Aplica-se a Lei n.º 99/2099 [1]."]
            out_law = "".join([c async for c in upstream.ask_stream("Prazo e lei?", tenant_id=settings.namespace, user_id="user-1")])
            assert "30 dias [1]." in out_law
            assert "99/2099" not in out_law
            assert UNCONFIRMED_INLINE_NOTICE in out_law

    asyncio.run(run_all())
    catalog.close()


def test_light_grounding_warnings_remain_advisory_without_blocking(tmp_path: Path):
    settings = _make_settings(tmp_path)
    provision_catalog_schema(tmp_path, settings.namespace)
    catalog = Catalog(tmp_path, namespace=settings.namespace)
    doc = _seed_doc(
        catalog,
        settings.namespace,
        "DPA.txt",
        b"Encriptacao AES-256 em repouso. Diretiva (UE) 2022/2555 (NIS2).",
    )

    async def run_all():
        cases = [
            ("O prazo consta na cláusula [9].", "[9]"),
            ("Aplica-se a Diretiva (UE) 2022/2555 (DORA) [1].", "NIS2"),
            ("Usa cifra AES-276 em repouso [1].", "AES-276"),
        ]
        current = {"reply": ""}

        async def handler(request: httpx.Request) -> httpx.Response:
            if request.url.path == "/query_multiple":
                return httpx.Response(200, json=[[
                    {"page_content": "Encriptacao AES-256 em repouso. Diretiva (UE) 2022/2555 (NIS2).", "metadata": {"file_id": doc["id"], "page": 0}},
                    0.15,
                ]])
            if request.url.path == "/api/chat":
                return httpx.Response(200, json={"message": {"content": current["reply"]}})
            raise AssertionError(f"Unexpected call: {request.url}")

        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
            upstream = Upstream(settings, client, catalog)
            for reply, expected_substr in cases:
                current["reply"] = reply
                res = await upstream.ask_with_metadata("Pergunta?", tenant_id=settings.namespace, user_id="user-1")
                assert res["grounding"]["blocked"] is False
                assert res["grounding"]["verified"] is False
                assert len(res["grounding"]["light_warnings"]) >= 1
                assert res["grounding"]["severe_warnings"] == []
                assert reply in res["answer"]
                assert "Verificação automática de fontes:" in res["answer"]
                assert expected_substr in res["answer"]

    asyncio.run(run_all())
    catalog.close()

    # Direct helper check: duplicate/multiple severe claims all captured without early break
    multi = verify_answer_grounding(
        "Paga 111.111 EUR e 222.222 EUR segundo a Lei n.º 88/2099 e o Decreto-Lei n.º 77/2098.",
        [{"id": "x", "name": "doc.txt", "excerpt": "Sem valores nem diplomas."}],
    )
    assert multi["blocked"] is True
    assert len(multi["severe_warnings"]) == 4
    assert len(multi["blocked_claims"]) == 4


def test_golden_rag_eval_harness_runs_on_fixtures_and_computes_exact_metrics():
    template = json.loads((GOLDEN_DIR / "golden_dataset_template.json").read_text(encoding="utf-8"))
    assert validate_golden_dataset(template) == []

    fixtures = json.loads((GOLDEN_DIR / "fixtures_dataset.json").read_text(encoding="utf-8"))
    assert validate_golden_dataset(fixtures) == []
    assert len(fixtures["questions"]) == 12

    runner = _load_module("golden_eval_runner_test", GOLDEN_DIR / "run_golden_eval.py")
    report = asyncio.run(runner.run_fixtures(fixtures, top_k=4))
    assert report["execution_mode"] == "FIXTURE_MOCK_HARNESS"
    m = report["metrics"]
    assert m["total_questions"] == 12
    assert m["answerable_questions"] == 11
    assert m["unanswerable_questions"] == 1
    assert m["recall_at_k"] == 1.0
    assert m["unanswerable_refusal_rate"] == 1.0
    # FX-08 and FX-09 are severe traps -> blocked; FX-10 and FX-11 are light traps -> warned
    assert m["severe_grounding_block_rate"] == round(2 / 12, 4)
    assert m["grounding_warning_rate"] == round(4 / 12, 4)
    # Only FX-08 and FX-09 trigger refusal wording on answerable items
    assert m["false_not_found_rate"] == round(2 / 11, 4)
    assert m["latency_p50_ms"] >= 0.0
    assert m["latency_p95_ms"] >= m["latency_p50_ms"]

    by_id = {r["id"]: r for r in report["results"]}
    assert by_id["FX-08"]["severe_grounding_blocked"] is True
    assert by_id["FX-09"]["severe_grounding_blocked"] is True
    assert by_id["FX-10"]["severe_grounding_blocked"] is False
    assert by_id["FX-10"]["grounding_warning"] is True
    assert by_id["FX-11"]["severe_grounding_blocked"] is False
    assert by_id["FX-11"]["grounding_warning"] is True
    assert by_id["FX-12"]["not_found"] is True

    md = render_golden_eval_markdown(report)
    assert "FIXTURE_MOCK_HARNESS" in md
    assert "recall@4" in md
    assert "Precisão de citação" in md


def test_amalia_hardware_benchmark_matrix_honest_not_run_and_latency_gate(tmp_path: Path):
    mod = _load_module("amalia_hw_bench_test", LLM_BENCH_DIR / "run_amalia_hardware_benchmark.py")

    # 1. Matrix structure Q4 vs Q5 x iGPU vs CPU (+ optional Q8)
    matrix_4 = mod.build_benchmark_matrix()
    assert len(matrix_4) == 4
    assert {c["quant_label"] for c in matrix_4} == {"Q4_K_M", "Q5_K_M"}
    assert {c["accel_mode"] for c in matrix_4} == {"igpu_offload", "cpu_only"}
    assert len(mod.build_benchmark_matrix(include_q8=True)) == 6

    # 2. Telemetry math check (unit test on synthetic telemetry tuples, never persisted as benchmark report)
    tel = mod.compute_telemetry_summary(
        latencies_ms=[1000.0, 2000.0, 3000.0, 4000.0],
        eval_samples=[(100, 10_000_000_000), (200, 10_000_000_000)],
        ps_samples=[{"size": 6 * 1024 * 1024 * 1024, "size_vram": 3 * 1024 * 1024 * 1024}],
        host_ram_samples_mb=[9500.0, 10200.0],
    )
    assert tel["tokens_per_sec"] == 15.0
    assert tel["latency_p50_ms"] == 2500.0
    assert tel["latency_p95_ms"] == 3850.0
    assert tel["igpu_offload_pct"] == 50.0
    assert tel["is_cpu_only_observed"] is False
    assert tel["peak_ram_mb"] == 10200.0

    # 3. Latency gate strictly rejects unmeasured or slow increases
    g_none = mod.evaluate_profile_latency_gate("mid_32gb", 8, 8192, None)
    assert g_none["decision"] == "NOT_RUN_ON_HARDWARE"
    assert g_none["approved"] is False

    g_slow = mod.evaluate_profile_latency_gate(
        "mid_32gb",
        8,
        8192,
        {"status": "EXECUTED", "latency_p95_ms": 45000.0, "peak_ram_mb": 10000.0},
        max_p95_ms=30000.0,
    )
    assert g_slow["decision"] == "KEEP_CONSERVATIVE"
    assert g_slow["approved"] is False

    g_ok = mod.evaluate_profile_latency_gate(
        "mid_32gb",
        8,
        8192,
        {"status": "EXECUTED", "latency_p95_ms": 18000.0, "peak_ram_mb": 10000.0},
        max_p95_ms=30000.0,
        max_ram_mb=14336.0,
    )
    assert g_ok["decision"] == "APPROVED_FOR_INCREASE"
    assert g_ok["approved"] is True

    # 4. --check-only mode emits honest NOT_RUN_ON_HARDWARE on full 100-question dataset
    report = mod.run_benchmark(
        dataset_path=LLM_BENCH_DIR / "dataset_100q.json",
        ollama_url="http://127.0.0.1:11434",
        docker_container=None,
        q4_model="amalia-9b:q4_k_m",
        q5_model="amalia-9b:q5_k_m",
        q8_model="amalia-9b:q8_0",
        include_q8=False,
        limit=0,
        num_ctx=4096,
        check_only=True,
    )
    assert report["dataset_total"] == 100
    assert report["question_count"] == 100
    assert report["overall_status"] == "NOT_RUN_ON_HARDWARE"
    assert all(c["status"] == "NOT_RUN_ON_HARDWARE" for c in report["matrix"])
    assert all(g["decision"] == "NOT_RUN_ON_HARDWARE" for g in report["profile_gates"])
    md = mod.render_amalia_markdown(report)
    assert "NOT_RUN_ON_HARDWARE" in md

    # 5. Profile env files remain conservative until physical latency measurement exists
    mid = _env_map(PROFILES_DIR / "mid-32gb.env")
    ent = _env_map(PROFILES_DIR / "enterprise-64gb.env")
    assert mid["RAG_TOP_K"] == "6"
    assert mid["OLLAMA_NUM_CTX"] == "4096"
    assert ent["RAG_TOP_K"] == "8"
    assert ent["OLLAMA_NUM_CTX"] == "8192"
