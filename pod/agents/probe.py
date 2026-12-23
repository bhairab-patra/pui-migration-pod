"""Runtime half of the validation agent: use the page, before and after, and compare what it can do.

Screenshots show how a page looks. These probes show what it does: how many rows a table shows, whether a click on a
column header re-orders them, whether typing in the search box filters them, whether the pager moves, whether a row
checkbox selects. The same probe runs on the baseline and on every step; a behaviour that worked before and does not
now is a failure. Locators pierce the library's shadow DOM. Nothing is typed into a form or submitted.
"""
import re

CONTROLS_JS = """() => {
  const seen = (el) => { const r = el.getBoundingClientRect(); const s = getComputedStyle(el);
    return r.width > 0 && r.height > 0 && s.visibility !== 'hidden' && s.display !== 'none'; };
  const out = {fields: 0, buttons: [], links: [], tabs: 0, checks: 0, selects: 0, headings: []};
  // text put inside a library button is not part of its inner button: ask the library element
  const outer = (el) => { const h = el.getRootNode().host; return h ? h.textContent : ''; };
  const label = (el) => (el.getAttribute('aria-label') || el.getAttribute('title') || el.innerText || el.value || el.getAttribute('placeholder') || outer(el) || '').trim().replace(/\\s+/g, ' ').slice(0, 40);
  const visit = (root) => {
    for (const el of root.querySelectorAll('*')) {
      if (el.shadowRoot) visit(el.shadowRoot);
      const tag = el.tagName.toLowerCase(), role = el.getAttribute('role') || '';
      if (!['input','textarea','select','button','a'].includes(tag) && !role && !/^(h1|h2|h3)$/.test(tag)) continue;
      if (!seen(el)) continue;
      const type = (el.getAttribute('type') || '').toLowerCase();
      if (/^h[123]$/.test(tag)) out.headings.push(label(el));
      else if (tag === 'select' || role === 'listbox' || role === 'combobox') out.selects++;
      else if (tag === 'textarea' || role === 'textbox' || role === 'searchbox' || role === 'spinbutton' || (tag === 'input' && !['hidden','checkbox','radio','button','submit','reset','image'].includes(type))) out.fields++;
      else if ((tag === 'input' && ['checkbox','radio'].includes(type)) || ['checkbox','radio','switch'].includes(role)) out.checks++;
      else if (role === 'tab') out.tabs++;
      else if (tag === 'button' || role === 'button' || role === 'menuitem' || (tag === 'input' && ['button','submit','reset'].includes(type))) out.buttons.push(label(el));
      else if (tag === 'a' && el.getAttribute('href')) out.links.push(label(el));
    }
  };
  visit(document);
  return out;
}"""

ROWS = "tbody tr:not(:has(th)), mat-row, tr.mat-mdc-row, [role=row]:not(:has([role=columnheader])):not(:has(th))"
HEADERS = "th, mat-header-cell, [role=columnheader]"
SORT_HEAD = "th[aria-sort], [role=columnheader][aria-sort], .mat-sort-header, th[class*=sort i], th button, th.sortable, [class*=sortable i]"
SEARCH = "input[type=search], input[placeholder*=ilter i], input[placeholder*=earch i], [role=searchbox]"
NEXT = ("button[aria-label*=next i], [aria-label*='next page' i], .mat-mdc-paginator-navigation-next, "
        "button:has-text('Next'), button:has-text('›'), button:has-text('>')")
CHECK = "tbody input[type=checkbox], mat-row input[type=checkbox], [role=row] [role=checkbox], [role=row] input[type=checkbox]"
LIMIT = 1500


def _texts(table) -> list[str]:
    try:
        return [t.strip() for t in table.locator(ROWS).all_inner_texts()]
    except Exception:
        return []


def _first(page, selector: str):
    try:
        found = page.locator(selector)
        for i in range(min(found.count(), 6)):
            if found.nth(i).is_visible():
                return found.nth(i)
    except Exception:
        pass
    return None


def _table(page, table) -> dict:
    """What one table shows and what it does when used."""
    rows = _texts(table)
    info = {"rows": len(rows), "columns": 0, "sort": None, "filter": None, "page": None, "select": None,
            "hasSort": False, "hasSearch": False, "hasPager": False, "hasSelect": False}
    try:
        info["columns"] = table.locator(HEADERS).count()
        head = _first(table, SORT_HEAD)
        info["hasSort"] = head is not None
        pager = _first(page, NEXT)
        info["hasPager"] = pager is not None
        search = _first(page, SEARCH)
        info["hasSearch"] = search is not None
        check = _first(table, CHECK)
        info["hasSelect"] = check is not None
    except Exception:
        return info
    if len(rows) < 2:
        return info  # nothing to measure on an empty or one-row table
    try:
        if head is not None:
            order = [rows]
            for _ in range(2):
                head.click(timeout=LIMIT)
                page.wait_for_timeout(250)
                order.append(_texts(table))
            info["sort"] = any(order[i] != order[j] for i in range(3) for j in range(i + 1, 3)) if len(set(rows)) > 1 else None
    except Exception:
        info["sort"] = None
    try:
        if search is not None:
            before = len(_texts(table))
            search.fill("zzqqxx9", timeout=LIMIT)
            page.wait_for_timeout(500)
            info["filter"] = len(_texts(table)) < before
            search.fill("", timeout=LIMIT)
    except Exception:
        info["filter"] = None
    try:
        if pager is not None and pager.is_enabled():
            first = _texts(table)
            pager.click(timeout=LIMIT)
            page.wait_for_timeout(300)
            info["page"] = _texts(table) != first
    except Exception:
        info["page"] = None
    try:
        if check is not None:
            check.click(timeout=LIMIT, force=True)
            page.wait_for_timeout(150)
            info["select"] = bool(page.locator("[aria-checked=true], input[type=checkbox]:checked, .mat-mdc-checkbox-checked").count())
    except Exception:
        info["select"] = None
    return info


