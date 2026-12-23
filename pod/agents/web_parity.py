"""Validation agent for React and plain HTML: is everything a file did before still there after the step?

It reads the code before and after, so it costs nothing and needs no back end. A loss is repaired by the AI agent; what
cannot be repaired is put back as it was. Angular templates have their own, deeper comparison (tools/surface.mjs)."""
import re
from pathlib import Path

from .. import shell

MARKUP = (".jsx", ".tsx", ".js", ".html", ".htm")
_WORDS = set("if else return const let var function new true false null undefined this event e ev evt async await typeof void "
             "window document console log target value checked preventDefault stopPropagation current detail props state".split())
NATIVE = {"button", "input", "select", "textarea", "table"}


def _balanced(text: str, start: int) -> int:
    """Position after the `}` that closes the `{` at `start`."""
    depth, quote, i = 0, "", start
    while i < len(text):
        c = text[i]
        if quote:
            if c == "\\":
                i += 1
            elif c == quote:
                quote = ""
        elif c in "\"'`":
            quote = c
        elif c == "{":
            depth += 1
        elif c == "}":
            depth -= 1
            if not depth:
                return i + 1
        i += 1
    return len(text)


def _tag_end(text: str, start: int) -> int:
    i = start
    while i < len(text):
        if text[i] == "{":
            i = _balanced(text, i)
            continue
        if text[i] in "\"'":
            end = text.find(text[i], i + 1)
            i = len(text) if end < 0 else end + 1
            continue
        if text[i] == ">":
            return i + 1
        i += 1
    return len(text)


def elements(text: str, name: str) -> list[str]:
    """The opening tags whose name matches, attributes included."""
    return [text[m.start():_tag_end(text, m.end())] for m in re.finditer(rf"<(?:{name})(?=[\s/>])", text)]


def _handlers(text: str) -> set[str]:
    """Functions called by event handlers in the markup."""
    code = [text[m.end() - 1:_balanced(text, m.end() - 1)] for m in re.finditer(r"\son[A-Za-z]+=\{", text)]
    code += [m[2] for m in re.finditer(r"\son[a-z]+=([\"'])(.*?)\1", text, re.S)]
    names = set()
    for part in code:
        names |= set(re.findall(r"(?<![\w.$])([A-Za-z_$][\w$]*)\s*\(", part))
        if single := re.fullmatch(r"\{\s*([A-Za-z_$][\w$]*)\s*\}", part):
            names.add(single[1])
    return {n for n in names if n not in _WORDS and len(n) > 1}


def _uses(text: str, name: str) -> int:
    return len(re.findall(rf"(?<![\w$]){re.escape(name)}(?![\w$])", text))


def _links(text: str) -> set[str]:
    found = set()
    for tag in elements(text, "a|Link|NavLink"):
        found |= {m[2] for m in re.finditer(r"\s(?:href|to)=\{?([\"'])(.*?)\1", tag)}
    return {u for u in found if u not in ("", "#") and not u.lower().startswith("javascript:")}


def _names(text: str) -> set[str]:
    return {m[2] for tag in elements(text, r"input|select|textarea|button|pui-lib-[\w-]+")
            for m in re.finditer(r"\sname=\{?([\"'])(.*?)\1", tag) if m[2]}


def _submits(text: str) -> bool:
    if "requestSubmit" in text or ".submit(" in text:
        return True
    for tag in elements(text, "button"):
        kind = re.search(r"\stype=\{?[\"'](\w+)", tag)
        if not kind or kind[1].lower() == "submit":
            return True
    return any(re.search(r"\stype=\{?[\"'](?:submit|image)", t, re.I) for t in elements(text, "input|pui-lib-button|pui-lib-icon-button"))


def _count(text: str, word: str, names: str = r"input|select|textarea|button|pui-lib-[\w-]+") -> int:
    return sum(bool(re.search(rf"\s{word}(?=[\s=/>]|$)", tag)) for tag in elements(text, names))


