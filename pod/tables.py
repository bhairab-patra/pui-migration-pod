"""Look at a table first, then choose the library table that fits what it does. No AI tokens are spent here.

The library has four tables:
  pui-lib-table            rows that are only shown
  pui-lib-data-table       sorting, search, paging, selection, row actions, loading
  pui-lib-expandable-table the same, and a row that opens to show more
  pui-lib-editable-table   rows edited in place, with save and delete
"""
import re
from pathlib import Path

OPEN = re.compile(r"<(table|mat-table|p-table|nz-table|ag-grid-angular)\b", re.I)


def _block(text: str, line: int) -> str:
    """The markup of the table that starts on this (1-based) line."""
    lines = text.split("\n")
    start = sum(len(l) + 1 for l in lines[:max(line - 1, 0)])
    match = OPEN.search(text, start)
    if not match:
        return ""
    close = re.search(rf"</{re.escape(match.group(1))}>", text[match.start():], re.I)
    return text[match.start(): match.start() + close.end()] if close else text[match.start(): match.start() + 6000]


def profile(app: Path, file: str, line: int) -> dict:
    """What this table does: from its template and, for the paging and sorting code, its component."""
    path = app / file
    text = path.read_text(encoding="utf-8", errors="ignore").replace("\r\n", "\n") if path.is_file() else ""
    block = _block(text, line)
    code_path = path.with_suffix(".ts")
    code = code_path.read_text(encoding="utf-8", errors="ignore") if code_path.is_file() and path.suffix == ".html" else ""
    around = block + "\n" + text  # filters and pagers often sit outside the table, in the same template
    has = lambda pattern, where=block: bool(re.search(pattern, where, re.I))
    columns = len(re.findall(r"<th\b|matColumnDef|mat-header-cell|pTemplate=\"header\"", block, re.I))
    found = {
        "columns": columns,
        "sorting": has(r"matSort|mat-sort-header|aria-sort|toggleSort|\(click\)=\"[^\"]*sort|pSortableColumn|sortable"),
        "paging": has(r"mat-paginator|<p-paginator|paginat|pageSize|\bnext\(\)|\bprev\(\)", around),
        "selection": has(r"type=\"checkbox\"|SelectionModel|mat-checkbox|selectable|pTableCheckbox"),
        "expandable": has(r"expand|detail-row|collapse|matRowDef[^>]*when|multiTemplateDataRows|pRowToggler|rowExpansion"),
        "editing": has(r"<input\b|<select\b|<textarea\b|mat-form-field|matInput|\[?\(?ngModel\)?\]?|formControl|pEditableColumn|cellEdit"),
        "actions": has(r"<button\b|mat-icon-button|mat-button|\(click\)=\"(edit|delete|remove|open|view)"),
        "search": has(r"filter|search", around),
        "loading": has(r"isLoading|loading|skeleton|spinner", around),
        "empty": has(r"empty|no data|noData|no results|no records", around),
        "customCells": sorted(set(re.findall(r"<(app-[\w-]+|[a-z]+-[\w-]+)\b", block)))[:6],
    }
    # Choose by behaviour. In-place editing is the clearest signal; a row that opens is next; the rest is a data table
    # when it does anything beyond showing rows.
    cell_inputs = len(re.findall(r"<(input|select|textarea)\b|matInput|formControl", block, re.I))
    if found["editing"] and cell_inputs >= 2 and not found["expandable"]:
        choice, why = "pui-lib-editable-table", "rows are edited in place with fields"
    elif found["expandable"]:
        choice, why = "pui-lib-expandable-table", "a row opens to show more"
    elif found["sorting"] or found["paging"] or found["selection"] or found["actions"] or found["search"] or found["loading"]:
        choice, why = "pui-lib-data-table", "it sorts, pages, selects, filters or has row actions"
    else:
        choice, why = "pui-lib-table", "rows are only shown"
    return {"file": file, "line": line, **found, "use": choice, "because": why}


def describe(app: Path, items: list[dict]) -> str:
    """One short paragraph per table for the AI agent: what it does and which library table to use."""
    out = []
    for item in items:
        p = profile(app, item["file"], item["line"])
        does = [name for name in ("sorting", "paging", "selection", "expandable", "editing", "actions", "search", "loading", "empty")
                if p[name]]
        out.append(f"- {p['file']} line {p['line']}: {p['columns']} columns; does: {', '.join(does) or 'only shows rows'}"
                   + (f"; cells hold {', '.join(p['customCells'])}" if p["customCells"] else "")
                   + f". Use {p['use']} ({p['because']}).")
    return "\n".join(out)
