"""Selective Curated Knowledge Base Importer (AegisBox v2.1 — Base Legal PT/UE).

Reads external sector KB repositories strictly read-only, filters out quarantine,
corrupted, unreadable, OCR-needed, and duplicate files using governance metadata,
enforces source-domain license provenance rules, and ingests selected sector packs
exclusively through the resource-aware AdaptiveIngestionEngine (zero rag_api overhead).
"""
from __future__ import annotations

import argparse
import asyncio
import csv
import hashlib
import json
import os
from pathlib import Path
import re
from typing import Any
from urllib.parse import urlparse
import uuid

import httpx

from ..catalog import Catalog
from ..config import Settings

OFFICIAL_PT_UE_DOMAINS: tuple[str, ...] = (
    "dre.pt",
    "diariodarepublica.pt",
    "eur-lex.europa.eu",
    "europa.eu",
    "cncs.gov.pt",
    "cnpd.pt",
    "act.gov.pt",
    "bportugal.pt",
    "base.gov.pt",
    "dgpj.justica.gov.pt",
    "justica.gov.pt",
    "dgaep.gov.pt",
    "portaldasfinancas.gov.pt",
    "seg-social.pt",
    "anacom.pt",
    "infarmed.pt",
    "dgs.pt",
    "dgeg.gov.pt",
    "dgav.pt",
    "apambiente.pt",
    "cmvm.pt",
    "asf.com.pt",
    "impic.pt",
    "erse.pt",
    "inpi.justica.gov.pt",
    "gov.pt",
)

SECTOR_PACKS: dict[str, tuple[str, ...]] = {
    "core_pt_eu": (
        "01_LEGAL_AND_JURISPRUDENCE",
        "04_CYBERSECURITY_AND_INFORMATION_SECURITY",
        "05_AI_DATA_PRIVACY_AND_DIGITAL_GOVERNANCE",
        "08_ACCOUNTING_TAX_AND_AUDIT",
        "09_PUBLIC_PROCUREMENT_AND_CONTRACTING",
        "10_LABOUR_HR_AND_OCCUPATIONAL_SAFETY",
        "90_CROSS_SECTOR_TEMPLATES_AND_BEST_PRACTICES",
    ),
    "cyber_privacy": (
        "04_CYBERSECURITY_AND_INFORMATION_SECURITY",
        "05_AI_DATA_PRIVACY_AND_DIGITAL_GOVERNANCE",
        "24_TELECOM_MEDIA_AND_DIGITAL_INFRASTRUCTURE",
        "90_CROSS_SECTOR_TEMPLATES_AND_BEST_PRACTICES",
    ),
    "health": (
        "02_HEALTH_AND_MEDICINE",
        "03_PHARMACEUTICALS_AND_MEDICAL_DEVICES",
        "05_AI_DATA_PRIVACY_AND_DIGITAL_GOVERNANCE",
    ),
    "finance": (
        "06_FINANCE_BANKING_AND_CAPITAL_MARKETS",
        "07_INSURANCE_AND_PENSIONS",
        "08_ACCOUNTING_TAX_AND_AUDIT",
    ),
    "energy": (
        "14_ENERGY_AND_UTILITIES",
        "15_ENVIRONMENT_CLIMATE_AND_WATER",
    ),
    "public_admin": (
        "09_PUBLIC_PROCUREMENT_AND_CONTRACTING",
        "21_PUBLIC_ADMINISTRATION_AND_OPEN_DATA",
        "22_SOCIAL_SERVICES_AND_HUMAN_RIGHTS",
    ),
    "agro": ("16_AGRICULTURE_FOOD_AND_VETERINARY",),
    "tourism": ("20_TOURISM_HOSPITALITY_AND_CULTURE",),
}

NOISY_HISTORICAL_RE = re.compile(
    r"(?:numeros[_ ].*justica|45[_ ]anos[_ ]de[_ ]relacoes|relacoes[_ ]internacionais|anuario|estatisticas[_ ]201[0-9]|folheto[_ ])",
    re.IGNORECASE,
)


