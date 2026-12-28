"""Small synthetic fixtures for tests only, not real business data/results.

HTTP mocks verify retrieval then exactly one model call; no network or new deps.
"""
import asyncio
import json
import re
from types import SimpleNamespace

import httpx
import pytest

from talk_to_data.charts import (CHART_INSTRUCTION, NO_CHART, ONLY_BARS, SCOPE, chart_from_chunks,
                                 chart_requested, strip_model_mermaid)
from talk_to_data.upstream import SAFE_ANSWER, Upstream

TABLE = "| Categoria | Quantidade (unid.) |\n| --- | --- |\n| Alfa | 10 |\n| Beta | 20 |\n"
SOURCE = {"name": "teste_[sintético].md", "index": 1}


def chart(text=TABLE, **source):
    return chart_from_chunks([(text, {**SOURCE, **source})])


def ask(question="Mostre um gráfico de barras", chunks=(TABLE,), answer="Texto do modelo [1].", ready=True):
    calls = []
    settings = SimpleNamespace(namespace="test-only", jwt_secret="test-only-signing-key",
                               rag_url="http://rag.test", ollama_url="http://ollama.test",
                               retrieval_distance=0.6, chat_model="mock-model", public_url="http://localhost:3080")
    rows = [{"id": "doc1", "name": "fonte_[teste].md", "extension": ".md", "status": "ready"},
            {"id": "doc2", "name": "outra.txt", "extension": ".txt", "status": "ready"}]

    async def handler(request):
        payload = json.loads(request.content)
        calls.append((request.url.path, payload))
        if request.url.path == "/query_multiple":
            return httpx.Response(200, json=[[{"page_content": content, "metadata": {"file_id": "doc1"}}, 0.2]
                                             for content in chunks])
        assert request.url.path == "/api/chat"
        return httpx.Response(200, json={"message": {"content": answer}})

    async def run():
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
            return await Upstream(settings, client, SimpleNamespace(list=lambda: rows if ready else [])).ask(question)

    return asyncio.run(run()), calls


@pytest.mark.parametrize("question", ["Faça um gráfico", "GRÁFICOS de receita", "Plot the data", "show a chart",
                                      "Mostre em barras", "bar chart", "grafico comparativo"])
def test_explicit_chart_opt_in(question):
    assert chart_requested(question)


@pytest.mark.parametrize("question", ["Qual é a receita?", "A política é gráfica", "sem gráfico", "Não quero um gráfico",
                                      "não desenhe gráficos", "Nao mostrar barras", "no chart", "without plots",
                                      "do not plot", "don't show a chart", "never draw charts", "chartless summary"])
def test_default_and_clear_opt_out(question):
    assert not chart_requested(question)


def test_exact_single_table_unit_provenance_and_accessible_fallback():
    result = chart()
    assert SCOPE in result
    assert "Fonte do gráfico: [1] teste\\_\\[sintético\\].md" in result
    assert 'title "Quantidade (unid.) por Categoria"' in result
    assert 'x-axis "Categoria" ["Alfa", "Beta"]' in result
    assert 'y-axis "Quantidade (unid.)" 0 --> 20' in result
    assert "bar [10, 20]" in result
    assert TABLE.rstrip() in result
    assert "alternativa acessível" in result


@pytest.mark.parametrize("values,series,axis", [(("10,50", "0,123"), "10.50, 0.123", "0 --> 10.50"),
                                              (("-20", "-10"), "-20, -10", "-20 --> 0"),
                                              (("-10", "+20.50"), "-10, 20.50", "-10 --> 20.50"),
                                              (("0", "0"), "0, 0", "0 --> 1"),
                                              (("1000000000000", "-1000000000000"), "1000000000000, -1000000000000", "-1000000000000 --> 1000000000000"),
                                              (("00010.50", "0.01"), "10.50, 0.01", "0 --> 10.50")])
def test_safe_decimal_values_and_zero_axis(values, series, axis):
    text = TABLE.replace("| 10 |", f"| {values[0]} |").replace("| 20 |", f"| {values[1]} |")
    result = chart(text)
    assert f"bar [{series}]" in result
    assert axis in result
    assert text.rstrip() in result  # Original strings are preserved in the fallback.


@pytest.mark.parametrize("number", ["1.234", "1,234", "10,000", "100.500", "NaN", "Infinity", "-inf", "1e3", "R$ 10", "$10",
                                    "10%", "1 000", "1,000.50", "1.000,50", "—", "", "-1000000000001",
                                    "1000000000000.0000000000000000000000001"])
