"""FASE 1 tests — AMALIA-only enforcement for edition PT & multi-edition flag hygiene."""
from __future__ import annotations

import asyncio
from dataclasses import replace
import json
from pathlib import Path
import pytest

from fastapi.testclient import TestClient
import httpx

from catalog_support import provision_test_catalog
from test_backend import MUTATION
from talk_to_data.app import create_app
from talk_to_data.config import Settings
from talk_to_data.editions import (
    EditionModelViolationError,
    build_edition_catalog,
    default_quant_for_profile,
    enforce_edition_chat_model,
    is_chat_model_allowed,
    normalize_edition,
)
from talk_to_data.knowledge.doc_studio import generate_document_draft
from talk_to_data.upstream import Upstream

ADMIN = "6750000000000000000000a1"
BOX_ROOT = Path(__file__).resolve().parents[4]
LINUX_DIR = BOX_ROOT / "linux-edition"


def _pt_settings(tmp: Path, *, chat_model: str = "amalia-9b", enable_eurollm: bool = False, edition: str = "pt") -> Settings:
    s = replace(
        Settings.from_env(),
        data_dir=tmp,
        org_id="aaaabbbbccccddddeeeeffff11112222",
        public_url=MUTATION["Origin"],
        chat_model=chat_model,
        edition=edition,
        enable_eurollm=enable_eurollm,
        strict_edition_models=True,
        amalia_quant="Q5_K_M",
        legacy_auth_enabled=False,
        auto_extract_knowledge=False,
        adaptive_ingestion_enabled=False,
        tenancy_mode="single-tenant",
        strict_tenant_membership=False,
    )
    provision_test_catalog(s.data_dir, s.namespace, multi_tenant=False)
    return s


def test_edition_normalization_and_quant_tiers():
    assert normalize_edition(None) == "pt"
    assert normalize_edition("PT") == "pt"
    for ed in ("pt", "fr", "es", "de", "pl"):
        assert normalize_edition(ed) == ed
    with pytest.raises(ValueError):
        normalize_edition("cn")
    assert default_quant_for_profile("entry_16gb") == "Q4_K_M"
    assert default_quant_for_profile("mid_32gb") == "Q5_K_M"
    assert default_quant_for_profile("enterprise_64gb") == "Q8_0"


@pytest.mark.parametrize(
    "forbidden",
    ["mistral:7b", "ministral-3:3b", "mixtral:8x7b", "teuken-7b-commercial", "teuken-7b-instruct-v0.6", "qwen2.5:0.5b", "llama3.1:8b"],
)
def test_pt_edition_blocks_non_amalia_models_everywhere(tmp_path: Path, forbidden: str):
    assert is_chat_model_allowed(forbidden, edition="pt", allow_eurollm=False) is False
    with pytest.raises(EditionModelViolationError):
        enforce_edition_chat_model(forbidden, edition="pt", allow_eurollm=False, strict=True)

    ollama_calls = 0

    def handler(request: httpx.Request) -> httpx.Response:
        nonlocal ollama_calls
        if request.url.path == "/api/chat":
            ollama_calls += 1
        return httpx.Response(200, json={})

    settings = _pt_settings(tmp_path, chat_model=forbidden)
    app = create_app(settings, transport=httpx.MockTransport(handler), start_worker=False)
    with TestClient(app):
        # 1. Upstream.current_chat_model / ask / ask_stream must refuse before calling Ollama
        with pytest.raises(EditionModelViolationError):
            app.state.upstream.current_chat_model()
        with pytest.raises(EditionModelViolationError):
            asyncio.run(app.state.upstream.ask("Qual o prazo?", tenant_id=settings.namespace, user_id=ADMIN))
        with pytest.raises(EditionModelViolationError):
            async def _drain():
                async for _ in app.state.upstream.ask_stream("Qual o prazo?", tenant_id=settings.namespace, user_id=ADMIN):
                    pass
            asyncio.run(_drain())
        # 2. generate_document_draft with use_ai=True must refuse before calling Ollama
        with pytest.raises(EditionModelViolationError):
            asyncio.run(
                generate_document_draft(
                    template_id="contrato_prestacao_servicos_pt",
                    title="Teste",
                    use_ai=True,
                    ollama_url=settings.ollama_url,
                    chat_model=forbidden,
                    http_client=app.state.upstream.client,
                    edition="pt",
                    allow_eurollm=False,
                    strict_edition_models=True,
                )
            )
    assert ollama_calls == 0


def test_eurollm_requires_explicit_flag_and_fr_is_isolated():
    assert is_chat_model_allowed("amalia-9b", edition="pt", allow_eurollm=False) is True
    assert is_chat_model_allowed("amalia-9b:latest", edition="pt", allow_eurollm=False) is True
    assert is_chat_model_allowed("eurollm-1.7b", edition="pt", allow_eurollm=False) is False
    assert is_chat_model_allowed("eurollm-1.7b", edition="pt", allow_eurollm=True) is True

    # FR edition allows Mistral without contaminating PT
    assert is_chat_model_allowed("mistral:7b", edition="fr") is True
    assert is_chat_model_allowed("ministral-3:3b", edition="fr") is True
    assert is_chat_model_allowed("amalia-9b", edition="fr") is False
    assert is_chat_model_allowed("mistral:7b", edition="pt") is False


