# AegisBox Europe v2.1.3 — Demo Playbook Executivo (5 Minutos)

**URL de Demonstração:** `http://127.0.0.1:3290/`  
**Posicionamento:** *Private AI. Cyber Resilience. Digital Sovereignty.*

---

## Roteiro de Apresentação ao Vivo

### 1. Chat Soberano (`/` — LibreChat + Talk to Data) — *1 minuto*
- Mostrar que apenas endpoints locais autorizados estão ativos (**Talk to Data `cliente-dados:4b`** e **IA Local Ollama**) — sem OpenAI, Anthropic, Agents públicos ou Marketplace.
- Selecionar **Talk to Data (`cliente-dados:4b`)** e perguntar em português:
  - *"Quais são os prazos de notificação de incidentes definidos no procedimento DORA e na política NIS2?"*
  - *"Quais os níveis de SLA e requisitos de soberania de dados no contrato de Cloud Soberana?"*
- Destacar as citações exatas dos documentos internos da empresa sem envio de dados para a cloud.

### 2. Documentos da Empresa (`/company-documents`) — *1 minuto*
- Abrir **Documentos da empresa** na barra lateral esquerda.
- Mostrar os documentos empresariais EU/PT indexados com estado `Pronto` (`Politica_Seguranca_Informacao_NIS2_2026.txt`, `Contrato_SLA_Cloud_Soberana_2026.txt`, `Procedimento_Resposta_Incidentes_DORA.txt`) e demonstrar descarga segura/preview ou novo upload com deduplicação por tenant.

### 3. Centro de Controlo Executivo (`/control-center`) — *3 minutos*
Percorrer os módulos principais de governação:
1. **Visão Geral & Infraestrutura:** estado real de `api`, `talk_data`, `rag_api`, PostgreSQL 15 + pgvector, MongoDB e Ollama — zero dependência do Docker socket.
2. **Knowledge Graph & Adaptive Ingestion:** entidades extraídas automaticamente (NIS2, DORA, SLA, RGPD), relações, proveniência e controlo adaptativo de recursos (`Economy` / `Balanced` / `Performance`).
3. **Security Intelligence & Compliance:** mostrar os resultados reais de análise de segurança isolada por tenant (`scanner_worker` com caminhos sanitizados) e mapeamento de controlos NIS2/DORA/RGPD/ISO 27001.
4. **Auditoria Encadeada (Hash Chain SHA-256):** demonstrar registo rastreável de ações administrativas, alterações de configuração e eventos de segurança com sequência monotónica por tenant.
