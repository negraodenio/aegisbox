# AegisBox Internal AI Governance Policy

Framework: EU AI Act & ISO/IEC 27001

## Section 1.1 — Prohibited & Controlled Model Operations
1. All local LLM inference uses isolated Ollama containers without outbound cloud telemetry (`OLLAMA_NO_CLOUD=1`).
2. Embeddings baseline remains `bge-m3:567m` (1024 dimensions) until comparative recall benchmarks justify migration.

KPI: Mean retrieval latency below 50 ms on balanced 32 GB Micro-PC hardware.
Conclusion: Automated retrieval output never overrides mandatory human sign-off on high-risk legal or compliance findings.
Recommendation: Maintain quarterly audit evidence exports in encrypted storage.
