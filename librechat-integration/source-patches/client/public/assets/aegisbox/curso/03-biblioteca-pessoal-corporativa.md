# Raio-X, Validação PT/UE & Parecer Redline (.DOCX)

Antes de enviar um contrato para assinatura ou aprovar uma política interna, o separador **Documentos da Empresa** permite executar triagem automática e validação jurídica aprofundada em segundos.

---

## Biblioteca Pessoal vs. Base Corporativa

| Espaço | Quem Vê | Quem Carrega | Quando Usar |
|---|---|---|---|
| **Meus Documentos (Pessoal)** | Apenas o próprio utilizador (isolado por `tenant_id` e `user_id`) | Qualquer utilizador autorizado | Minutas recebidas de clientes, versões preliminares, rascunhos individuais |
| **Base Corporativa** | Toda a organização | Administradores (`ADMIN`) | Leis vigentes, políticas aprovadas, templates oficiais, manuais da empresa |

> **Poder da combinação:** No chat, o RAG consulta **em simultâneo** os documentos da empresa e os seus documentos pessoais — garantindo que a minuta do cliente é comparada diretamente contra as políticas oficiais da casa.

---

## 1. Raio-X Instantâneo (Zero-LLM, em milissegundos)

Ao carregar ou selecionar um documento, o **Raio-X Instantâneo** analisa o texto localmente sem gastar ciclos de LLM:

- **Classificação automática** do tipo documental (Contrato, Política, Procedimento, Jurídico, Tabular).
- **Sinais rápidos de risco** e identificação de normas referenciadas (RGPD, NIS2, DORA, ISO 27001, Código do Trabalho).
- **Contagem estrutural** de secções, cláusulas e entidades extraídas antes mesmo de abrir o chat.

---

## 2. Validação de Compliance PT/UE (Pontuação 0–100)

Execute **Validar Compliance** sobre qualquer documento para obter uma auditoria determinística e fundamentada:

- **Score `0–100`** com estado global (*Conforme*, *Atenção* ou *Não Conforme*).
- **Deteção automática de legislação revogada**, por exemplo referências obsoletas à **Lei n.º 67/98** (revogada pela **Lei n.º 58/2019** e pelo **RGPD**).
- **Lacunas por diploma** (ex.: ausência de prazo de notificação de 72 horas à CNPD, falta de cláusula de subcontratantes ou encriptação em trânsito/repouso).

---

## 3. Exportação de Parecer Redline (`.DOCX` e `.MD`)

Com um único clique após a validação, descarregue o relatório pronto para enviar ao cliente ou à direção:

- **Parecer Redline `.DOCX`**: documento Word formatado com pontuação de conformidade, leis revogadas assinaladas, cláusulas em falta e **texto sugerido para substituição**.
- **Relatório `.MD`**: versão leve em Markdown para colar em tickets internos ou registos de revisão.

---

## Estudo de Caso Real: Escritório de Advogados (Fluxo em 5 Minutos)

1. O advogado sobe a minuta recebida (`Contrato_Prestacao_Cliente_v1.docx`) para **Meus Documentos**.
2. Corre o **Raio-X** e **Validar Compliance** → deteta referência à `Lei n.º 67/98` e ausência de cláusula DPA RGPD.
3. Descarrega o **Parecer Redline `.DOCX`** para anexar à revisão jurídica.
4. No chat com `amalia-9b`, pede a redação da nova cláusula com base na `Base Corporativa` oficial.

```text
Com base na Base Corporativa e nos achados do Contrato_Prestacao_Cliente_v1, redige em PT-PT formal a nova Cláusula de Proteção de Dados em conformidade com o RGPD e a Lei n.º 58/2019, substituindo qualquer menção à Lei n.º 67/98.
```
