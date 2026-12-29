"""AegisBox regional edition & sovereign model allowlist policy.

Edition PT ships strictly with AMALIA-9B (Q5_K_M default on 32 GB, Q4_K_M on 16 GB,
Q8_0 on 64 GB) plus bge-m3:567m embeddings (and EuroLLM-1.7B only when explicitly
enabled via AEGISBOX_ENABLE_EUROLLM=true). Mistral/Ministral are reserved for the
future FR edition and must never leak into PT defaults or runtime calls.
"""
from __future__ import annotations

from typing import Any

VALID_EDITIONS: tuple[str, ...] = ("pt", "fr", "es", "de", "pl")

DEFAULT_AMALIA_QUANT_BY_PROFILE: dict[str, str] = {
    "entry_16gb": "Q4_K_M",
    "mid_32gb": "Q5_K_M",
    "enterprise_64gb": "Q8_0",
}

EDITION_POLICIES: dict[str, dict[str, Any]] = {
    "pt": {
        "edition": "pt",
        "label": "Portugal (PT-PT)",
        "default_chat_model": "amalia-9b",
        "embedding_model": "bge-m3:567m",
        "allowed_prefixes": ("amalia",),
        "optional_eurollm_prefixes": ("eurollm",),
        "preservation_policy": (
            "Edição Portugal: apenas AMALIA-9B (Apache 2.0 · Q5_K_M padrão em 32 GB, Q4_K_M em 16 GB, Q8_0 em 64 GB) "
            "e embeddings bge-m3:567m. EuroLLM-1.7B apenas atrás de flag explícita. Mistral/Ministral excluídos da edição PT."
        ),
    },
    "fr": {
        "edition": "fr",
        "label": "France (FR)",
        "default_chat_model": "mistral:7b",
        "embedding_model": "bge-m3:567m",
        "allowed_prefixes": ("mistral", "ministral", "mixtral"),
        "optional_eurollm_prefixes": ("eurollm",),
        "preservation_policy": (
            "Edição França (reservada): família Mistral AI (Apache 2.0) e embeddings bge-m3:567m."
        ),
    },
    "es": {
        "edition": "es",
        "label": "España (ES)",
        "default_chat_model": "teuken-7b-commercial",
        "embedding_model": "bge-m3:567m",
        "allowed_prefixes": ("teuken-7b-commercial",),
        "optional_eurollm_prefixes": ("eurollm",),
        "preservation_policy": (
            "Edição Espanha (placeholder futuro): Teuken-7B Commercial v0.4 (Apache 2.0) e embeddings bge-m3:567m."
        ),
    },
    "de": {
        "edition": "de",
        "label": "Deutschland (DE)",
        "default_chat_model": "teuken-7b-commercial",
        "embedding_model": "bge-m3:567m",
        "allowed_prefixes": ("teuken-7b-commercial",),
        "optional_eurollm_prefixes": ("eurollm",),
        "preservation_policy": (
            "Edição Alemanha (placeholder futuro): Teuken-7B Commercial v0.4 (Apache 2.0) e embeddings bge-m3:567m."
        ),
    },
    "pl": {
        "edition": "pl",
        "label": "Polska (PL)",
        "default_chat_model": "teuken-7b-commercial",
        "embedding_model": "bge-m3:567m",
        "allowed_prefixes": ("teuken-7b-commercial",),
        "optional_eurollm_prefixes": ("eurollm",),
        "preservation_policy": (
            "Edição Polónia (placeholder futuro): Teuken-7B Commercial v0.4 (Apache 2.0) e embeddings bge-m3:567m."
        ),
    },
}


class EditionModelViolationError(RuntimeError):
    """Raised when a runtime code path tries to invoke a chat model outside the active edition."""


def normalize_edition(raw: str | None) -> str:
    val = (raw or "pt").strip().lower()
    if val not in VALID_EDITIONS:
        raise ValueError(f"AEGISBOX_EDITION inválido ({raw!r}). Valores permitidos: {', '.join(VALID_EDITIONS)}.")
    return val


def default_quant_for_profile(profile: str | None) -> str:
    norm = (profile or "mid_32gb").strip().lower().replace("-", "_")
    return DEFAULT_AMALIA_QUANT_BY_PROFILE.get(norm, "Q5_K_M")


def get_edition_policy(edition: str = "pt") -> dict[str, Any]:
    return EDITION_POLICIES[normalize_edition(edition)]


def allowed_chat_prefixes(edition: str = "pt", *, allow_eurollm: bool = False) -> tuple[str, ...]:
    pol = get_edition_policy(edition)
    prefixes = list(pol["allowed_prefixes"])
    if allow_eurollm:
        prefixes.extend(pol.get("optional_eurollm_prefixes") or ())
    return tuple(prefixes)


