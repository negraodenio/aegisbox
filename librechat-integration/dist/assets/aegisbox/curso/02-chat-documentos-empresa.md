# Produtividade no Chat & Playbooks de 1 Clique

No AegisBox, não precisa de escrever prompts longos do zero. O ecrã inicial foi desenhado para transformar tarefas de 45 minutos em fluxos guiados de poucos cliques.

---

## Os 4 Cartões de Ação Rápida na Home

Logo abaixo da saudação, encontra **4 ações diretas de produtividade PT/UE**:

1. **Validar documento & compliance** — Analisa um contrato ou política contra RGPD, NIS2, DORA e legislação portuguesa revogada ou vigente.
2. **Criar documento conforme** — Abre o **Estúdio Documental** para gerar um `.DOCX` estruturado a partir de templates pré-validados.
3. **Preciso de compliance?** — Diagnostica em segundos que normas nacionais e europeias se aplicam ao seu processo ou minuta.
4. **Comparar versões** — Coloca duas minutas lado a lado para expor alterações de cláusulas, valores, prazos e score de conformidade.

---

## Playbooks de 1 Clique por Profissão (12 Prompts Prontos)

No separador da Home encontra **4 áreas profissionais**, com **12 prompts pré-estruturados**:

| Playbook | Exemplos de Uso Direto | Resultado Esperado |
|---|---|---|
| **Advocacia & Contratos** | Auditoria de SLA, deteção de cláusulas abusivas, revisão de foro e rescisão | Lista de riscos com artigo/cláusula exata |
| **Compliance & RGPD** | Checklist CNPD, verificação de subcontratantes, prazos de notificação 72h | Tabela de lacunas e ações corretivas |
| **Direção & Gestão** | Síntese executiva, extração de obrigações financeiras, prazos e KPIs | Sumário estruturado para decisão |
| **RH & Laboral PT** | Cláusulas de teletrabalho, confidencialidade pós-contratual, deveres do empregador | Validação segundo o Código do Trabalho |

> **Como usar:** Clique num dos 4 separadores de profissão, escolha o cartão pretendido e o prompt preenche automaticamente o compositor — basta anexar ou referenciar o documento.

---

## Regra de Ouro para Respostas Mais Rápidas e Precisas em CPU

Em servidores sem GPU, prompts muito vagos obrigam o modelo a sintetizar dezenas de fragmentos ao mesmo tempo. **Prompts específicos geram respostas melhores e mais rápidas**:

- ❌ *Vago:* `"Analisa todos os problemas do contrato."`
- ✅ *Específico:* `"Na Cláusula 4.ª (Níveis de Serviço) da v2 do Contrato_SLA_Cloud, qual é a penalização aplicável se o SLA ficar abaixo de 99,9% e qual o prazo de notificação?"`

---

## Fluxo Diário Recomendado em 3 Passos

```text
Passo 1 — Contar com os factos certos: peça o resumo apenas sobre a cláusula ou secção-alvo.
Passo 2 — Confrontar com normas PT/UE: pergunte que obrigações legais faltam face à base corporativa.
Passo 3 — Produzir o entregável: copie os pontos validados para o Estúdio .DOCX ou peça uma minuta corrigida.
```

---

## Prompt de Teste 02 — Triagem Executiva de Contrato

```text
Analisa os documentos de contrato disponíveis na biblioteca e apresenta uma tabela com:
1. Partes e objeto do contrato
2. Prazos de vigência, renovação e denúncia
3. Limite de responsabilidade e penalidades pecuniárias
4. Referência exata do documento e cláusula para cada linha
```