def classify_source_license(source_url: str | None, sector: str) -> tuple[str, bool]:
    """Classify provenance & commercial redistribution eligibility cleanly."""
    if sector.startswith("90_CROSS_SECTOR_TEMPLATES"):
        return "REFERENCIA_INTERNA", True
    if not source_url:
        return "REVISAO_LICENCA", False
    host = (urlparse(str(source_url)).hostname or "").lower()
    if any(host == dom or host.endswith("." + dom) for dom in OFFICIAL_PT_UE_DOMAINS):
        return "OFICIAL_PT_UE", True
    return "REVISAO_LICENCA", False


def _sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        while True:
            block = handle.read(65536)
            if not block:
                break
            digest.update(block)
    return digest.hexdigest()


def _load_fase6_by_sha(gov_dir: Path) -> dict[str, dict[str, Any]]:
    by_sha: dict[str, dict[str, Any]] = {}
    jsonl_path = gov_dir / "FASE6_Metadata_Documentos.jsonl"
    if not jsonl_path.is_file():
        return by_sha
    for raw in jsonl_path.read_text(encoding="utf-8", errors="ignore").splitlines():
        line = raw.strip()
        if not line:
            continue
        try:
            item = json.loads(line)
        except ValueError:
            continue
        sha = str(item.get("SHA256") or "").strip().lower()
        if sha:
            by_sha[sha] = item
    return by_sha


def _load_quality_rows(gov_dir: Path) -> dict[tuple[str, str], dict[str, str]]:
    out: dict[tuple[str, str], dict[str, str]] = {}
    csv_path = gov_dir / "FASE7_Qualidade_Documentos.csv"
    if not csv_path.is_file():
        return out
    with csv_path.open("r", encoding="utf-8", errors="ignore", newline="") as handle:
        for row in csv.DictReader(handle):
            pasta = str(row.get("pasta") or "").strip()
            fich = str(row.get("ficheiro") or "").strip()
            if pasta and fich:
                out[(pasta, fich)] = row
    return out


