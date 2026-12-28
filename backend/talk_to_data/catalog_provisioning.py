"""Explicit, controlled provisioner for the durable SQLite document catalog.

Run once during installation or an approved catalog upgrade with:
    python -m talk_to_data.catalog_provisioning

The web runtime never calls this module.
"""
import os
from pathlib import Path

from .catalog import provision_catalog_schema
from .tenancy import validate_tenant_id


def main():
    data_dir = Path(os.environ.get("DATA_DIR", "/data"))
    org_id = os.environ.get("TTD_ORG_ID", "").strip()
    if not org_id:
        raise RuntimeError("TTD_ORG_ID é obrigatório para provisionar o catálogo.")
    tenancy_mode = os.environ.get("AEGISBOX_TENANCY_MODE", "single-tenant").strip().lower()
    if tenancy_mode not in {"single-tenant", "multi-tenant"}:
        raise RuntimeError("AEGISBOX_TENANCY_MODE inválido.")
    namespace = validate_tenant_id(f"ttd-{org_id}")
    provision_catalog_schema(data_dir, namespace, multi_tenant=tenancy_mode == "multi-tenant")
    print("Catálogo SQLite provisionado e validado.")


if __name__ == "__main__":
    main()
