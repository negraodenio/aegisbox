"""Resource-Aware Processing & Backpressure Manager for 16 GB / 32 GB / 64 GB Micro-PC profiles."""
from __future__ import annotations

import ctypes
import os
from pathlib import Path
from typing import Any, Callable


HARDWARE_PROFILES: dict[str, dict[str, Any]] = {
    "economy": {
        "profile_id": "economy",
        "label": "Economy — 16 GB RAM",
        "target_ram_gb": 16,
        "batch_size": 2,
        "batch_min": 1,
        "batch_max": 2,
        "max_workers": 1,
        "min_free_ram_mb": 2048,
        "sequential_preferred": True,
    },
    "balanced": {
        "profile_id": "balanced",
        "label": "Balanced — 32 GB RAM",
        "target_ram_gb": 32,
        "batch_size": 4,
        "batch_min": 2,
        "batch_max": 8,
        "max_workers": 2,
        "min_free_ram_mb": 3072,
        "sequential_preferred": False,
    },
    "performance": {
        "profile_id": "performance",
        "label": "Performance — 64 GB RAM+",
        "target_ram_gb": 64,
        "batch_size": 8,
        "batch_min": 4,
        "batch_max": 16,
        "max_workers": 4,
        "min_free_ram_mb": 4096,
        "sequential_preferred": False,
    },
}

DEPLOYMENT_TO_INGESTION_PROFILE: dict[str, str] = {
    "entry_16gb": "economy",
    "mid_32gb": "balanced",
    "enterprise_64gb": "performance",
    "economy": "economy",
    "balanced": "balanced",
    "performance": "performance",
}

PRIORITY_LEVELS: dict[int, str] = {
    1: "urgent",
    2: "new_document",
    3: "document_update",
    4: "maintenance_reindex",
}


class _WinMemoryStatusEx(ctypes.Structure):
    _fields_ = [
        ("dwLength", ctypes.c_ulong),
        ("dwMemoryLoad", ctypes.c_ulong),
        ("ullTotalPhys", ctypes.c_ulonglong),
        ("ullAvailPhys", ctypes.c_ulonglong),
        ("ullTotalPageFile", ctypes.c_ulonglong),
        ("ullAvailPageFile", ctypes.c_ulonglong),
        ("ullTotalVirtual", ctypes.c_ulonglong),
        ("ullAvailVirtual", ctypes.c_ulonglong),
        ("ullAvailExtendedVirtual", ctypes.c_ulonglong),
    ]


def read_system_memory_mb() -> dict[str, Any]:
    """Read live RAM telemetry without external dependencies on Windows or Linux."""
    cpu_cnt = os.cpu_count() or 1
    if os.name == "nt":
        try:
            stat = _WinMemoryStatusEx()
            stat.dwLength = ctypes.sizeof(_WinMemoryStatusEx)
            if ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(stat)):  # type: ignore[attr-defined]
                total_mb = round(stat.ullTotalPhys / (1024 * 1024), 1)
                avail_mb = round(stat.ullAvailPhys / (1024 * 1024), 1)
                return {
                    "total_ram_mb": total_mb,
                    "available_ram_mb": avail_mb,
                    "memory_load_pct": int(stat.dwMemoryLoad),
                    "cpu_count": cpu_cnt,
                    "source": "windows_global_memory_status",
                }
        except Exception:
            pass
    meminfo = Path("/proc/meminfo")
    if meminfo.is_file():
        try:
            raw = meminfo.read_text(encoding="utf-8", errors="ignore")
            vals: dict[str, float] = {}
            for line in raw.splitlines():
                parts = line.split(":")
                if len(parts) == 2:
                    num = parts[1].strip().split()[0]
                    vals[parts[0].strip()] = float(num)
            total_mb = round(vals.get("MemTotal", 0.0) / 1024.0, 1)
            avail_mb = round(vals.get("MemAvailable", vals.get("MemFree", 0.0)) / 1024.0, 1)
            pct = int(round(((total_mb - avail_mb) / total_mb) * 100)) if total_mb > 0 else 0
            return {
                "total_ram_mb": total_mb,
                "available_ram_mb": avail_mb,
                "memory_load_pct": max(0, min(100, pct)),
                "cpu_count": cpu_cnt,
                "source": "linux_proc_meminfo",
            }
        except Exception:
            pass
    return {
        "total_ram_mb": 0.0,
        "available_ram_mb": 0.0,
        "memory_load_pct": 0,
        "cpu_count": cpu_cnt,
        "source": "unavailable",
    }