def compare(path: str, old: str, new: str, others: str = "", scripts: str = "", react: int | None = None,
            outputs: set[str] = frozenset()) -> tuple[list[dict], list[str]]:
    """Findings and what was proved kept. `others`: the rest of the app's code (who refers to an id?); `scripts`: the
    scripts a page loads; `react`: the React major version, None for plain HTML."""
    found, kept = [], []

    def lost(kind: str, what: str, fix: str) -> None:
        found.append({"source": "static", "unit": path, "severity": "fail", "kind": kind, "what": what, "fix": fix, "evidence": path})

    for name in sorted(_handlers(old)):
        # a function declared in this file is named once by its declaration, so a use must be a second mention
        declared = bool(re.search(rf"(?:function\s+{re.escape(name)}\b|(?:const|let|var)\s+(?:{re.escape(name)}\b|[\[{{][^=;]*\b{re.escape(name)}\b))", new))
        if _uses(new, name) < 1 + declared and not _uses(scripts, name) > 1:
            lost("handler-lost", f"the action {name}() is no longer started by anything", "Call it from the matching event of the library element.")
        else:
            kept.append(f"{path}: action {name}()")
    for name in sorted(_names(old) - _names(new)):
        if not re.search(rf"\bname[\"']?\s*[:=]\s*\{{?\s*[\"'`]{re.escape(name)}[\"'`]", new):
            lost("field-name-lost", f"the field name=\"{name}\" is gone, so the form no longer sends it", "Keep the name attribute on the library field.")
    for link in sorted(_links(old)):
        if not re.search(rf"[\"'`]{re.escape(link)}[\"'`]", new):
            lost("link-lost", f"the link to {link} is gone", "Keep the link, or put it in the header's navLinks or the sidebar's items.")
        else:
            kept.append(f"{path}: link {link}")
    ids = lambda text: {m[2] for m in re.finditer(r"\sid=\{?([\"'])(.*?)\1", text) if m[2]}
    for name in sorted(ids(old) - ids(new)):
        refers = rf"#{re.escape(name)}(?![\w-])|getElementById\(\s*[\"'`]{re.escape(name)}[\"'`]|(?:for|htmlFor|aria-\w+)=[\"']{re.escape(name)}[\"']"
        if re.search(refers, new) or re.search(refers, others):
            lost("id-lost", f"id=\"{name}\" is gone, but code or styles still use it", "Put the same id on the element that replaces it.")
    for word, says in (("required", "a required field"), ("disabled", "a disabled state")):
        if _count(new, word) < _count(old, word) and _uses(new, word) < _uses(old, word):
            lost(f"{word}-lost", f"{says} is gone ({_count(old, word)} before, {_count(new, word)} now)", f"Keep {word} on the library element.")
    if elements(old, "form") and _submits(old) and elements(new, "form") and not _submits(new):
        lost("submit-lost", "nothing submits the form any more", "Use <pui-lib-button type=\"submit\">.")
    for m in re.finditer(r"<(pui-lib-(?:app-shell|card|modal|side-panel|tabs|accordion|popover|form-dialog|hero-card))(?=[\s/>])", new):
        end = _tag_end(new, m.end())
        if not new[m.start():end].endswith("/>") and new[end:].split(f"</{m[1]}>")[0].strip():
            lost("content-moved", f"<{m[1]}> has the app's content inside it; the library moves it into itself, where events, scripts and "
                 "styles cannot reach it", "Fill it through its data inputs only, or keep the app's own element.")
    if react is None:
        for tag in elements(new, "pui-lib-card"):
            if re.search(r"\sdata=", tag):
                lost("property-dead", "data written as an HTML attribute stays text, so the card is empty",
                     "Set element.data = {...} in a script, after customElements.whenDefined('pui-lib-card').")
        code = scripts + "\n".join(re.findall(r"<script\b(?![^>]*\ssrc=)[^>]*>(.*?)</script>", new, re.S | re.I))
        for tag in sorted(NATIVE):
            if elements(old, tag) and not elements(new, tag):
                asks = rf"(?:querySelector(?:All)?|closest|matches|\$)\(\s*[\"'`](?:[^\"'`]*[\s>,(])?{tag}(?![\w-])|getElementsByTagName\(\s*[\"'`]{tag}"
                if re.search(asks, code):
                    lost("selector-broken", f"a script still looks for <{tag}>, and the page has none any more",
                         f"Change the script's selector to the library element that replaced <{tag}>.")
        if elements(old, "select") and not elements(new, "select") and re.search(r"\.selectedIndex|\.selectedOptions|new Option\(|\.options\b(?!\s*=[^=])", code):
            lost("select-api", "a script uses the options or selectedIndex of a <select>, which the library select does not have",
                 "Read element.value, set element.options = [{label, value}], or keep the native <select>.")
        for tag in elements(new, r"pui-lib-[\w-]+"):
            if name := re.search(r"\s([a-z]+[A-Z]\w*)=", tag):
                lost("attribute-case", f"attribute {name[1]} in HTML is read as {name[1].lower()}, which the library does not know",
                     "Write it in kebab-case, or set it as a property in a script.")
    else:
        found += _react(path, new, react, outputs, lost)
    return found, kept


