import json

from talk_to_data.knowledge import kb_reference_importer as importer


def test_kb_reference_importer_cli_dry_run_core_and_all(tmp_path, capsys):
    kb_root = tmp_path / "kb"
    (kb_root / "01_LEGAL_AND_JURISPRUDENCE").mkdir(parents=True)
    (kb_root / "14_ENERGY_AND_UTILITIES").mkdir(parents=True)
    (kb_root / "90_CROSS_SECTOR_TEMPLATES_AND_BEST_PRACTICES").mkdir(parents=True)
    (kb_root / "99_QUARANTINE_UNVERIFIED_OR_LICENSE_REVIEW").mkdir(parents=True)
    (kb_root / "00_GOVERNANCE_AND_METADATA").mkdir(parents=True)

    legal_bytes = b"%PDF-1.4\nArtigo 1. Lei Portuguesa.\n"
    energy_bytes = b"%PDF-1.4\nDiretiva Energia UE.\n"
    (kb_root / "01_LEGAL_AND_JURISPRUDENCE" / "DR__Codigo_Trabalho.pdf").write_bytes(legal_bytes)
    (kb_root / "14_ENERGY_AND_UTILITIES" / "DGEG__Guia_Solar.pdf").write_bytes(energy_bytes)
    (kb_root / "90_CROSS_SECTOR_TEMPLATES_AND_BEST_PRACTICES" / "DPA_Modelo.md").write_text(
        "# DPA Modelo\nClausula 1.\n", encoding="utf-8"
    )
    (kb_root / "99_QUARANTINE_UNVERIFIED_OR_LICENSE_REVIEW" / "Blocked.pdf").write_bytes(
        b"%PDF-1.4\nQuarantine\n"
    )

    import hashlib

    meta_rows = [
        {"SHA256": hashlib.sha256(legal_bytes).hexdigest(), "source_url": "https://diariodarepublica.pt/lei.pdf", "language": "pt"},
        {"SHA256": hashlib.sha256(energy_bytes).hexdigest(), "source_url": "https://www.dgeg.gov.pt/guia.pdf", "language": "pt"},
    ]
    (kb_root / "00_GOVERNANCE_AND_METADATA" / "FASE6_Metadata_Documentos.jsonl").write_text(
        "\n".join(json.dumps(r) for r in meta_rows) + "\n", encoding="utf-8"
    )

    report_path = tmp_path / "report.json"
    rc_core = importer.main(
        ["--kb-root", str(kb_root), "--pack", "core_pt_eu", "--dry-run", "--report-out", str(report_path)]
    )
    assert rc_core == 0
    core_out = json.loads(capsys.readouterr().out)
    assert core_out["mode"] == "dry_run"
    assert core_out["selected_count"] == 2
    assert set(core_out["by_sector"].keys()) == {
        "01_LEGAL_AND_JURISPRUDENCE",
        "90_CROSS_SECTOR_TEMPLATES_AND_BEST_PRACTICES",
    }
    assert report_path.is_file()

    rc_all = importer.main(["--kb-root", str(kb_root), "--pack", "all", "--dry-run"])
    assert rc_all == 0
    all_out = json.loads(capsys.readouterr().out)
    assert all_out["selected_count"] == 3
    assert "14_ENERGY_AND_UTILITIES" in all_out["by_sector"]
