#!/usr/bin/env python3
"""CLI runner for the AegisBox Golden RAG Evaluation Harness.

Modes:
- fixtures (default): runs the real `Upstream.ask()` pipeline with temporary SQLite Catalog + mock Ollama/RAG transport
  to verify retrieval wiring, citation precision, refusal detection, and severe/light grounding enforcement.
  Explicitly marks report as FIXTURE_MOCK_HARNESS (NOT hardware latency).
- live: queries a live AegisBox `talk_data` HTTP endpoint (`/v1/chat/completions`).
"""
from __future__ import annotations

import argparse
import asyncio
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import sys
import tempfile
import uuid

ROOT = Path(__file__).resolve().parents[2]
BACKEND_DIR = ROOT / "talk-to-data-integrado" / "talk-to-data-integrado" / "backend"
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

import httpx  # noqa: E402

from talk_to_data.catalog import Catalog, provision_catalog_schema  # noqa: E402
from talk_to_data.config import Settings  # noqa: E402
from talk_to_data.knowledge.rag_golden_eval import (  # noqa: E402
    evaluate_rag_golden_dataset,
    render_golden_eval_markdown,
    validate_golden_dataset,
)
from talk_to_data.upstream import Upstream  # noqa: E402


async def run_fixtures(dataset: dict, *, top_k: int) -> dict:
    corpus = list(dataset.get("corpus") or [])
    by_name = {d["name"]: d for d in corpus}
    by_id = {d["id"]: d for d in corpus}

    with tempfile.TemporaryDirectory(prefix="aegisbox_golden_") as tmp_dir:
        tmp = Path(tmp_dir)
        org_hex = "a" * 32
        settings = Settings(
            data_dir=tmp,
            librechat_url="http://api.local:3080",
            rag_url="http://rag.local:8000",
            ollama_url="http://ollama.local:11434",
            jwt_secret="j" * 32,
            service_key="b" * 32,
            org_id=org_hex,
            admin_ids=frozenset({"eval-admin"}),
            public_url="http://localhost:3290",
            librechat_public_url="http://localhost:3290",
            chat_model="amalia-9b",
            rag_top_k=top_k,
            edition="pt",
            strict_edition_models=True,
        )
        provision_catalog_schema(tmp, settings.namespace)
        catalog = Catalog(tmp, namespace=settings.namespace)
        try:
            doc_map: dict[str, dict] = {}
            for d in corpus:
                raw_bytes = d["content"].encode("utf-8")
                doc_id = uuid.uuid4().hex
                ext = Path(d["name"]).suffix.lower() or ".txt"
                digest = hashlib.sha256(raw_bytes).hexdigest()
                row = catalog.insert(doc_id, d["name"], ext, len(raw_bytes), digest, "eval-user", tenant_id=settings.namespace)
                catalog.set_document_scope(
                    doc_id,
                    scope=d.get("scope", "corporate"),
                    owner_user_id="eval-user",
                    tenant_id=settings.namespace,
                )
                catalog.set_status(doc_id, "ready", tenant_id=settings.namespace)
                row = catalog.get(doc_id, tenant_id=settings.namespace)
                doc_map[d["id"]] = row
                doc_map[d["name"]] = row

            current_q: dict = {}

            async def handler(request: httpx.Request) -> httpx.Response:
                if request.url.path == "/query_multiple":
                    if current_q.get("force_empty_retrieval"):
                        return httpx.Response(200, json=[])
                    hits = []
                    for ref in current_q.get("source_documents") or []:
                        meta_doc = by_name.get(ref) or by_id.get(ref)
                        if not meta_doc:
                            continue
                        cat_row = doc_map[meta_doc["name"]]
                        hits.append([
                            {"page_content": meta_doc["content"], "metadata": {"file_id": cat_row["id"], "page": 0}},
                            0.18,
                        ])
                    return httpx.Response(200, json=hits)
                if request.url.path == "/api/chat":
                    text = str(current_q.get("mock_llm_answer") or current_q.get("expected_answer") or "")
                    return httpx.Response(200, json={"message": {"content": text}})
                raise AssertionError(f"Unexpected fixture transport call: {request.url}")

            async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
                upstream = Upstream(settings, client, catalog)

                async def ask_fn(q: dict) -> dict:
                    nonlocal current_q
                    current_q = q
                    return await upstream.ask_with_metadata(
                        q["question"],
                        tenant_id=settings.namespace,
                        user_id="eval-user",
                    )

                return await evaluate_rag_golden_dataset(
                    dataset,
                    ask_fn,
                    top_k=top_k,
                    execution_mode="FIXTURE_MOCK_HARNESS",
                )
        finally:
            catalog.close()


