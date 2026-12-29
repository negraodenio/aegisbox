# -*- coding: utf-8 -*-
"""
AegisBox Europe v2.2.0 — Construtor Reprodutível do Bundle Offline para VM Debian 13.

Executa:
  1. Constrói as 3 imagens v2.2.0 (librechat, talk-to-data/migrations, scanner-worker)
     e aplica tags explícitas offline em ollama e rag_api (sem alterar volumes nem caches).
  2. Descarrega os 5 pacotes .deb oficiais do Docker Engine para Debian 13 (trixie, amd64)
     e verifica o SHA-256 oficial contra o índice `Packages`.
  3. Exporta as 8 imagens via streaming `docker save | gzip` (zero ficheiro .tar descomprimido).
  4. Copia configs, licença Apache 2.0, guias e scripts (forçando LF nos .sh).
  5. Gera MANIFEST-v2.2.0.json e SHA256SUMS.txt cobrindo TODOS os ficheiros do bundle.
  6. Verifica espaço livre em disco; cria `aegisbox-vm-bundle-v2.2.0.tar.gz` + `.sha256`,
     valida o arquivo final e remove a pasta temporária `stage/`.
"""
from __future__ import annotations

import argparse
import gzip
import hashlib
import json
import os
import shutil
import subprocess
import tarfile
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import requests

REPO = Path(__file__).resolve().parents[1]
VERSION = "2.2.0"
BUNDLE_NAME = f"aegisbox-vm-bundle-v{VERSION}"

# Upstream pinned references (must match compose.linux.yaml)
OLLAMA_UPSTREAM = "ollama/ollama:0.40.18@sha256:1cabd20e1762a7a8444bf4a7110b346d923cd77ab6c97c984434140638c913ec"
RAG_UPSTREAM = "registry.librechat.ai/librechat-ai/librechat-rag-api-dev-lite@sha256:31944d50e1e4dc5ad8ff38efcfadc022bac8e3dbd108c802db646a534f5236e9"

EXPORT_IMAGES = [
    "mongo:8.0.20",
    "pgvector/pgvector:0.8.0-pg15-trixie",
    "ollama/ollama:0.40.18",
    "registry.librechat.ai/librechat-ai/librechat-rag-api-dev-lite:aegisbox-2.2.0",
    "aegisbox-librechat:2.2.0",
    "aegisbox-talk-to-data:2.2.0",
    "aegisbox-scanner-worker:2.2.0",
    "aegisbox-migrations:2.2.0",
    "caddy:2.8.4-alpine",
]

DOCKER_DEBS_NEEDED = (
    "containerd.io",
    "docker-ce",
    "docker-ce-cli",
    "docker-buildx-plugin",
    "docker-compose-plugin",
)


def run(cmd: list[str], *, cwd: Path | None = None, check: bool = True) -> subprocess.CompletedProcess:
    print(f"$ {' '.join(cmd)}", flush=True)
    return subprocess.run(cmd, cwd=str(cwd) if cwd else None, check=check)


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def free_gb(path: Path) -> float:
    return shutil.disk_usage(str(path)).free / (1024 ** 3)