def _react(path: str, new: str, version: int, outputs: set[str], lost) -> list[dict]:
    """Mistakes React does not report: the page shows, but the element gets no value or never answers."""
    for tag in elements(new, r"pui-lib-[\w-]+"):
        name = re.match(r"<([\w-]+)", tag)[1]
        attributes = re.findall(r"\s([A-Za-z][\w-]*)=(\{?)", tag)
        for attribute, _ in attributes:
            event = attribute[2:]
            if version < 19 and attribute.startswith("on") and event in outputs:
                lost("event-dead", f"{attribute} on <{name}> does nothing in React {version}", "Use a ref and addEventListener in useEffect.")
            elif attribute.startswith("on") and event[:1].isupper() and event[:1].lower() + event[1:] in outputs:
                right = "on" + event[:1].lower() + event[1:]
                lost("event-dead", f"{attribute} on <{name}> never fires: the event is {event[:1].lower() + event[1:]}",
                     f"Write {right}={{...}}." if version >= 19 else "Use a ref and addEventListener in useEffect.")
        if version < 19:
            if any(a == "className" for a, _ in attributes):
                lost("class-lost", f"className on <{name}> is not applied in React {version}", "Write class=\"...\" on library elements.")
            for m in re.finditer(r"\s([A-Za-z]\w*)=\{\s*[\[{]", tag):
                if m[1] not in ("style", "ref"):
                    lost("property-dead", f"{m[1]} on <{name}> is an object, which React {version} turns into text",
                         "Set it as a property through a ref, or pass JSON.stringify(...) if the library accepts a string.")
    return []


def _linked(app: Path, page: Path, text: str) -> str:
    code = ""
    for source in re.findall(r"<script\b[^>]*\ssrc=[\"']([^\"'?#]+)", text, re.I):
        file = (app / source.lstrip("/")) if source.startswith("/") else page.parent / source
        if "platform-ui/" not in source and file.is_file() and file.stat().st_size < 400_000:
            code += file.read_text(encoding="utf-8", errors="ignore") + "\n"
    return code


def check(repo: Path, app: Path, version: int | None, catalog: dict) -> dict:
    """Every file this step changed, against how it was."""
    from . import web
    shell.git(repo, "add", "-A")
    names = [n for n in shell.git(repo, "diff", "--cached", "--name-only", "--diff-filter=M", "-z", "HEAD").split("\0")
             if n.endswith(MARKUP) and web.ELEMENTS_DIR not in n]
    framework = "html" if version is None else "react"
    code = {p: web.text_of(app / p) for p in web.source_files(app, framework)}
    styles = "".join(web.text_of(p) for p in app.rglob("*.css") if not web.SKIP & set(p.relative_to(app).parts))
    outputs = {o for c in catalog.get("components", []) for o in c.get("outputs", [])} - {"change"}  # onChange is React's own name
    findings, kept = [], []
    for name in names:
        file = repo / name
        old, new = shell.git(repo, "show", f"HEAD:{name}"), web.text_of(file)
        own = file.relative_to(app).as_posix() if file.is_relative_to(app) else name
        others = styles + "\n".join(t for p, t in code.items() if p != own)
        # Something moved to another file of this step is not lost.
        moved = "\n".join(web.text_of(repo / n) for n in names if n != name)
        found, good = compare(name, old, new, others, _linked(app, file, new), version, outputs)
        for f in found:
            what = re.search(r"action (\w+)\(\)|name=\"([^\"]+)\"|link to (\S+) is", f["what"])
            target = what and next(g for g in what.groups() if g)
            if f["kind"] in ("handler-lost", "field-name-lost", "link-lost") and _uses(moved, target) and not _uses(
                    "\n".join(shell.git(repo, "show", f"HEAD:{n}") for n in names if n != name), target):
                continue
            findings.append(f)
        kept += good
    return {"ok": not findings, "findings": findings, "preserved": kept, "units": names, "stale": []}
