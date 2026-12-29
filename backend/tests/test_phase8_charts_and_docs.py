"""Phase 8 verification: chart rules + Mermaid xychart-beta format, Caddy CSP, and honest documentation checks."""
from __future__ import annotations

from pathlib import Path

from talk_to_data.charts import NO_CHART, ONLY_BARS, SCOPE, chart_from_chunks

REPO_ROOT = Path(__file__).resolve().parents[4]
LINUX_DIR = REPO_ROOT / "linux-edition"
DOCS_DIR = REPO_ROOT / "docs"

SAMPLE_TABLE = (
    "| Categoria | Quantidade (unid.) |\n"
    "| --- | --- |\n"
    "| Alfa | 10 |\n"
    "| Beta | 20 |\n"
)


def test_charts_xychart_beta_contract_and_safety_rules():
    rendered = chart_from_chunks([(SAMPLE_TABLE, {"name": "relatorio_q4.md", "index": 1})])
    assert SCOPE in rendered
    assert "Fonte do gráfico: [1] relatorio\\_q4.md." in rendered
    assert "```mermaid\nxychart-beta\n" in rendered
    assert '    title "Quantidade (unid.) por Categoria"\n' in rendered
    assert '    x-axis "Categoria" ["Alfa", "Beta"]\n' in rendered
    assert '    y-axis "Quantidade (unid.)" 0 --> 20\n' in rendered
    assert "    bar [10, 20]\n```" in rendered
    assert "**Dados exatos da tabela recuperada (alternativa acessível):**" in rendered

    # Refuses non-bar chart types and ambiguous inputs
    assert chart_from_chunks([(SAMPLE_TABLE, {"name": "a.md", "index": 1})], "gráfico de pizza") == ONLY_BARS
    assert chart_from_chunks([("Sem tabela.", {"name": "a.md", "index": 1})]) == NO_CHART


def test_caddyfile_does_not_block_blob_svg_images():
    caddy = (LINUX_DIR / "Caddyfile").read_text(encoding="utf-8")
    assert "Content-Security-Policy" not in caddy or "blob:" in caddy


def test_docs_reflect_pt_amalia_only_and_honest_unproven_hardware_claims():
    readme = (LINUX_DIR / "README.md").read_text(encoding="utf-8")
    manual = (DOCS_DIR / "ADMIN_OPERATIONS_MANUAL_PT.md").read_text(encoding="utf-8")
    notices = (LINUX_DIR / "THIRD_PARTY_NOTICES.md").read_text(encoding="utf-8")

    # README: PT edition AMALIA-only, Phases 1-8 documented, physical hardware explicitly marked unproven
    assert "AMALIA-9B" in readme
    assert "Q5_K_M" in readme
    assert "Por provar em hardware físico" in readme
    assert "NOT_RUN_ON_HARDWARE" in readme
    assert "ministral-3:3b" not in readme

    # Admin manual: mandatory ADMIN MFA, no obsolete ministral recommendation, offboarding + benchmark commands
    assert "ministral-3:3b" not in manual
    assert "AEGISBOX_ENFORCE_ADMIN_MFA=true" in manual
    assert "AMALIA_GGUF_SHA256" in manual
    assert "run_amalia_hardware_benchmark.py" in manual
    assert "run_golden_eval.py" in manual
    assert "offboarding" in manual.lower()

    # Third-party notices: Mistral explicitly reserved for fr edition, Mermaid bundled offline, MongoDB SSPL note kept
    assert "AEGISBOX_EDITION=fr" in notices
    assert "mermaid@11.17.2" in notices
    assert "SSPL v1" in notices
    assert "AMALIA_GGUF_SHA256" in notices


def test_debian13_firewall_persistence_and_offline_backup_prepull():
    fw_unit = (LINUX_DIR / "systemd" / "aegisbox-firewall.service").read_text(encoding="utf-8")
    fw_script = (LINUX_DIR / "scripts" / "configure-offline-firewall.sh").read_text(encoding="utf-8")
    installer = (LINUX_DIR / "scripts" / "install-aegisbox-linux.sh").read_text(encoding="utf-8")
    readme = (LINUX_DIR / "README.md").read_text(encoding="utf-8")
    manual = (DOCS_DIR / "ADMIN_OPERATIONS_MANUAL_PT.md").read_text(encoding="utf-8")

    assert "After=docker.service aegisbox.service" in fw_unit
    assert "configure-offline-firewall.sh --apply" in fw_unit
    assert "command -v iptables" in fw_script
    assert "systemctl enable aegisbox-firewall.service" in fw_script
    assert "docker pull debian:bookworm-slim" in installer
    assert "aegisbox-firewall.service" in installer
    assert "Debian 12/13 Minimal" in readme
    assert "sem LUKS" in readme
    assert "Debian 12/13 Minimal" in manual
    assert "sem LUKS" in manual
    assert "apt-get install -y iptables" in manual