def curate_kb(
    kb_root: Path | str,
    *,
    sectors: list[str] | tuple[str, ...] | None = None,
    pack: str | None = None,
    max_file_bytes: int | None = None,
    include_unverified_licenses: bool = False,
    clean_historical_noise: bool = True,
    max_files: int | None = None,
) -> dict[str, Any]:
    """Audit and curate eligible read-only reference files from AegisBox KB."""
    root = Path(kb_root)
    if not root.is_dir():
        raise FileNotFoundError(f"Diretório KB não encontrado: {root}")

    gov_dir = root / "00_GOVERNANCE_AND_METADATA"
    meta_by_sha = _load_fase6_by_sha(gov_dir)
    quality_map = _load_quality_rows(gov_dir)

    allowed_sectors: set[str] | None = None
    if pack:
        if pack not in SECTOR_PACKS:
            raise ValueError(f"Pacote setorial desconhecido: {pack}")
        allowed_sectors = set(SECTOR_PACKS[pack])
    if sectors:
        allowed_sectors = set(sectors) if allowed_sectors is None else allowed_sectors.union(sectors)

    selected: list[dict[str, Any]] = []
    excluded_counts: dict[str, int] = {
        "quarantine_or_governance": 0,
        "sector_filtered": 0,
        "corrupt_or_unreadable": 0,
        "needs_ocr": 0,
        "duplicate_sha256": 0,
        "unverified_license": 0,
        "historical_noise": 0,
        "size_limit": 0,
    }
    needs_ocr_files: list[str] = []
    seen_hashes: set[str] = set()

    for dir_path in sorted(p for p in root.iterdir() if p.is_dir()):
        folder = dir_path.name
        if folder.startswith("00_") or folder.startswith("99_"):
            excluded_counts["quarantine_or_governance"] += sum(1 for f in dir_path.rglob("*") if f.is_file())
            continue
        if allowed_sectors is not None and folder not in allowed_sectors:
            excluded_counts["sector_filtered"] += sum(1 for f in dir_path.rglob("*") if f.is_file())
            continue

        is_templates = folder.startswith("90_")
        files = sorted(
            (f for f in dir_path.rglob("*") if f.is_file() and f.suffix.lower() in (".pdf", ".md", ".txt") and not f.name.startswith("00_INDEX")),
            key=lambda p: p.stat().st_size,
        )
        for file_path in files:
            q_row = quality_map.get((folder, file_path.name))
            if not is_templates and q_row is not None:
                if q_row.get("quarentena") == "True":
                    excluded_counts["quarantine_or_governance"] += 1
                    continue
                if q_row.get("provavel_ocr") == "True":
                    excluded_counts["needs_ocr"] += 1
                    needs_ocr_files.append(f"{folder}/{file_path.name}")
                    continue
                if q_row.get("header_ok") != "True" or q_row.get("legivel") != "True" or q_row.get("tem_texto") != "True":
                    excluded_counts["corrupt_or_unreadable"] += 1
                    continue

            size_bytes = file_path.stat().st_size
            if size_bytes <= 0 or (max_file_bytes is not None and size_bytes > max_file_bytes):
                excluded_counts["size_limit"] += 1
                continue

            if clean_historical_noise and NOISY_HISTORICAL_RE.search(file_path.name):
                excluded_counts["historical_noise"] += 1
                continue

            digest = _sha256_file(file_path)
            if digest in seen_hashes:
                excluded_counts["duplicate_sha256"] += 1
                continue

            f6 = meta_by_sha.get(digest) or {}
            source_url = f6.get("source_url")
            classification, commercial_ok = classify_source_license(source_url, folder)
            if not commercial_ok and not include_unverified_licenses:
                excluded_counts["unverified_license"] += 1
                continue

            seen_hashes.add(digest)
            selected.append(
                {
                    "path": str(file_path),
                    "relative_path": f"{folder}/{file_path.relative_to(dir_path).as_posix()}",
                    "name": file_path.name,
                    "extension": file_path.suffix.lower(),
                    "size": size_bytes,
                    "sha256": digest,
                    "sector": folder,
                    "classification": classification,
                    "source_url": source_url or "",
                    "language": f6.get("language") or "pt",
                    "issuing_authority": f6.get("issuing_authority") or ("AegisBox Interna" if is_templates else "desconhecida"),
                }
            )
            if max_files is not None and len(selected) >= max_files:
                break
        if max_files is not None and len(selected) >= max_files:
            break

    return {
        "kb_root": str(root),
        "selected_count": len(selected),
        "selected_bytes": sum(item["size"] for item in selected),
        "excluded_counts": excluded_counts,
        "needs_ocr_sample": needs_ocr_files[:25],
        "selected": selected,
    }