async def run_live(dataset: dict, *, api_url: str, service_key: str, user_id: str, user_role: str, top_k: int) -> dict:
    base = api_url.rstrip("/")
    headers = {
        "Authorization": f"Bearer {service_key}",
        "X-TTD-User-ID": user_id,
        "X-TTD-User-Role": user_role,
    }
    async with httpx.AsyncClient(timeout=240) as client:
        async def ask_fn(q: dict) -> dict:
            resp = await client.post(
                f"{base}/v1/chat/completions",
                headers=headers,
                json={
                    "model": "cliente-dados:4b",
                    "stream": False,
                    "messages": [{"role": "user", "content": q["question"]}],
                },
            )
            resp.raise_for_status()
            payload = resp.json()
            content = (((payload.get("choices") or [{}])[0]).get("message") or {}).get("content") or ""
            return {
                "answer": content,
                "sources": payload.get("sources") or [],
                "grounding": payload.get("grounding") or {},
            }

        return await evaluate_rag_golden_dataset(
            dataset,
            ask_fn,
            top_k=top_k,
            execution_mode="LIVE_OLLAMA_RAG",
        )


def main() -> int:
    parser = argparse.ArgumentParser(description="Run AegisBox Golden RAG Evaluation Harness.")
    parser.add_argument(
        "--dataset",
        default=str(Path(__file__).resolve().parent / "fixtures_dataset.json"),
        help="Path to golden dataset JSON.",
    )
    parser.add_argument("--mode", choices=("fixtures", "live"), default="fixtures")
    parser.add_argument("--top-k", type=int, default=4)
    parser.add_argument("--api-url", default="http://127.0.0.1:8000", help="Live talk_data base URL (--mode live).")
    parser.add_argument("--service-key", default="", help="TTD_SERVICE_KEY for --mode live.")
    parser.add_argument("--user-id", default="eval-user")
    parser.add_argument("--user-role", default="USER")
    parser.add_argument(
        "--output-dir",
        default=str(Path(__file__).resolve().parent / "results"),
    )
    args = parser.parse_args()

    dataset = json.loads(Path(args.dataset).read_text(encoding="utf-8"))
    errors = validate_golden_dataset(dataset)
    if errors:
        print("Dataset inválido:\n- " + "\n- ".join(errors), file=sys.stderr)
        return 2

    if args.mode == "fixtures":
        report = asyncio.run(run_fixtures(dataset, top_k=args.top_k))
        stem = "golden_eval_fixtures_latest"
    else:
        if not args.service_key:
            print("--service-key é obrigatório em --mode live.", file=sys.stderr)
            return 2
        report = asyncio.run(
            run_live(
                dataset,
                api_url=args.api_url,
                service_key=args.service_key,
                user_id=args.user_id,
                user_role=args.user_role,
                top_k=args.top_k,
            )
        )
        stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
        stem = f"golden_eval_live_{stamp}"

    out_dir = Path(args.output_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    json_path = out_dir / f"{stem}.json"
    md_path = out_dir / f"{stem}.md"
    json_path.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    md_path.write_text(render_golden_eval_markdown(report), encoding="utf-8")
    print(json.dumps({
        "json": str(json_path),
        "markdown": str(md_path),
        "execution_mode": report["execution_mode"],
        "metrics": report["metrics"],
    }, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