def ensure_images(skip_build: bool = False) -> list[dict[str, Any]]:
    if not skip_build:
        print("[1/6] A construir imagens v2.2.0 (sem alterar volumes nem caches)...")
        run(["docker", "build", "-t", f"aegisbox-librechat:{VERSION}", "-f", "librechat-integration/Dockerfile", "librechat-integration"], cwd=REPO)
        run(["docker", "build", "--build-arg", f"AEGISBOX_RELEASE_VERSION={VERSION}", "-t", f"aegisbox-talk-to-data:{VERSION}", "-f", "backend/Dockerfile", "backend"], cwd=REPO)
        run(["docker", "tag", f"aegisbox-talk-to-data:{VERSION}", f"aegisbox-migrations:{VERSION}"])
        run(["docker", "build", "--build-arg", f"AEGISBOX_RELEASE_VERSION={VERSION}", "-t", f"aegisbox-scanner-worker:{VERSION}", "-f", "backend/Dockerfile.scanner", "backend"], cwd=REPO)

    # Tag pinned upstream images with clean offline tags (docker load restores RepoTags, not RepoDigests)
    def tag_by_id_or_ref(upstream_ref: str, target_tag: str) -> None:
        short_id = upstream_ref.split("@sha256:")[1][:12]
        chk = subprocess.run(["docker", "image", "inspect", target_tag], capture_output=True)
        if chk.returncode == 0:
            return
        for cand in (upstream_ref, short_id):
            t = subprocess.run(["docker", "tag", cand, target_tag], capture_output=True)
            if t.returncode == 0:
                return
        raise RuntimeError(f"Não foi possível aplicar tag {target_tag} a partir de {upstream_ref}")

    tag_by_id_or_ref(OLLAMA_UPSTREAM, "ollama/ollama:0.40.18")
    tag_by_id_or_ref(RAG_UPSTREAM, f"registry.librechat.ai/librechat-ai/librechat-rag-api-dev-lite:aegisbox-{VERSION}")

    meta_list = []
    for ref in EXPORT_IMAGES:
        out = subprocess.check_output(
            ["docker", "image", "inspect", "--format", "{{json .}}", ref],
            text=True,
        )
        obj = json.loads(out)
        meta_list.append({
            "tag": ref,
            "id": obj.get("Id"),
            "repo_digests": obj.get("RepoDigests") or [],
            "size_bytes": obj.get("Size"),
            "architecture": obj.get("Architecture"),
            "os": obj.get("Os"),
        })
    return meta_list


def download_debian13_docker_debs(debs_dir: Path) -> list[dict[str, Any]]:
    print("[2/6] A descarregar pacotes .deb oficiais do Docker para Debian 13 (trixie/amd64)...")
    debs_dir.mkdir(parents=True, exist_ok=True)
    idx_url = "https://download.docker.com/linux/debian/dists/trixie/stable/binary-amd64/Packages"
    r = requests.get(idx_url, timeout=30)
    r.raise_for_status()

    latest: dict[str, dict[str, str]] = {}
    for block in r.text.strip().split("\n\n"):
        d: dict[str, str] = {}
        for line in block.splitlines():
            if ": " in line:
                k, v = line.split(": ", 1)
                d[k] = v.strip()
        pkg = d.get("Package", "")
        if pkg in DOCKER_DEBS_NEEDED:
            latest[pkg] = d  # Packages index ends with latest release

    downloaded = []
    for pkg in DOCKER_DEBS_NEEDED:
        info = latest.get(pkg)
        if not info:
            raise RuntimeError(f"Pacote {pkg} não encontrado no índice oficial Debian 13 Docker.")
        rel = info["Filename"]
        expected_sha = info["SHA256"].lower()
        fname = Path(rel).name
        dest = debs_dir / fname
        url = f"https://download.docker.com/linux/debian/{rel}"
        print(f"  -> {fname} ({round(int(info['Size'])/1e6,1)} MB)", flush=True)
        with requests.get(url, stream=True, timeout=60) as dr:
            dr.raise_for_status()
            with dest.open("wb") as out:
                for chunk in dr.iter_content(chunk_size=262144):
                    if chunk:
                        out.write(chunk)
        actual_sha = sha256_file(dest)
        if actual_sha != expected_sha:
            dest.unlink(missing_ok=True)
            raise RuntimeError(f"SHA-256 inválido em {fname}: {actual_sha} != {expected_sha}")
        downloaded.append({"package": pkg, "version": info["Version"], "file": fname, "sha256": actual_sha, "bytes": dest.stat().st_size})
    return downloaded


