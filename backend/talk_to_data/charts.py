"""Optional bar charts from retrieved text only; no model, dependencies or aggregation."""
import re
import unicodedata
from decimal import Decimal
from html import escape

SCOPE = "Tabela simples recuperada; confirme a fonte."
NO_CHART = ("Não gerei gráfico: os trechos consultados não contêm uma única tabela simples "
            "com duas colunas e 2–12 linhas numéricas completas e inequívocas. "
            "Disponibilize essa tabela no documento e confirme a fonte.")
CHART_INSTRUCTION = (" O gráfico é gerado pelo controlador a partir da tabela recuperada; "
                     "responde apenas em texto, sem código Mermaid ou outro código de gráfico.")
_KEYWORD = r"\b(?:graficos?|charts?|plots?|barras?|bars?)\b"
ONLY_BARS = "Esta opção leve suporta apenas gráficos de barras, não linhas, pizza ou outros tipos. Peça um gráfico de barras da tabela."


def _plain(text):
    return "".join(c for c in unicodedata.normalize("NFKD", text.lower()) if not unicodedata.combining(c))


def chart_requested(question):
    text = _plain(question)
    if not re.search(_KEYWORD, text):
        return False
    # A clear opt-out wins, including "não quero um gráfico" and "no chart".
    return not re.search(r"\b(?:sem|nao|nunca|without|no|not|never|don'?t|do not)\b"
                         r"[^.!?;\n]{0,70}" + _KEYWORD, text)


def strip_model_mermaid(answer):
    lines, output, fence = answer.splitlines(), [], None
    for line in lines:
        opening = re.match(r"^\s*(`{3,}|~{3,})\s*mermaid\b.*$", line, re.I)
        if fence is None and opening:
            fence = opening.group(1)
        elif fence is not None:
            if re.fullmatch(r"\s*" + re.escape(fence[0]) + "{" + str(len(fence)) + r",}\s*", line):
                fence = None
        else:
            output.append(line)
    return "\n".join(output).strip()


def _number(raw):
    if not re.fullmatch(r"[+-]?[0-9]+(?:[.,][0-9]+)?", raw):
        return None
    parts = re.split(r"[.,]", raw.lstrip("+-"))
    if len(parts) == 2 and len(parts[0]) <= 3 and int(parts[0]) != 0 and len(parts[1]) == 3:
        return None  # 1.234 / 1,234 could mean thousands, not decimals.
    value = Decimal(raw.replace(",", "."))
    return value if value.is_finite() and value.copy_abs() <= Decimal("1e12") else None


def _label(raw):
    # Whitelisted quoted text cannot close the string or introduce HTML/directives.
    return " ".join("".join(c if c.isalnum() or c in " .,:;()-_/%$€£" else " "
                            for c in raw if not unicodedata.category(c).startswith("C")).split())


def _cell(raw):
    clean = "".join(c for c in raw if not unicodedata.category(c).startswith("C"))
    return re.sub(r"([\\`*_{}\[\]#!|~])", r"\\\1", escape(clean, quote=True))


def _table(block):
    cells = []
    for line in block:
        line = line.strip()
        line = line[1:] if line.startswith("|") else line
        line = line[:-1] if line.endswith("|") else line
        cells.append(tuple(part.strip() for part in line.split("|")))
    if not 4 <= len(cells) <= 14 or any(len(row) != 2 for row in cells):
        return None
    header, separator, *rows = cells
    if not all(re.fullmatch(r":?-{3,}:?", cell) for cell in separator):
        return None
    if any(not _label(cell) or len(cell) > 80 or re.search(r"[`\"'<>{}\\\[\]#\x00-\x1f]", cell)
           or re.search(r"\b(?:ignore|ignora\w*|desconsider\w*|forget|obey|prompt|comandos?|"
                        r"rules|regras|responda|execute|executa\w*|system|sistema|assistant|"
                        r"assistente|javascript|script|mermaid|click|init|instru\w*)\b", cell, re.I)
           for cell in header):
        return None
    numeric = [column for column in (0, 1) if all(_number(row[column]) is not None for row in rows)]
    if len(numeric) != 1:
        return None
    column = numeric[0]
    separators = {c for row in rows for c in row[column] if c in ".,"}
    labels = [_label(row[1 - column]) for row in rows]
    if len(separators) > 1 or not all(labels) or len(set(labels)) != len(labels):
        return None
    return header, tuple(rows), column


def chart_from_chunks(chunks, question=""):
    """Chunks are (exact prompt content, {name, index, truncated}) pairs.

    Never join chunks or select between different tables. Identical overlap may
    be deduplicated, with provenance pointing to its first retrieved occurrence.
    """
    if re.search(r"\b(?:linhas?|line|pie|pizza|torta|scatter|dispersao|area|histograma|"
                 r"histogram|donut|rosca|heatmap|mapa de calor|radar)\b", _plain(question)):
        return ONLY_BARS
    tables, invalid = {}, False
    for content, source in chunks:
        lines, block, fence = content.splitlines(), [], None
        for index, line in enumerate(lines + [""]):
            marker = re.match(r"^\s*(`{3,}|~{3,})", line)
            if marker:
                if fence is None:
                    fence = marker.group(1)[0]
                elif marker.group(1)[0] == fence:
                    fence = None
                invalid = invalid or bool(block)
                block = []
                continue
            if fence is not None:
                continue
            if "|" in line and not line.startswith(("    ", "\t")):
                block.append(line)
                continue
            if block:
                table = _table(block)
                if table is None or (index == len(lines) and source.get("truncated")):
                    invalid = True
                else:
                    tables.setdefault(table, source)
                block = []
    if invalid or len(tables) != 1:
        return NO_CHART
    (header, rows, column), source = next(iter(tables.items()))
    numbers = [_number(row[column]) for row in rows]
    lower, upper = min(Decimal(0), *numbers), max(Decimal(0), *numbers)
    if lower == upper:
        upper = Decimal(1)
    labels = ", ".join('"' + _label(row[1 - column]) + '"' for row in rows)
    series = ", ".join(format(value, "f") for value in numbers)
    y_label, x_label = _label(header[column]), _label(header[1 - column])
    chart = (f'```mermaid\nxychart-beta\n    title "{y_label} por {x_label}"\n'
             f'    x-axis "{x_label}" [{labels}]\n'
             f'    y-axis "{y_label}" {format(lower, "f")} --> {format(upper, "f")}\n'
             f'    bar [{series}]\n```')
    fallback = "\n".join("| " + " | ".join(_cell(cell) for cell in row) + " |"
                         for row in [header, ("---", "---"), *rows])
    return (f"### Gráfico de barras\n\n{SCOPE}\n\n"
            f"Fonte do gráfico: [{source['index']}] {_cell(source['name'])}.\n\n{chart}\n\n"
            f"**Dados exatos da tabela recuperada (alternativa acessível):**\n\n{fallback}")