def inspect(page) -> dict:
    """The behaviour record of one page."""
    try:
        controls = page.evaluate(CONTROLS_JS)
    except Exception:
        controls = {"fields": 0, "buttons": [], "links": [], "tabs": 0, "checks": 0, "selects": 0, "headings": []}
    tables = []
    try:
        found = page.locator("table, [role=table], [role=grid], mat-table")
        for i in range(min(found.count(), 3)):
            tables.append(_table(page, found.nth(i)))
    except Exception:
        pass
    return {**controls, "tables": tables}


def _finding(route: str, severity: str, kind: str, what: str, fix: str = "") -> dict:
    return {"source": "runtime", "unit": route, "severity": severity, "kind": kind, "what": what, "fix": fix, "evidence": route}


def compare(route: str, before: dict | None, after: dict | None) -> tuple[list[dict], list[str], list[str]]:
    """Findings, what was proved to still work, and what could not be tried (no data, nothing to click)."""
    if not before or not after:
        return [], [], []
    findings, proved, unverified = [], [], []
    for i, old in enumerate(before.get("tables", [])):
        new = (after.get("tables") or [])[i] if i < len(after.get("tables", [])) else None
        where = f"{route} table {i + 1}"
        if new is None:
            if old["rows"]:
                findings.append(_finding(route, "fail", "table-gone", f"{where}: a table with {old['rows']} rows is not on the page any more",
                                         "The replacement must render the same rows."))
            continue
        if old["rows"] and not new["rows"]:
            findings.append(_finding(route, "fail", "rows-lost", f"{where}: showed {old['rows']} rows, now shows none",
                                     "Bind the same data array to [data] and check the column keys."))
        elif old["rows"] and new["rows"] != old["rows"]:
            findings.append(_finding(route, "warn", "rows-changed", f"{where}: {old['rows']} rows before, {new['rows']} now (page size or paging default changed?)",
                                     "Set [pageSize] to the old page size."))
        elif not old["rows"]:
            unverified.append(f"{where}: no rows without a back end, so sorting, search, paging and selection could not be tried. "
                              "Add the API answers to pod-validation.json (fixtures).")
        for key, label in (("sort", "sorting by a column header"), ("filter", "typing in the search box"),
                           ("page", "the next-page button"), ("select", "ticking a row")):
            was, now = old.get(key), new.get(key)
            present = {"sort": "hasSort", "filter": "hasSearch", "page": "hasPager", "select": "hasSelect"}[key]
            if was and not now:
                gone = "the control is not there any more" if not new.get(present) else "it no longer has any effect"
                findings.append(_finding(route, "fail", f"{key}-broken", f"{where}: {label} worked before; {gone}",
                                         {"sort": "Set [sortable]=\"true\" and keep (sortChange).", "filter": "Set [searchable]=\"true\".",
                                          "page": "Set [paginated]=\"true\" with the old [pageSize].", "select": "Set [selectable]=\"true\" and handle (selectionChange)."}[key]))
            elif was and now:
                proved.append(f"{where}: {label} works before and after")
            elif old.get(present) and was is None:
                unverified.append(f"{where}: {label} exists but could not be tried")
    for key, label in (("fields", "form fields"), ("tabs", "tabs"), ("checks", "checkboxes and switches"), ("selects", "dropdowns")):
        if after.get(key, 0) < before.get(key, 0):
            findings.append(_finding(route, "warn", f"{key}-fewer", f"{route}: {before[key]} {label} before, {after[key]} now",
                                     "A field may have been dropped, or the library draws it in a way the check cannot see: open the page."))
    lost = _missing(before.get("buttons", []), after.get("buttons", []))
    if lost:
        findings.append(_finding(route, "warn", "buttons-lost", f"{route}: button(s) no longer on the page: " + ", ".join(f"“{b}”" for b in lost[:8]),
                                 "Each button should be a library button, a table row action or a dialog action."))
    lost = _missing(before.get("links", []), after.get("links", []))
    if lost:
        findings.append(_finding(route, "warn", "links-lost", f"{route}: link(s) no longer on the page: " + ", ".join(f"“{b}”" for b in lost[:8]),
                                 "Keep routerLink/href on a library link or menu item."))
    return findings, proved, unverified


def _missing(old: list[str], new: list[str]) -> list[str]:
    """Names in `old` that `new` lacks (a name kept by a different count is not lost). Icon-only names are ignored."""
    norm = lambda s: re.sub(r"[^a-z0-9]+", " ", s.lower()).strip()
    have = {}
    for n in new:
        have[norm(n)] = have.get(norm(n), 0) + 1
    gone = []
    for n in old:
        key = norm(n)
        if len(key) < 3:
            continue
        if have.get(key, 0):
            have[key] -= 1
        else:
            gone.append(n)
    return gone