def is_chat_model_allowed(model_name: str, *, edition: str = "pt", allow_eurollm: bool = False) -> bool:
    norm_ed = normalize_edition(edition)
    low = (model_name or "").strip().lower()
    if not low:
        return False
    # Never allow non-commercial Teuken v0.6 / CC-BY-NC in any edition
    if "teuken" in low and ("0.6" in low or "cc-by-nc" in low):
        return False
    prefixes = allowed_chat_prefixes(norm_ed, allow_eurollm=allow_eurollm)
    return any(low == p or low.startswith(p + "-") or low.startswith(p + ":") or low.startswith(p + "_") for p in prefixes)


def enforce_edition_chat_model(
    model_name: str,
    *,
    edition: str = "pt",
    allow_eurollm: bool = False,
    strict: bool = True,
) -> str:
    name = (model_name or "").strip()
    if not strict:
        return name
    norm_ed = normalize_edition(edition)
    if not is_chat_model_allowed(name, edition=norm_ed, allow_eurollm=allow_eurollm):
        allowed_desc = ", ".join(allowed_chat_prefixes(norm_ed, allow_eurollm=allow_eurollm))
        raise EditionModelViolationError(
            f"Modelo '{name}' não permitido na edição '{norm_ed}'. Famílias autorizadas: {allowed_desc}."
        )
    return name


def build_edition_catalog(
    edition: str,
    llm_models: list[dict[str, Any]],
    *,
    allow_eurollm: bool = False,
    amalia_quant: str = "Q5_K_M",
) -> list[dict[str, Any]]:
    norm_ed = normalize_edition(edition)
    names = [str(m.get("name") or "") for m in llm_models]

    if norm_ed == "pt":
        amalia_detected = [n for n in names if n.lower().startswith("amalia")]
        catalog: list[dict[str, Any]] = [
            {
                "id": "amalia",
                "name": "AMALIA 9B",
                "tag": f"amalia-9b (AMALIA-9B-0626-DPO · {amalia_quant})",
                "region": "UE · Portugal",
                "provider": "Consórcio Nacional (NOVA / IST / Coimbra / Unbabel)",
                "license": "Apache 2.0",
                "min_ram": "32 GB dual-channel padrão (16 GB Q4_K_M / 64 GB Q8_0)",
                "role": "Modelo único principal da edição PT (PT-PT nativo, jurídico e documental)",
                "installed": bool(amalia_detected),
                "detected_models": amalia_detected,
            }
        ]
        if allow_eurollm:
            eurollm_detected = [n for n in names if n.lower().startswith("eurollm")]
            catalog.append(
                {
                    "id": "eurollm",
                    "name": "EuroLLM-1.7B",
                    "tag": "eurollm-1.7b (opcional · flag AEGISBOX_ENABLE_EUROLLM)",
                    "region": "UE · Multilingue",
                    "provider": "Consórcio EuroLLM (UE)",
                    "license": "Apache 2.0",
                    "min_ram": "8 GB+",
                    "role": "Modelo leve opcional (apenas após benchmark positivo)",
                    "installed": bool(eurollm_detected),
                    "detected_models": eurollm_detected,
                }
            )
        return catalog

    if norm_ed == "fr":
        mistral_detected = [
            n for n in names if any(k in n.lower() for k in ("mistral", "ministral", "mixtral"))
        ]
        return [
            {
                "id": "mistral",
                "name": "Mistral AI",
                "tag": "mistral:7b / ministral-3:3b",
                "region": "UE · França",
                "provider": "Mistral AI",
                "license": "Apache 2.0",
                "min_ram": "16 GB (3B) / 32 GB (7B)",
                "role": "Edição França (reservada)",
                "installed": bool(mistral_detected),
                "detected_models": mistral_detected,
            }
        ]

    # Placeholder EU editions (es, de, pl)
    teuken_detected = [
        n
        for n in names
        if "teuken" in n.lower() and "0.6" not in n.lower() and "cc-by-nc" not in n.lower()
    ]
    return [
        {
            "id": "teuken",
            "name": "Teuken-7B Commercial",
            "tag": "teuken-7b-commercial (v0.4 · Apache 2.0)",
            "region": f"UE · {norm_ed.upper()}",
            "provider": "OpenGPT-X / Fraunhofer",
            "license": "Apache 2.0",
            "min_ram": "32 GB dual-channel",
            "role": f"Edição {norm_ed.upper()} (placeholder futuro · v0.6 CC-BY-NC bloqueada)",
            "installed": bool(teuken_detected),
            "detected_models": teuken_detected,
        }
    ]