def normalize_profile_name(raw: str | None) -> str:
    key = (raw or "economy").strip().lower()
    return DEPLOYMENT_TO_INGESTION_PROFILE.get(key, "economy")


class ResourceManager:
    """Computes effective batch sizes, concurrency, and backpressure state safely."""

    def __init__(
        self,
        *,
        security_repo: Any | None = None,
        default_profile: str = "economy",
        ram_probe: Callable[[], dict[str, Any]] | None = None,
    ):
        self.security_repo = security_repo
        self.default_profile = normalize_profile_name(default_profile)
        self._ram_probe = ram_probe or read_system_memory_mb
        self._local_cfg: dict[str, Any] = {
            "profile": self.default_profile,
            "paused": False,
        }

    def get_config(self, *, tenant_id: str | None = None) -> dict[str, Any]:
        if self.security_repo is not None:
            prof = normalize_profile_name(self.security_repo.get_config("adaptive_profile", self.default_profile, tenant_id=tenant_id))
            spec = HARDWARE_PROFILES[prof]
            raw_bs = self.security_repo.get_config("adaptive_batch_size", tenant_id=tenant_id)
            raw_wk = self.security_repo.get_config("adaptive_max_workers", tenant_id=tenant_id)
            raw_ov = self.security_repo.get_config("adaptive_overlap_tokens", tenant_id=tenant_id)
            paused = str(self.security_repo.get_config("adaptive_paused", "false", tenant_id=tenant_id)).lower() == "true"
            bs = max(1, min(int(raw_bs), 32)) if raw_bs is not None else spec["batch_size"]
            wk = max(1, min(int(raw_wk), 4)) if raw_wk is not None else spec["max_workers"]
            ov = max(0, min(int(raw_ov), 120)) if raw_ov is not None else None
        else:
            prof = self._local_cfg["profile"]
            spec = HARDWARE_PROFILES[prof]
            bs = int(self._local_cfg.get("batch_size") or spec["batch_size"])
            wk = int(self._local_cfg.get("max_workers") or spec["max_workers"])
            ov = self._local_cfg.get("overlap_tokens")
            paused = bool(self._local_cfg.get("paused", False))
        return {
            "profile": prof,
            "profile_spec": dict(spec),
            "batch_size": bs,
            "max_workers": wk,
            "overlap_tokens": ov,
            "paused": paused,
            "available_profiles": {k: dict(v) for k, v in HARDWARE_PROFILES.items()},
        }

    def update_config(
        self,
        *,
        profile: str | None = None,
        batch_size: int | None = None,
        max_workers: int | None = None,
        overlap_tokens: int | None = None,
        paused: bool | None = None,
        updated_by: str = "system",
        tenant_id: str | None = None,
    ) -> dict[str, Any]:
        if profile is not None:
            raw_p = profile.strip().lower()
            if raw_p not in HARDWARE_PROFILES and raw_p not in DEPLOYMENT_TO_INGESTION_PROFILE:
                raise ValueError(f"Perfil inválido: {profile}. Utilize economy, balanced ou performance.")
            norm_p = normalize_profile_name(raw_p)
            spec = HARDWARE_PROFILES[norm_p]
            if self.security_repo is not None:
                self.security_repo.set_config("adaptive_profile", norm_p, updated_by, tenant_id=tenant_id)
                if batch_size is None:
                    self.security_repo.set_config("adaptive_batch_size", str(spec["batch_size"]), updated_by, tenant_id=tenant_id)
                if max_workers is None:
                    self.security_repo.set_config("adaptive_max_workers", str(spec["max_workers"]), updated_by, tenant_id=tenant_id)
            else:
                self._local_cfg["profile"] = norm_p
                if batch_size is None:
                    self._local_cfg["batch_size"] = spec["batch_size"]
                if max_workers is None:
                    self._local_cfg["max_workers"] = spec["max_workers"]
        if batch_size is not None:
            val = max(1, min(int(batch_size), 32))
            if self.security_repo is not None:
                self.security_repo.set_config("adaptive_batch_size", str(val), updated_by, tenant_id=tenant_id)
            else:
                self._local_cfg["batch_size"] = val
        if max_workers is not None:
            val_w = max(1, min(int(max_workers), 4))
            if self.security_repo is not None:
                self.security_repo.set_config("adaptive_max_workers", str(val_w), updated_by, tenant_id=tenant_id)
            else:
                self._local_cfg["max_workers"] = val_w
        if overlap_tokens is not None:
            val_o = max(0, min(int(overlap_tokens), 120))
            if self.security_repo is not None:
                self.security_repo.set_config("adaptive_overlap_tokens", str(val_o), updated_by, tenant_id=tenant_id)
            else:
                self._local_cfg["overlap_tokens"] = val_o
        if paused is not None:
            if self.security_repo is not None:
                self.security_repo.set_config("adaptive_paused", "true" if paused else "false", updated_by, tenant_id=tenant_id)
            else:
                self._local_cfg["paused"] = bool(paused)
        return self.get_config(tenant_id=tenant_id)

    def evaluate_resources(self, *, priority: int = 2, tenant_id: str | None = None) -> dict[str, Any]:
        """Determine effective batch size, worker allowance, and backpressure throttling."""
        cfg = self.get_config(tenant_id=tenant_id)
        spec = cfg["profile_spec"]
        mem = self._ram_probe()
        avail_mb = float(mem.get("available_ram_mb") or 0.0)
        threshold_mb = float(spec["min_free_ram_mb"])

        eff_batch = int(cfg["batch_size"])
        eff_workers = int(cfg["max_workers"])
        backpressure = "normal"
        max_allowed_priority = 4
        throttle_reason = None

        if cfg["paused"]:
            backpressure = "paused_by_admin"
            max_allowed_priority = 0
            eff_workers = 0
            eff_batch = 1
            throttle_reason = "Ingestão em pausa pelo administrador."
        elif avail_mb > 0 and avail_mb < threshold_mb * 0.5:
            backpressure = "critical"
            eff_batch = 1
            eff_workers = 1
            max_allowed_priority = 1  # Pause non-urgent ingestion, preserve urgent docs & RAG queries
            throttle_reason = f"Memória disponível crítica ({avail_mb:.0f} MiB < {threshold_mb * 0.5:.0f} MiB); apenas prioridade urgente ativa."
        elif avail_mb > 0 and avail_mb < threshold_mb:
            backpressure = "elevated"
            eff_batch = max(1, eff_batch // 2)
            eff_workers = 1
            max_allowed_priority = 2
            throttle_reason = f"Backpressure ativo ({avail_mb:.0f} MiB < {threshold_mb:.0f} MiB); batch reduzido para {eff_batch}."

        should_pause_job = bool(cfg["paused"] or (int(priority) > max_allowed_priority))
        return {
            "profile": cfg["profile"],
            "configured_batch_size": cfg["batch_size"],
            "effective_batch_size": eff_batch,
            "configured_workers": cfg["max_workers"],
            "effective_workers": eff_workers,
            "overlap_tokens": cfg["overlap_tokens"],
            "paused": cfg["paused"],
            "backpressure": backpressure,
            "throttle_reason": throttle_reason,
            "max_allowed_priority": max_allowed_priority,
            "should_pause_job": should_pause_job,
            "telemetry": mem,
        }
