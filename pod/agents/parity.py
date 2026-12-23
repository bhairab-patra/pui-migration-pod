"""Behaviour parity: what a component DID before a migration step must still be possible after it.

No AI tokens. The template is parsed with the Angular compiler (tools/surface.mjs); the component code is read with
patterns. Two views of the same component, before and after, are compared:

  * plain behaviour  - every event handler, two-way binding, form control, link and validation rule in the old template
                       must still be reachable in the new one;
  * library features - every feature of the old third-party component (mat-table sorting, paging, selection, a dialog
                       result ...) is looked up in catalog/capability-map.json: either the library component is bound
                       with the input/output that carries it, or the feature has no equivalent and the element must stay.

A finding is `fail` (behaviour lost: the step must not stand), `warn` (changed or degraded: a person must look) or
`info`. Every input and output named in the map is checked against the indexed catalog first.
"""
import re
from pathlib import Path
from typing import Callable

from .. import store

MAP = Path(__file__).resolve().parent.parent.parent / "catalog" / "capability-map.json"
_WORDS = {"true", "false", "null", "undefined", "this", "typeof", "in", "of", "if", "else", "new", "return", "let", "var",
          "const", "void", "as", "async", "await", "function", "track", "index", "event", "implicit"}
_CALL = re.compile(r"(?<![\w$.])(?:this\.)?([A-Za-z_$][\w$]*(?:\.[A-Za-z_$][\w$]*)*)\s*\(")
_ASSIGN = re.compile(r"(?<![\w$.=!<>])(?:this\.)?([A-Za-z_$][\w$]*)\s*(?:=|\+=|-=)(?!=)")
_IDENT = re.compile(r"[A-Za-z_$][\w$]*")
_BUILT_IN = [(r"filter|search", {"searchable", "searchChange", "valuesChange"}), (r"sort", {"sortable", "sortChange"}),
             (r"page|paginat", {"paginated", "pageChange", "pageSize", "showPageSelect"})]
_VALIDATION = ("required", "minlength", "maxlength", "pattern", "min", "max")


def load_map() -> dict:
    return store.read_json(MAP, {"features": []})


def _selectors(component: dict) -> list[str]:
    return [s.strip() for s in component["selector"].split(",")]


def library_names(catalog: dict) -> dict[str, dict]:
    """selector -> {"inputs": set, "outputs": set} for every component of the indexed library."""
    out = {}
    for c in catalog.get("components", []):
        for selector in _selectors(c):
            out[selector] = {"inputs": {i["name"] for i in c.get("inputs", [])}, "outputs": set(c.get("outputs", []))}
    return out


def stale_entries(catalog: dict) -> list[str]:
    """Names in the capability map that the indexed library does not have: the map is out of date, so it is not trusted."""
    known, bad = library_names(catalog), []
    for f in load_map()["features"]:
        lib = f.get("library")
        if not lib:
            continue
        pool = [known[u] for u in lib["use"] if u in known]
        if not pool:
            bad.append(f"{f['id']}: none of {', '.join(lib['use'])} exists in the library")
            continue
        for kind in ("inputs", "outputs"):
            for name in lib.get(kind, []):
                if not any(name in p[kind] for p in pool):
                    bad.append(f"{f['id']}: {kind[:-1]} '{name}' is not on {', '.join(lib['use'])}")
    return bad


# ---- reading a component ---------------------------------------------------------------------------------------

def _strip_comments(code: str) -> str:
    return re.sub(r"/\*[\s\S]*?\*/|(?<![:'\"`])//[^\n]*", "", code)


def template_of(code: str, read: Callable[[str], str | None], ts_path: str) -> str:
    """The component's template: its templateUrl file, or the inline template."""
    url = re.search(r"templateUrl\s*:\s*['\"`]([^'\"`]+)['\"`]", code)
    if url:
        base = ts_path.rsplit("/", 1)[0] if "/" in ts_path else ""
        parts = [p for p in (base + "/" + url.group(1)).split("/") if p not in ("", ".")]
        resolved: list[str] = []
        for p in parts:
            resolved.pop() if p == ".." and resolved else resolved.append(p)
        return read("/".join(resolved)) or ""
    inline = re.search(r"\btemplate\s*:\s*`([\s\S]*?)`", code) or re.search(r"\btemplate\s*:\s*'((?:[^'\\]|\\.)*)'", code)
    return inline.group(1) if inline else ""