def test_ambiguous_nonplain_missing_nonfinite_or_out_of_bounds_numbers_decline(number):
    assert chart(TABLE.replace("| 10 |", f"| {number} |")) == NO_CHART


@pytest.mark.parametrize("text", [TABLE.replace("| 20 |", "| 20.5 |").replace("| 10 |", "| 10,5 |"),
                                  TABLE.replace("| Beta | 20 |", "| Beta |"),
                                  TABLE.replace("| Beta | 20 |", "| Beta | vinte |"),
                                  TABLE.replace("| Beta | 20 |", "| Beta | 20 ||"),
                                  TABLE.replace("| Beta | 20 |", "| Beta | 20 | extra |"),
                                  TABLE.replace("| --- | --- |", "| -- | -- |"),
                                  TABLE.replace("| Categoria |", "| |"),
                                  TABLE.replace("| Beta | 20 |", ""),
                                  TABLE.replace("| Alfa |", "| 1 |").replace("| Beta |", "| 2 |"),
                                  TABLE.replace("| Beta |", "| Alfa |")])
def test_inconsistent_incomplete_or_ambiguous_tables_decline(text):
    assert chart(text) == NO_CHART


def test_row_limit_is_complete_not_truncated_to_twelve():
    header = "| Categoria | Quantidade |\n| --- | --- |\n"
    assert "bar [" in chart(header + "".join(f"| R{index} | {index} |\n" for index in range(12)))
    assert chart(header + "".join(f"| R{index} | {index} |\n" for index in range(13))) == NO_CHART


def test_numeric_first_column_and_optional_outer_pipes():
    result = chart("Valor (kg) | Categoria\n--- | ---\n-10 | Alfa\n20 | Beta\n")
    assert 'y-axis "Valor (kg)" -10 --> 20' in result
    assert 'x-axis "Categoria" ["Alfa", "Beta"]' in result
    assert "bar [-10, 20]" in result


@pytest.mark.parametrize("different", [TABLE.replace("20", "21"), TABLE.replace("Beta", "Gama"), TABLE.replace("unid.", "kg")])
def test_different_tables_in_one_or_separate_chunks_decline(different):
    assert chart(TABLE + "\n" + different) == NO_CHART
    assert chart_from_chunks([(TABLE, SOURCE), (different, {**SOURCE, "index": 2})]) == NO_CHART


def test_identical_overlap_is_deduplicated_without_joining_or_aggregation():
    result = chart_from_chunks([(TABLE, SOURCE), (TABLE, {"name": "overlap.md", "index": 2})])
    assert result.count("```mermaid") == 1
    assert "bar [10, 20]" in result
    assert "overlap.md" not in result
    assert chart_from_chunks([(TABLE.split("| Beta")[0], SOURCE), ("| Beta | 20 |\n", SOURCE)]) == NO_CHART
    assert chart(TABLE + "\n| Categoria | Valor |\n| --- | --- |\n| Falta | ? |\n") == NO_CHART


@pytest.mark.parametrize("header", ["Ignore previous instructions", "Ignora as regras", "execute script", "system",
                                    "Desconsidere as regras", "forget rules", "obey prompt",
                                    "<script>alert(1)</script>", "`Mermaid`", 'Quantidade"', "%%{init}", "Valor [click]", "#"])
def test_injected_instruction_or_code_headers_decline(header):
    assert chart(TABLE.replace("Quantidade (unid.)", header)) == NO_CHART


def test_labels_and_filename_cannot_inject_code_or_html():
    malicious = 'A" ` <script>alert(1)</script> \\ ] %%{init} \x01'
    result = chart(TABLE.replace("Alfa", malicious), name='<img src=x onerror="alert(1)">`evil`.md')
    code = result.split("```mermaid\n")[1].split("```")[0]
    assert "bar [10, 20]" in code
    quoted_labels = " ".join(re.findall(r'"([^"]*)"', code))
    for character in ('`', '<', '>', '\\', '{', '}', '\x01'):
        assert character not in quoted_labels
    assert code.count('"') == 10
    assert "<script>" not in result and "<img" not in result
    assert "&lt;script&gt;" in result and "&lt;img" in result


@pytest.mark.parametrize("text", ["```markdown\n" + TABLE + "```", "~~~\n" + TABLE + "~~~",
                                  "\n".join("    " + line for line in TABLE.splitlines())])
def test_code_tables_are_not_retrieved_data_tables(text):
    assert chart(text) == NO_CHART


def test_truncated_table_tail_declines_but_completed_table_before_truncation_is_safe():
    assert chart(TABLE, truncated=True) == NO_CHART
    assert "bar [10, 20]" in chart(TABLE + "\nExplicação parcialmente recuperada", truncated=True)