async def ingest_curated_reference_pack(
    *,
    catalog: Catalog,
    adaptive_engine: Any,
    tenant_id: str,
    curated: dict[str, Any],
    actor_id: str = "kb_reference_importer",
    http_client: Any | None = None,
    generate_embeddings: bool = True,
) -> dict[str, Any]:
    """Ingest curated Base Legal PT/UE docs via AdaptiveIngestionEngine without calling rag_api."""
    inserted = 0
    reused_or_skipped = 0
    failed: list[dict[str, str]] = []
    chunks_created = 0
    emb_generated = 0
    emb_reused = 0
    cat_tid = tenant_id if getattr(catalog, "multi_tenant", False) else None

    for item in curated.get("selected", []):
        digest = item["sha256"]
        existing_id = catalog.by_hash(digest, tenant_id=cat_tid)
        file_path = Path(item["path"])
        raw_bytes = file_path.read_bytes()

        if existing_id:
            row = catalog.get(existing_id, tenant_id=cat_tid)
            identifier = existing_id
            catalog.set_document_scope(
                identifier,
                scope="reference",
                owner_user_id=None,
                sector=item["sector"],
                classification=item["classification"],
                tenant_id=cat_tid,
            )
        else:
            identifier = uuid.uuid4().hex
            dest_path = catalog.path({"id": identifier, "namespace": tenant_id, "extension": item["extension"]}, tenant_id=cat_tid)
            tmp_path = dest_path.with_suffix(".part")
            with tmp_path.open("xb") as handle:
                handle.write(raw_bytes)
                handle.flush()
                os.fsync(handle.fileno())
            os.replace(tmp_path, dest_path)
            catalog.insert(identifier, item["name"], item["extension"], item["size"], digest, actor_id, tenant_id=cat_tid)
            catalog.set_document_scope(
                identifier,
                scope="reference",
                owner_user_id=None,
                sector=item["sector"],
                classification=item["classification"],
                tenant_id=cat_tid,
            )
            inserted += 1

        try:
            catalog.set_status(identifier, "processing", tenant_id=cat_tid)
            res = await adaptive_engine.ingest_bytes(
                tenant_id=tenant_id,
                document_id=identifier,
                filename=item["name"],
                extension=item["extension"],
                raw_bytes=raw_bytes,
                source_url=item.get("source_url") or "",
                priority=4,
                actor_id=actor_id,
                generate_embeddings=generate_embeddings,
                sync_kg=False,
                respect_backpressure=False,
                http_client=http_client,
            )
            catalog.set_status(identifier, "ready", expected="processing", tenant_id=cat_tid)
            if res.get("idempotent_skip"):
                reused_or_skipped += 1
            chunks_created += int(res.get("chunks_created") or 0)
            emb_generated += int(res.get("embeddings_generated") or 0)
            emb_reused += int(res.get("embeddings_reused") or 0)
        except Exception as exc:
            catalog.set_status(identifier, "error", str(exc)[:300], expected="processing", tenant_id=cat_tid)
            failed.append({"name": item["name"], "error": str(exc)[:200]})

    return {
        "selected": curated.get("selected_count", 0),
        "inserted_new": inserted,
        "idempotent_skips": reused_or_skipped,
        "chunks_created": chunks_created,
        "embeddings_generated": emb_generated,
        "embeddings_reused": emb_reused,
        "failed_count": len(failed),
        "failed": failed,
    }