def members(code: str) -> set[str]:
    """Names the component class itself defines (fields, methods, injected services)."""
    code = _strip_comments(code)
    found = set(re.findall(r"(?:private|public|protected|readonly)\s+(?:readonly\s+)?([A-Za-z_$][\w$]*)\s*[:?=]", code))
    found |= set(re.findall(r"(?:^|[{;}])\s*(?:(?:public|private|protected|static|async|get|set|readonly|override)\s+)*"
                            r"([A-Za-z_$][\w$]*)\s*(?:[(:=!?<])", code, re.M))
    return found - _WORDS - {"constructor", "if", "for", "while", "switch", "catch", "return"}


def _defines_method(code: str, name: str) -> bool:
    return bool(re.search(rf"^\s*(?:(?:public|private|protected|static|async|override)\s+)*{re.escape(name)}\s*[(<]", code, re.M)
                or re.search(rf"^\s*(?:(?:public|private|protected|readonly)\s+)*{re.escape(name)}\s*=\s*(?:async\s*)?(?:\(|function|[\w$]+\s*=>)", code, re.M))


def idents(text: str) -> set[str]:
    return {w for w in _IDENT.findall(re.sub(r"(['\"`])(?:\\.|(?!\1).)*\1", " ", text)) if w not in _WORDS}