def stream_save_images_gzip(dest_gz: Path) -> None:
    print(f"[3/6] A exportar {len(EXPORT_IMAGES)} tags via streaming `docker save | gzip` -> {dest_gz.name} ...", flush=True)
    dest_gz.parent.mkdir(parents=True, exist_ok=True)
    t0 = time.perf_counter()
    # Deduplicate shared image IDs? Passing all EXPORT_IMAGES preserves all RepoTags cleanly without duplicating layers.
    proc = subprocess.Popen(["docker", "save", *EXPORT_IMAGES], stdout=subprocess.PIPE)
    assert proc.stdout is not None
    try:
        with gzip.open(dest_gz, "wb", compresslevel=5) as gz:
            while True:
                buf = proc.stdout.read(1024 * 1024)
                if not buf:
                    break
                gz.write(buf)
        rc = proc.wait()
        if rc != 0:
            raise RuntimeError(f"docker save falhou com código {rc}")
    finally:
        if proc.stdout:
            proc.stdout.close()
    dt = round(time.perf_counter() - t0, 1)
    print(f"[OK] {dest_gz.name}: {round(dest_gz.stat().st_size / (1024**3), 2)} GB em {dt}s", flush=True)


def copy_lf(src: Path, dst: Path) -> None:
    dst.parent.mkdir(parents=True, exist_ok=True)
    raw = src.read_bytes().replace(b"\r\n", b"\n")
    dst.write_bytes(raw)