def main(argv: list[str] | None = None) -> int:
    """CLI entrypoint for read-only curation and batch ingestion into AegisBox POD."""
    parser = argparse.ArgumentParser(
        description="Curadoria e ingestão em lote da Base Legal PT/UE (read-only na origem)."
    )
    parser.add_argument("--kb-root", required=True, help="Caminho da pasta AegisBox_Knowledge_Base_Completa")
    parser.add_argument(
        "--pack",
        default="core_pt_eu",
        help=f"Pacote setorial ({', '.join(sorted(SECTOR_PACKS))}, ou 'all' para todos os 25 setores + 90_)",
    )
    parser.add_argument(
        "--sectors",
        default="",
        help="Lista de pastas separada por vírgula (ex: 01_LEGAL_AND_JURISPRUDENCE,05_AI_DATA_PRIVACY_AND_DIGITAL_GOVERNANCE)",
    )
    parser.add_argument("--max-files", type=int, default=None, help="Limite máximo de ficheiros a selecionar")
    parser.add_argument("--max-file-mb", type=float, default=15.0, help="Limite máximo por ficheiro em MB (omissão: 15)")
    parser.add_argument("--include-unverified-licenses", action="store_true", help="Incluir documentos sem domínio oficial verificado")
    parser.add_argument("--keep-historical-noise", action="store_true", help="Não filtrar boletins/anuários históricos")
    parser.add_argument("--dry-run", action="store_true", help="Apenas auditar e listar seleção sem escrever na base de dados")
    parser.add_argument("--no-embeddings", action="store_true", help="Gerar chunks sem chamar Ollama embeddings")
    parser.add_argument("--actor-id", default="kb_reference_importer", help="Identificador de auditoria")
    parser.add_argument("--report-out", default="", help="Ficheiro JSON opcional para guardar o relatório completo")
    args = parser.parse_args(argv)

    sectors_arg = [s.strip() for s in args.sectors.split(",") if s.strip()] if args.sectors.strip() else None
    pack_arg: str | None = None if (args.pack.strip().lower() == "all" or sectors_arg) else args.pack.strip()
    max_file_bytes = int(args.max_file_mb * 1024 * 1024) if args.max_file_mb and args.max_file_mb > 0 else None

    curated = curate_kb(
        args.kb_root,
        sectors=sectors_arg,
        pack=pack_arg,
        max_file_bytes=max_file_bytes,
        include_unverified_licenses=bool(args.include_unverified_licenses),
        clean_historical_noise=not args.keep_historical_noise,
        max_files=args.max_files,
    )

    if args.dry_run:
        sector_counts: dict[str, int] = {}
        for item in curated["selected"]:
            sector_counts[item["sector"]] = sector_counts.get(item["sector"], 0) + 1
        summary = {
            "mode": "dry_run",
            "kb_root": curated["kb_root"],
            "pack": "all" if pack_arg is None and not sectors_arg else (sectors_arg or pack_arg),
            "selected_count": curated["selected_count"],
            "selected_mb": round(curated["selected_bytes"] / (1024 * 1024), 2),
            "excluded_counts": curated["excluded_counts"],
            "by_sector": dict(sorted(sector_counts.items())),
        }
        if args.report_out.strip():
            Path(args.report_out.strip()).write_text(json.dumps({**summary, **curated}, ensure_ascii=False, indent=2), encoding="utf-8")
        print(json.dumps(summary, ensure_ascii=False, indent=2))
        return 0

    from ..aegisbox.db import SecurityRepository
    from .adaptive_ingestion import AdaptiveIngestionEngine
    from .embedding_manager import EmbeddingManager
    from .repository import KnowledgeRepository
    from .resource_manager import ResourceManager

    settings = Settings.from_env()
    if settings.read_only_mode:
        raise RuntimeError("Não é possível executar ingestão em modo AEGISBOX_READ_ONLY_MODE=true.")

    catalog = Catalog(
        settings.data_dir,
        settings.namespace,
        multi_tenant=getattr(settings, "tenancy_mode", "single-tenant") == "multi-tenant",
        read_only=False,
    )
    repo = SecurityRepository(
        dsn=settings.aegisbox_db_dsn,
        sqlite_path=None if settings.aegisbox_db_dsn else (settings.data_dir / "aegisbox_security.sqlite3"),
        default_tenant_id=settings.namespace,
        read_only=False,
    )
    knowledge_repo = KnowledgeRepository(
        dsn=settings.aegisbox_db_dsn,
        sqlite_path=None if settings.aegisbox_db_dsn else (settings.data_dir / "aegisbox_knowledge.sqlite3"),
        read_only=False,
    )

    async def _run() -> dict[str, Any]:
        async with httpx.AsyncClient(
            follow_redirects=False,
            trust_env=False,
            timeout=60,
            limits=httpx.Limits(max_connections=8, max_keepalive_connections=4),
        ) as client:
            rm = ResourceManager(security_repo=repo, default_profile=settings.adaptive_ingestion_profile)
            em = EmbeddingManager(
                repo=knowledge_repo,
                ollama_url=settings.ollama_url,
                model_id=settings.embedding_model,
                http_client=client,
            )
            engine = AdaptiveIngestionEngine(
                knowledge_repo=knowledge_repo,
                embedding_manager=em,
                resource_manager=rm,
                security_repo=repo,
                catalog=catalog,
                settings=settings,
            )
            return await ingest_curated_reference_pack(
                catalog=catalog,
                adaptive_engine=engine,
                tenant_id=settings.namespace,
                curated=curated,
                actor_id=args.actor_id,
                http_client=client,
                generate_embeddings=not args.no_embeddings,
            )

    try:
        result = asyncio.run(_run())
    finally:
        knowledge_repo.close()
        repo.close()
        catalog.close()

    output = {
        "mode": "ingest",
        "kb_root": curated["kb_root"],
        "excluded_counts": curated["excluded_counts"],
        **result,
    }
    if args.report_out.strip():
        Path(args.report_out.strip()).write_text(json.dumps(output, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps(output, ensure_ascii=False, indent=2))
    return 0 if result["failed_count"] == 0 else 1


if __name__ == "__main__":
    raise SystemExit(main())