def _norm(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", " ", text.lower()).strip()


class Unit:
    """One component, seen before or after: its code, its template and the surface of that template."""

    def __init__(self, key: str, code: str, template: str, surface: dict):
        self.key, self.code, self.template, self.surface = key, _strip_comments(code), template, surface
        self.elements = surface.get("elements", [])
        self.exprs = "\n".join(surface.get("exprs", []))

    def tags(self, pattern: str) -> int:
        rx = re.compile(pattern)
        return sum(1 for e in self.elements if rx.search(e["tag"].lstrip("*")) or any(a["n"].lstrip("*") and rx.search(a["n"].lstrip("*")) and a["k"] == "a" and a["v"] == "" for a in e["attrs"]))

    def attr_names(self) -> list[tuple[dict, dict]]:
        return [(e, a) for e in self.elements for a in e["attrs"]]

    def mentions(self, name: str) -> bool:
        """Is this name still used by the template or the code, other than where it is defined?"""
        root = name.split(".")[0]
        if re.search(rf"(?<![\w$]){re.escape(name)}(?![\w$])", self.exprs):
            return True
        if re.search(rf"(?<![\w$]){re.escape(name.split('.')[-1])}(?![\w$])", self.exprs) and "." in name and root not in members(self.code):
            return True
        uses = len(re.findall(rf"(?<![\w$]){re.escape(name)}(?![\w$])", self.code))
        return uses >= (2 if _defines_method(self.code, name) or name in members(self.code) else 1)


# ---- comparing -------------------------------------------------------------------------------------------------

def _finding(unit: str, severity: str, kind: str, what: str, fix: str = "", evidence: str = "") -> dict:
    return {"source": "static", "unit": unit, "severity": severity, "kind": kind, "what": what, "fix": fix, "evidence": evidence}


def _handlers(before: Unit) -> dict[str, str]:
    """callee -> the event it served, for what the OLD template called on the component."""
    own = members(before.code)
    found: dict[str, str] = {}
    for ev in before.surface.get("events", []):
        expr = ev["expr"]
        for callee in _CALL.findall(expr):
            if callee.split(".")[0] in own and callee.split(".")[0] not in _WORDS:
                found.setdefault(callee, f"({ev['event']}) on <{ev['tag']}> line {ev['line']}")
        for target in _ASSIGN.findall(expr):
            if target in own:
                found.setdefault(target, f"({ev['event']}) sets {target} on <{ev['tag']}> line {ev['line']}")
    return found


def _hit(unit: Unit, detect: dict) -> list[str]:
    """Where the old code shows this feature (empty: not there)."""
    where = []
    scope = detect.get("scope")
    attr = re.compile(detect["attr"]) if detect.get("attr") else None
    tag = re.compile(detect["tag"]) if detect.get("tag") else None
    for e in unit.elements:
        name = e["tag"].lstrip("*")
        if tag and tag.search(name):
            where.append(f"<{name}> line {e['line']}")
        if attr:
            if scope == "row" and not (e["row"] and name.lower() in ("mat-row", "tr")):
                continue
            if scope == "datepicker" and not any(a["n"] == "matDatepicker" for a in e["attrs"]):
                continue
            for a in e["attrs"]:
                if attr.search(a["n"].lstrip("*")):
                    where.append(f"{a['n']} on <{name}> line {e['line']}")
                    break
    if detect.get("code") and re.search(detect["code"], unit.code):
        where.append("component code")
    return where


def _bound(unit: Unit, lib: dict, known: dict) -> tuple[bool, bool]:
    """Does the template bind one of the feature's inputs / outputs on one of the library components?"""
    inputs, outputs = set(lib.get("inputs", [])), set(lib.get("outputs", []))
    got_in = got_out = False
    for e in unit.elements:
        if e["tag"].lstrip("*") not in lib["use"]:
            continue
        for a in e["attrs"]:
            if a["k"] in ("a", "i") and a["n"] in inputs:
                got_in = True
            if a["k"] == "o" and a["n"] in outputs:
                got_out = True
    # two-way [(x)] arrives as input x plus output xChange
    return got_in, got_out


def _features(unit: str, before: Unit, after: Unit, known: dict) -> tuple[list[dict], list[str]]:
    findings, kept = [], []
    for f in load_map()["features"]:
        hits = _hit(before, f["detect"])
        if not hits:
            continue
        owner = f["owner"]
        owners_before, owners_after = before.tags(owner), after.tags(owner)
        if owner == "^$":
            converted = not _hit(after, f["detect"])
        else:
            converted = owners_after < owners_before
        firm = any("component code" != h for h in hits)  # seen in the template, not only guessed from the code
        if not converted:
            kept.append(f"{f['label']}: the original element stays, so nothing changes")
            continue
        if f.get("gap"):
            severity = "fail" if f.get("fallback") == "keep" else "warn"
            findings.append(_finding(unit, severity, "capability-gap", f"{f['label']} had no library equivalent ({hits[0]})",
                                     ("Keep the original element for this feature. " if severity == "fail" else "Accept the loss or keep the original element. ")
                                     + f.get("note", ""), hits[0]))
            continue
        lib = f["library"]
        got_in, got_out = _bound(after, lib, known)
        need = lib.get("need", "inputs")
        ok = {"inputs": got_in, "outputs": got_out, "both": got_in and got_out}[need]
        if ok:
            kept.append(f"{f['label']}: carried by {', '.join(lib['use'][:2])}")
            continue
        wanted = {"inputs": lib["inputs"], "outputs": lib["outputs"], "both": [*lib["inputs"], *lib["outputs"]]}[need]
        findings.append(_finding(unit, "fail" if firm and not f.get("soft") else "warn", "capability-lost",
                                 f"{f['label']} was in the old code ({hits[0]}) but the library component is not bound for it",
                                 f"Bind {' or '.join(wanted)} on {' / '.join(lib['use'][:2])}. {lib.get('why', '')} {f.get('note', '')}".strip(), hits[0]))
    return findings, kept


def _plain(unit: str, before: Unit, after: Unit) -> tuple[list[dict], list[str]]:
    findings, kept = [], []
    handlers = _handlers(before)
    lost = [(h, why) for h, why in handlers.items() if not after.mentions(h)]
    after_attrs = {a["n"].lstrip("*") for _, a in after.attr_names()}
    for handler, why in lost:
        # A handler that only fed a table's own sort / filter / paging is obsolete once the library table does it.
        done_by = next((names for rx, names in _BUILT_IN if re.search(rx, handler, re.I) and names & after_attrs), None)
        if done_by:
            findings.append(_finding(unit, "warn", "handler-obsolete", f"{handler}() is not called any more, but the library does this itself ({', '.join(sorted(done_by & after_attrs))}); try it",
                                     "Check the behaviour by hand; remove the method only when it is really unused.", why))
            continue
        findings.append(_finding(unit, "fail", "handler-lost", f"{handler}() was called by {why}; nothing calls it any more",
                                 f"Call {handler} from the library component's output that replaces that event.", why))
    if handlers and not lost:
        kept.append(f"{len(handlers)} event handlers still reachable")
    for model in dict.fromkeys(before.surface.get("models", [])):
        root = model.split(".")[0].split("[")[0]
        if root not in idents(after.exprs) and not re.search(rf"(?<![\w$]){re.escape(root)}(?![\w$])", "\n".join(a["v"] for _, a in after.attr_names())):
            findings.append(_finding(unit, "fail", "binding-lost", f"two-way binding [(…)]=\"{model}\" is gone: typed values no longer reach the component",
                                     f"Bind [value]/(valueChange) or [(ngModel)] to {model}.", model))
    for control in dict.fromkeys(before.surface.get("controls", [])):
        if control not in after.surface.get("controls", []) and control not in after.exprs:
            findings.append(_finding(unit, "fail", "form-lost", f"form control '{control}' is not bound any more: the form would submit without it",
                                     f"Keep formControlName=\"{control}\" (or [formControl]) on the new field.", control))
    for link in dict.fromkeys(before.surface.get("links", [])):
        if link and link not in after.surface.get("links", []) and link not in after.code and link not in after.exprs:
            findings.append(_finding(unit, "fail", "link-lost", f"navigation to '{link}' is gone", f"Keep routerLink/href '{link}'.", link))
    count = lambda u, rx: sum(1 for _, a in u.attr_names() if re.fullmatch(rx, a["n"].lstrip("*[]"), re.I))
    for rule in _VALIDATION:
        b, a = count(before, rule), count(after, rule + "|" + rule.replace("length", "Length"))
        code_b, code_a = len(re.findall(r"Validators\.", before.code)), len(re.findall(r"Validators\.", after.code))
        if b > a and code_a <= code_b:
            findings.append(_finding(unit, "fail", "validation-lost", f"{b - a} '{rule}' validation rule(s) on fields were dropped and no Validators.* replaces them",
                                     f"Pass {rule} to the library field or add Validators.{rule} to the FormControl.", rule))
    gone = []
    for text in dict.fromkeys(before.surface.get("texts", []) + [t for t in before.surface.get("labels", []) if not t.startswith("{")]):
        n = _norm(text)
        if len(n) > 2 and n not in _norm(" ".join(after.surface.get("texts", []) + after.surface.get("labels", []))) \
                and n not in _norm(after.code + " " + " ".join(a["v"] for _, a in after.attr_names())):
            gone.append(text)
    if gone:
        findings.append(_finding(unit, "warn", "text-lost", f"{len(gone)} visible text(s) no longer appear: " + "; ".join(f"“{t[:40]}”" for t in gone[:6]),
                                 "Check that each text is a label, column header or message of the new component.", gone[0]))
    return findings, kept


def units_of(paths: list[str], read: Callable[[str], str | None]) -> dict[str, tuple[str, str]]:
    """Group changed files into components: key -> (code, template). A .html belongs to the .ts of the same name."""
    keys: dict[str, None] = {}
    for p in paths:
        if p.endswith((".spec.ts", ".d.ts")):
            continue
        if p.endswith(".html"):
            ts = p[:-5] + ".ts"
            keys[ts if read(ts) is not None else p] = None
        elif p.endswith(".ts"):
            keys[p] = None
    out = {}
    for key in keys:
        code = read(key) if key.endswith(".ts") else ""
        template = (read(key) or "") if key.endswith(".html") else template_of(code or "", read, key)
        if not template and key.endswith(".ts"):
            template = read(key[:-3] + ".html") or ""  # same name, next to the code
        out[key] = (code or "", template)
    return out


def surfaces(units: dict[str, tuple[str, str]]) -> dict[str, dict]:
    if not units:
        return {}
    payload = store.dumps({"units": [{"id": k, "template": t, "name": k} for k, (_, t) in units.items() if t]})
    return store.run_node("surface.mjs", stdin=payload)["units"]


def compare(paths: list[str], read_before: Callable[[str], str | None], read_after: Callable[[str], str | None],
            catalog: dict) -> dict:
    """The static half of the validation agent. Returns {ok, findings, preserved, units, stale}."""
    before_units, after_units = units_of(paths, read_before), units_of(paths, read_after)
    before_surf, after_surf = surfaces(before_units), surfaces(after_units)
    known = library_names(catalog)
    findings, preserved, checked = [], [], 0
    for key, (code_b, tpl_b) in before_units.items():
        if key not in after_units or not tpl_b and not code_b or read_after(key) is None:
            continue  # a new file has nothing to lose; a file the dead-code step removed because nothing uses it is not a loss
        code_a, tpl_a = after_units[key]
        before = Unit(key, code_b, tpl_b, before_surf.get(key, {}))
        after = Unit(key, code_a, tpl_a, after_surf.get(key, {}))
        if tpl_b and not before.surface.get("elements") and before.surface.get("errors"):
            continue  # could not read the old template: nothing to compare with, and not a reason to fail
        checked += 1
        if tpl_a and not after.surface.get("elements") and after.surface.get("errors"):
            findings.append(_finding(key, "fail", "template-unreadable", "the new template does not parse: " + after.surface["errors"][0][:160]))
            continue
        for part in (_plain(key, before, after), _features(key, before, after, known)):
            findings += part[0]
            preserved += [f"{key}: {p}" for p in part[1]]
    return {"ok": not any(f["severity"] == "fail" for f in findings), "findings": findings, "preserved": preserved,
            "units": checked, "stale": stale_entries(catalog)}


def must_stay(app: Path, files: list[str], catalog: dict, owner: str) -> list[str]:
    """Features of elements like `owner` in these files that no library component has: such an element is right to stay."""
    def read(path: str) -> str | None:
        p = app / path
        return p.read_text(encoding="utf-8", errors="ignore") if p.is_file() else None

    units = units_of(files, read)
    surf = surfaces(units)
    return sorted({f["label"] for key, (code, tpl) in units.items() for unit in [Unit(key, code, tpl, surf.get(key, {}))]
                   for f in load_map()["features"]
                   if f.get("gap") and f.get("fallback") == "keep" and re.search(owner, f["owner"]) and _hit(unit, f["detect"])})


# ---- before a change: tell the AI agent what must survive --------------------------------------------------------

def contract(app: Path, files: list[str], catalog: dict) -> str:
    """Words for the AI agent: which behaviours these files have, which library inputs carry them, which cannot move."""
    def read(path: str) -> str | None:
        p = app / path
        return p.read_text(encoding="utf-8", errors="ignore") if p.is_file() else None

    units = units_of(files, read)
    surf = surfaces(units)
    lines = []
    for key, (code, tpl) in units.items():
        unit = Unit(key, code, tpl, surf.get(key, {}))
        handlers = sorted(_handlers(unit))
        if handlers:
            lines.append(f"- {key}: these component methods are called from the template and must still be called after the change: {', '.join(handlers[:14])}.")
        for f in load_map()["features"]:
            hits = _hit(unit, f["detect"])
            if not hits or not unit.tags(f["owner"]) and f["owner"] != "^$":
                continue
            if f.get("gap"):
                lines.append(f"- {key}: {f['label']} has NO library equivalent ({f.get('note', '')}) -> "
                             + ("do NOT convert this element; list it in `kept`." if f.get("fallback") == "keep" else "converting loses it: say so in notes."))
            else:
                lib = f["library"]
                lines.append(f"- {key}: {f['label']} must carry over: on {lib['use'][0]} bind {', '.join([*lib['inputs'][:3], *lib['outputs'][:2]])}. {lib.get('why', '')}".strip())
    return "\n".join(lines[:40])