def test_control_center_pt_rejects_mistral_switch_and_hides_mistral_catalog(tmp_path: Path):
    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/api/user":
            return httpx.Response(200, json={"_id": ADMIN, "role": "ADMIN"})
        if request.url.path == "/api/tags":
            return httpx.Response(
                200,
                json={
                    "models": [
                        {"name": "amalia-9b", "size": 5_900_000_000, "details": {"family": "gemma2", "quantization_level": "Q5_K_M"}},
                        {"name": "mistral:7b", "size": 4_100_000_000, "details": {"family": "llama", "quantization_level": "Q4_K_M"}},
                        {"name": "bge-m3:567m", "size": 1_200_000_000, "details": {"family": "bert"}},
                    ]
                },
            )
        if request.url.path == "/api/ps":
            return httpx.Response(
                200,
                json={"models": [{"name": "amalia-9b", "size": 6_100_000_000, "size_vram": 4_000_000_000}]},
            )
        return httpx.Response(200, json={"status": "UP"})

    settings = _pt_settings(tmp_path, chat_model="amalia-9b")
    app = create_app(settings, transport=httpx.MockTransport(handler), start_worker=False)
    headers = {"Authorization": "Bearer tok-admin", **MUTATION}
    with TestClient(app) as client:
        cc = client.get("/api/control-center", headers={"Authorization": "Bearer tok-admin"})
        assert cc.status_code == 200, cc.text
        models = cc.json()["models"]
        assert models["edition"] == "pt"
        assert models["amalia_quant"] == "Q5_K_M"
        assert models["igpu_offload_status"] == "gpu_offload"
        cat_ids = [c["id"] for c in models["sovereign_catalog"]]
        assert cat_ids == ["amalia"]

        # Switching active chat model to mistral:7b must be rejected with 400 in PT edition
        sw_bad = client.post("/api/control-center/models/active-chat", headers=headers, json={"model": "mistral:7b"})
        assert sw_bad.status_code == 400
        assert "pt" in sw_bad.json()["detail"].lower()
        assert app.state.upstream.current_chat_model() == "amalia-9b"

        # Switching to amalia-9b is allowed
        sw_ok = client.post("/api/control-center/models/active-chat", headers=headers, json={"model": "amalia-9b"})
        assert sw_ok.status_code == 200


def test_pt_catalog_with_eurollm_flag_only_adds_eurollm():
    cat_default = build_edition_catalog("pt", [{"name": "amalia-9b"}], allow_eurollm=False, amalia_quant="Q5_K_M")
    assert [c["id"] for c in cat_default] == ["amalia"]
    assert "Q5_K_M" in cat_default[0]["tag"]

    cat_euro = build_edition_catalog("pt", [{"name": "amalia-9b"}, {"name": "eurollm-1.7b"}], allow_eurollm=True, amalia_quant="Q5_K_M")
    assert [c["id"] for c in cat_euro] == ["amalia", "eurollm"]


def test_linux_pt_profiles_librechat_and_installer_are_amalia_only():
    if not LINUX_DIR.is_dir():
        pytest.skip("linux-edition not adjacent in this layout")

    for fname, expected_quant in [
        ("entry-16gb.env", "Q4_K_M"),
        ("mid-32gb.env", "Q5_K_M"),
        ("enterprise-64gb.env", "Q8_0"),
    ]:
        txt = (LINUX_DIR / "profiles" / fname).read_text(encoding="utf-8")
        assert "AEGISBOX_EDITION=pt" in txt, fname
        assert "CHAT_MODEL=amalia-9b" in txt, fname
        assert f"AMALIA_QUANT={expected_quant}" in txt, fname
        assert "AEGISBOX_EU_MODELS=amalia-9b" in txt, fname
        assert "mistral" not in txt.lower(), fname
        assert "ministral" not in txt.lower(), fname
        assert "teuken" not in txt.lower(), fname

    lc_yaml = (LINUX_DIR / "librechat.yaml").read_text(encoding="utf-8")
    assert "amalia-9b" in lc_yaml
    assert "mistral:7b" not in lc_yaml
    assert "ministral-3:3b" not in lc_yaml
    assert "teuken-7b-commercial" not in lc_yaml

    installer = (LINUX_DIR / "scripts" / "install-eu-models.sh").read_text(encoding="utf-8")
    assert 'AMALIA_GGUF_SHA256' in installer
    assert '--production' in installer
    assert 'licenses/AMALIA-9B-APACHE-2.0.txt' in installer
    assert 'ollama ps' in installer
    assert (LINUX_DIR / "licenses" / "AMALIA-9B-APACHE-2.0.txt").is_file()
    assert (LINUX_DIR / "compose.igpu.yaml").is_file()
