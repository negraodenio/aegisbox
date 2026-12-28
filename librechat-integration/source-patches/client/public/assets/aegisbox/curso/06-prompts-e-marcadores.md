# Rotina Avançada: Prompts, Projetos e Marcadores

Depois de dominar o RAG e o Estúdio Documental, estas três ferramentas da barra esquerda multiplicam a consistência da equipa no trabalho diário.

---

## 1. Prompts Reutilizáveis (Biblioteca da Equipa)

Evite reescrever pedidos complexos todos os dias. Guarde os seus prompts validados no painel **Prompts**:

- **Filtrar por nome**: encontre rapidamente rotinas jurídicas, financeiras ou de RH.
- **Enviar prompts ao selecionar**: preenche ou dispara diretamente o pedido com um clique.
- **Padronização de critérios**: toda a equipa passa a auditar contratos segundo a mesma matriz de risco.

### Modelos Prontos para Guardar nos Seus Prompts

**Checklist de Risco Contratual:**

```text
Analisa o documento em contexto sob a perspetiva de risco para o prestador e organiza em tabela:
| Tema | Cláusula Atual | Nível de Risco | Redação Alternativa Recomendada |
Inclui exclusivamente cláusulas presentes no texto recuperado.
```

**Síntese para Conselho de Administração (`ministral-3:3b` ou `amalia-9b`):**

```text
Produz um briefing executivo de no máximo 10 linhas com:
- Decisão necessária e prazo limite
- Impacto financeiro ou sancionatório máximo
- 3 ações imediatas com responsável sugerido
```

---

## 2. Projects (Pastas de Trabalho por Processo ou Cliente)

Use **Projects** na barra lateral para agrupar conversas relacionadas com o mesmo processo (ex.: *Auditoria NIS2 2026*, *Cliente Alfa — Contrato Cloud*, *Revisão Laboral*).

- Mantém o histórico organizado sem misturar clientes ou temas.
- Permite regressar a uma investigação jurídica semanas depois e continuar exatamente no mesmo contexto.

---

## 3. Marcadores (Bookmarks) para Respostas-Chave

Sempre que o AegisBox gerar uma tabela comparativa, um cálculo de penalização ou uma redação de cláusula aprovada:

1. Clique no ícone de **Marcador** na mensagem ou no painel lateral.
2. Classifique por tema (ex.: *Cláusulas Aprovadas*, *Pareceres RGPD*, *Decisões DORA*).
3. Aceda em segundos sem percorrer conversas antigas.

---

## Estratégia Dual-Model para Ganhar Velocidade em CPU

- **Fase de triagem (`ministral-3:3b`):** leitura rápida de anexos, listagem de tópicos e rascunho inicial.
- **Fase de decisão (`amalia-9b`):** redação final em PT-PT rigoroso, parecer jurídico e verificação fina contra normas nacionais e europeias.