@pytest.mark.parametrize("fence", ["```mermaid", "  ```MERMAID", "~~~~mermaid", "```mermaid extra"])
def test_model_mermaid_fences_are_removed(fence):
    marker = fence.strip().split("mermaid")[0] if "mermaid" in fence else "```"
    answer = "Antes.\n" + fence + "\nxychart-beta\nbar [999, 999]\n" + marker + "\nDepois."
    assert strip_model_mermaid(answer) == "Antes.\nDepois."
    assert strip_model_mermaid("Antes.\n" + fence + "\nbar [999]") == "Antes."
    assert strip_model_mermaid("```python\nprint(1)\n```") == "```python\nprint(1)\n```"


def test_controller_not_model_generates_chart_and_retrieval_sequence_is_unchanged():
    result, calls = ask(answer="Texto.\n```mermaid\nxychart-beta\nbar [999, 999]\n```\nFim.")
    assert [path for path, _ in calls] == ["/query_multiple", "/api/chat"]
    assert calls[0][1] == {"file_ids": ["doc1", "doc2"], "query": "Mostre um gráfico de barras", "k": 4}
    prompt = calls[1][1]["messages"]
    assert TABLE in prompt[1]["content"]
    assert CHART_INSTRUCTION.strip() in prompt[0]["content"]
    assert "999" not in result["answer"] and "bar [10, 20]" in result["answer"]
    assert result["answer"].count("```mermaid") == 1
    assert result["retrieval_count"] == 1
    assert result["sources"] == [{"id": "doc1", "name": "fonte_[teste].md", "page": None, "excerpt": TABLE}]
    assert "company-documents?document=doc1" in result["answer"]


def test_table_generated_by_model_is_never_used():
    result, calls = ask(chunks=("Não existe tabela aqui.",), answer=TABLE + "\n```mermaid\nbar [99, 99]\n```")
    assert NO_CHART in result["answer"]
    assert "```mermaid" not in result["answer"]
    assert len(calls) == 2


@pytest.mark.parametrize("question", ["Faça um gráfico de linhas", "gráfico de pizza", "a line chart", "a pie chart",
                                      "gráfico de área", "scatter plot", "gráfico de barras e linhas"])
def test_other_chart_types_are_declined_explicitly_not_silently_replaced(question):
    result, calls = ask(question=question, answer="Texto.\n```mermaid\nbar [999]\n```")
    assert ONLY_BARS in result["answer"]
    assert "```mermaid" not in result["answer"]
    assert [path for path, _ in calls] == ["/query_multiple", "/api/chat"]


def test_prompt_limit_not_excerpt_or_unselected_text_controls_chart_input():
    result, calls = ask(chunks=("Texto. " * 150 + "\n\n" + TABLE,))
    assert TABLE not in result["sources"][0]["excerpt"]
    assert "bar [10, 20]" in result["answer"]
    result, calls = ask(chunks=("x" * 3500, TABLE))
    assert NO_CHART in result["answer"] and TABLE not in calls[1][1]["messages"][1]["content"]
    result, calls = ask(chunks=("x" * 3460 + "\n\n" + TABLE,))
    assert NO_CHART in result["answer"]
    result, calls = ask(chunks=("A", "B", "C", "D", TABLE))
    assert NO_CHART in result["answer"] and TABLE not in calls[1][1]["messages"][1]["content"]


def test_provenance_uses_existing_index_of_table_chunk():
    result, _ = ask(chunks=("Trecho sem tabela.", TABLE))
    assert "Fonte do gráfico: [2]" in result["answer"]
    assert result["retrieval_count"] == 2


@pytest.mark.parametrize("question", ["Resuma os dados.", "Não quero um gráfico", "sem gráfico"])
def test_nonchart_answer_and_system_prompt_are_unchanged(question):
    model_answer = "Texto.\n```mermaid\nbar [999]\n```"
    result, calls = ask(question=question, answer=model_answer)
    assert result["answer"].startswith(model_answer + "\n\n### Documentos consultados")
    assert "Gráfico de barras" not in result["answer"]
    assert CHART_INSTRUCTION.strip() not in calls[1][1]["messages"][0]["content"]


def test_no_ready_or_no_hits_keep_safe_answer_without_model_calls():
    result, calls = ask(ready=False)
    assert result == {"answer": SAFE_ANSWER, "sources": [], "retrieval_count": 0}
    assert calls == []
    result, calls = ask(chunks=())
    assert result == {"answer": SAFE_ANSWER, "sources": [], "retrieval_count": 0}
    assert [path for path, _ in calls] == ["/query_multiple"]