def build_bundle(output_dir: Path, *, skip_build: bool = False, keep_stage: bool = False) -> None:
    output_dir.mkdir(parents=True, exist_ok=True)
    fg = free_gb(output_dir)
    print(f"[INFO] Espaço livre inicial em {output_dir}: {fg:.1f} GB", flush=True)
    if fg < 10.0:
        raise RuntimeError(f"Espaço livre insuficiente em {output_dir} ({fg:.1f} GB < 10 GB).")

    stage = output_dir / f"{BUNDLE_NAME}-stage"
    if stage.exists():
        shutil.rmtree(stage)
    stage.mkdir(parents=True)

    images_meta = ensure_images(skip_build=skip_build)
    debs_meta = download_debian13_docker_debs(stage / "debs")
    stream_save_images_gzip(stage / "images" / f"aegisbox-images-v{VERSION}.tar.gz")

    print("[4/6] A copiar compose, configs, licenças, guias e scripts (LF forçado nos .sh)...", flush=True)
    for rel in ("docker-compose.yml", ".env.example", "README-VM-PT.md"):
        copy_lf(REPO / "vm-bundle" / rel, stage / rel)
    copy_lf(REPO / "librechat.yaml", stage / "librechat.yaml")
    copy_lf(REPO / "Caddyfile", stage / "Caddyfile")
    copy_lf(REPO / "docs" / "VM-SETUP-HYPERV-VMWARE-VBOX-PT.md", stage / "VM-SETUP-HYPERV-VMWARE-VBOX-PT.md")
    copy_lf(REPO / "licenses" / "AMALIA-9B-APACHE-2.0.txt", stage / "licenses" / "AMALIA-9B-APACHE-2.0.txt")

    scripts_dst = stage / "scripts"
    scripts_dst.mkdir(parents=True, exist_ok=True)
    for sp in sorted((REPO / "vm-bundle" / "scripts").glob("*.sh")):
        copy_lf(sp, scripts_dst / sp.name)

    (stage / "models").mkdir(exist_ok=True)
    (stage / "scan-targets").mkdir(exist_ok=True)

    manifest = {
        "bundle": BUNDLE_NAME,
        "version": VERSION,
        "edition": "pt",
        "profile": "mid_32gb_vm_20_24gb",
        "created_at_utc": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "target_os": "Debian 13 (Trixie) Minimal x86_64",
        "models_external": [
            {
                "name": "AMALIA-9B-0626-DPO-Q5_K_M.gguf",
                "role": "default_32gb",
                "bytes": 6518168320,
                "sha256": "6a31fb0b1f631da4df693405d07f9f3c3244485d8c7961fe006f5c7acc5db308",
            },
            {
                "name": "AMALIA-9B-0626-DPO-Q4_K_M.gguf",
                "role": "light_vm_option",
                "bytes": 5582838528,
                "sha256": "86b8e576153638b3bb638dd1e774f64750226deab6f86ddc4307e95c0236bcad",
            },
            {
                "name": "bge-m3:567m",
                "role": "rag_embeddings_ollama",
                "note": "Via scripts/download-models.sh --pull-bgem3",
            },
        ],
        "docker_images": images_meta,
        "debian13_docker_debs": debs_meta,
    }
    (stage / "MANIFEST-v2.2.0.json").write_text(json.dumps(manifest, indent=2, ensure_ascii=False) + "\n", encoding="utf-8", newline="\n")
    (output_dir / "MANIFEST-v2.2.0.json").write_text(json.dumps(manifest, indent=2, ensure_ascii=False) + "\n", encoding="utf-8", newline="\n")

    # Generate SHA256SUMS.txt covering every file in stage/
    print("[5/6] A gerar SHA256SUMS.txt de todos os artefactos do bundle...", flush=True)
    sums_lines = []
    for p in sorted(stage.rglob("*")):
        if not p.is_file() or p.name == "SHA256SUMS.txt":
            continue
        rel = p.relative_to(stage).as_posix()
        sums_lines.append(f"{sha256_file(p)}  {rel}")
    (stage / "SHA256SUMS.txt").write_text("\n".join(sums_lines) + "\n", encoding="utf-8", newline="\n")

    # Guard disk space before writing outer tar.gz
    images_gb = (stage / "images" / f"aegisbox-images-v{VERSION}.tar.gz").stat().st_size / (1024 ** 3)
    fg_now = free_gb(output_dir)
    print(f"[INFO] images.tar.gz={images_gb:.2f} GB | espaço livre agora={fg_now:.2f} GB", flush=True)
    if fg_now < max(9.5, images_gb + 1.5):
        raise RuntimeError(
            f"GUARD_DISK_LOW: espaço livre ({fg_now:.2f} GB) insuficiente para empacotar tar.gz exterior "
            f"(precisa >= {max(9.5, images_gb + 1.5):.2f} GB). Pasta stage preservada em {stage}."
        )

    outer_tar = output_dir / f"{BUNDLE_NAME}.tar.gz"
    if outer_tar.exists():
        outer_tar.unlink()
    print(f"[6/6] A empacotar {outer_tar.name} (gzip nível 1 rápido)...", flush=True)
    t0 = time.perf_counter()
    with gzip.open(outer_tar, "wb", compresslevel=1) as gz:
        with tarfile.open(fileobj=gz, mode="w|") as tf:
            for p in sorted(stage.rglob("*")):
                arcname = f"{BUNDLE_NAME}/{p.relative_to(stage).as_posix()}"
                ti = tf.gettarinfo(str(p), arcname=arcname)
                if p.suffix == ".sh":
                    ti.mode = 0o755
                if p.is_file():
                    with p.open("rb") as f:
                        tf.addfile(ti, f)
                else:
                    tf.addfile(ti)

    outer_sha = sha256_file(outer_tar)
    (output_dir / f"{BUNDLE_NAME}.tar.gz.sha256").write_text(f"{outer_sha}  {outer_tar.name}\n", encoding="utf-8", newline="\n")
    dt = round(time.perf_counter() - t0, 1)
    size_gb = round(outer_tar.stat().st_size / (1024 ** 3), 2)
    print(f"[OK] {outer_tar.name}: {size_gb} GB em {dt}s | sha256={outer_sha}", flush=True)

    if not keep_stage:
        shutil.rmtree(stage)
        print(f"[OK] Pasta temporária removida; espaço livre final: {free_gb(output_dir):.2f} GB", flush=True)


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--output-dir", type=Path, required=True)
    parser.add_argument("--skip-build", action="store_true")
    parser.add_argument("--keep-stage", action="store_true")
    args = parser.parse_args()
    build_bundle(args.output_dir, skip_build=args.skip_build, keep_stage=args.keep_stage)


if __name__ == "__main__":
    main()
