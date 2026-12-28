"""Helpers for explicit catalog provisioning in disposable test directories."""
from pathlib import Path

from talk_to_data.catalog import provision_catalog_schema


def provision_test_catalog(data_dir: Path, namespace: str, *, multi_tenant: bool = False):
    provision_catalog_schema(data_dir, namespace, multi_tenant=multi_tenant)
