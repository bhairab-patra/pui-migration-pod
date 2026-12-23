"""Custom blocks: markup a person wrote that has no standard name (`<a class="cat" ...>` tiles, hand-made cards, list rows).
No list of names can find them, so they are found by what they look like and do:
  styled like a component (the class has a border, radius, shadow or background) AND repeated (*ngFor / @for) or clickable.
Finding is free (no AI). The AI agent then decides, per block, which library component replaces it, or keeps it with a reason.
`pod-migration.json` in the app folder can correct it: {"blocks": [{"match": "a.cat", "as": "card"}, {"match": ".promo", "keep": true}]}."""
import json
import re
from html.parser import HTMLParser
from pathlib import Path

ELEMENT = "custom-block"
DEFAULT = "the closest library component (or keep it, with the reason)"
TAGS = {"a", "div", "li", "article", "section", "span", "figure"}
BOX = re.compile(r"(^|[;\s{])(border(?!-collapse|-spacing)[\w-]*|box-shadow|border-radius|background(?!-position|-size|-repeat)[\w-]*)\s*:", re.I)
LAYOUT = re.compile(r"^(container(-fluid)?|row|col(-[\w]+)*|wrapper|content|layout|grid|flex|spacer|clearfix|"
                    r"[dmp][trblxy]?-[\w-]+|text-[\w-]+|justify-[\w-]+|align-[\w-]+|gap-[\w-]+|w-\d+|h-\d+|active|disabled|ng-[\w-]+)$")
SKIP_DIRS = {"node_modules", "dist", ".angular", ".pod-dist", "vendor", "coverage", "e2e", "target"}


def hints(app: Path) -> list[dict]:
    path = app / "pod-migration.json"
    try:
        return list(json.loads(path.read_text(encoding="utf-8-sig")).get("blocks") or []) if path.is_file() else []
    except (OSError, ValueError):
        return []


def _selector(text: str):
    match = re.fullmatch(r"([a-zA-Z][\w-]*)?((?:\.[\w-]+)*)", (text or "").strip())
    return (match[1] or "", [c for c in match[2].split(".") if c]) if match else None


def _hinted(hint: dict, file: str, tag: str, classes: list[str]) -> bool:
    parsed = _selector(hint.get("match", ""))
    if not parsed or (hint.get("file") and hint["file"] not in file):
        return False
    return (not parsed[0] or parsed[0] == tag) and all(c in classes for c in parsed[1]) and bool(parsed[0] or parsed[1])


def _rules(text: str) -> dict[str, str]:
    """class -> the declarations written for it (flat rules; enough to tell a styled box from layout)."""
    text = re.sub(r"/\*.*?\*/", "", text, flags=re.S)
    found: dict[str, str] = {}
    for selectors, body in re.findall(r"([^{}]+)\{([^{}]*)\}", text):
        for cls in re.findall(r"\.([A-Za-z_][\w-]*)", selectors):
            found[cls] = found.get(cls, "") + body + ";"
    return found


def styles_for(app: Path, template: str) -> dict[str, str]:
    base = (app / template).with_suffix("")
    files = [base.with_suffix(ext) for ext in (".css", ".scss", ".sass", ".less")]
    files += [app / "src" / f"styles{ext}" for ext in (".css", ".scss")]
    rules: dict[str, str] = {}
    for file in files:
        if file.is_file():
            for cls, body in _rules(file.read_text(encoding="utf-8", errors="ignore")).items():
                rules[cls] = rules.get(cls, "") + body
    return rules


def _loop_lines(text: str) -> list[tuple[int, int]]:
    """Line ranges of @for { ... } blocks."""
    spans = []
    for m in re.finditer(r"@for\s*\([^)]*\)\s*\{", text):
        depth, i = 0, m.end() - 1
        while i < len(text):
            depth += (text[i] == "{") - (text[i] == "}")
            if depth == 0:
                break
            i += 1
        spans.append((text.count("\n", 0, m.start()) + 1, text.count("\n", 0, i) + 1))
    return spans


class _Walk(HTMLParser):
    def __init__(self, text: str):
        super().__init__(convert_charrefs=False)
        self.lines = text.splitlines()
        self.loops = _loop_lines(text)
        self.stack: list[dict] = []
        self.out: list[dict] = []

    def handle_starttag(self, tag, attrs):
        if tag in ("br", "img", "input", "hr", "meta", "link"):
            return
        names = {k: (v or "") for k, v in attrs}
        line = self.getpos()[0]
        looped = "*ngfor" in names or any(s["looped"] for s in self.stack) or any(a <= line <= b for a, b in self.loops)
        self.stack.append({"tag": tag, "attrs": names, "line": line, "looped": looped})

    def handle_startendtag(self, tag, attrs):
        pass

    def handle_endtag(self, tag):
        for i in range(len(self.stack) - 1, -1, -1):
            if self.stack[i]["tag"] == tag:
                node = self.stack[i]
                del self.stack[i:]
                node["end"] = self.getpos()[0]
                self.out.append(node)
                return


def _clickable(attrs: dict) -> bool:
    return any(k in attrs for k in ("(click)", "routerlink", "[routerlink]", "href", "[href]", "[attr.href]", "(keydown.enter)", "role"))


def _units(app: Path):
    """(file, template text, line the text starts at, extra css): .html templates, and templates written inside a component's TypeScript."""
    for html in sorted((app / "src").rglob("*.html")):
        if not SKIP_DIRS & set(html.relative_to(app).parts):
            yield html.relative_to(app).as_posix(), html.read_text(encoding="utf-8", errors="ignore"), 1, ""
    for ts in sorted((app / "src").rglob("*.ts")):
        if SKIP_DIRS & set(ts.relative_to(app).parts) or ts.name.endswith((".spec.ts", ".d.ts")):
            continue
        code = ts.read_text(encoding="utf-8", errors="ignore")
        template = re.search(r"\btemplate\s*:\s*`([\s\S]*?)`", code)
        if not template:
            continue
        found_styles = re.search(r"\bstyles\s*:\s*(\[?)", code)  # a string (Angular 17+) or an array of strings
        tail = code[found_styles.end():] if found_styles else ""
        tail = tail[:tail.index("]")] if found_styles and found_styles[1] and "]" in tail else tail
        styles = "\n".join(re.findall(r"`([\s\S]*?)`", tail) if found_styles and found_styles[1] else re.findall(r"`([\s\S]*?)`", tail)[:1])
        yield ts.relative_to(app).as_posix(), template[1], code.count("\n", 0, template.start(1)) + 1, styles


def find(app: Path, known: set[tuple[str, int]]) -> list[dict]:
    """Candidates in every Angular template; `known` is (file, line) of what the standard scan already counts."""
    chosen = hints(app)
    found = []
    for file, text, first, inline_css in _units(app):
        walk = _Walk(text)
        try:
            walk.feed(text)
            walk.close()
        except Exception:
            continue
        css = styles_for(app, file) if file.endswith(".html") else styles_for(app, "src/none.html")
        for cls, body in _rules(inline_css).items():
            css[cls] = css.get(cls, "") + body
        taken: list[tuple[int, int]] = []  # outermost block only: its children come along
        for node in sorted(walk.out, key=lambda n: (n["line"], -n.get("end", 0))):
            tag, attrs, local = node["tag"], node["attrs"], node["line"]
            line = local + first - 1
            classes = [c for c in attrs.get("class", "").split() if c]
            forced = next((h for h in chosen if _hinted(h, file, tag, classes) and h.get("as")), None)
            if (tag not in TAGS and not forced) or (file, line) in known or any(a <= line <= b for a, b in taken):
                continue
            if any(c.startswith("pui-") for c in classes):
                continue
            end = node.get("end", local) + first - 1
            if any(_hinted(h, file, tag, classes) and h.get("keep") for h in chosen):
                taken.append((line, end))
                continue
            styled = [c for c in classes if not LAYOUT.match(c) and BOX.search(css.get(c, ""))]
            looped, clickable = node["looped"], _clickable(attrs)
            why = [w for ok, w in ((styled, "styled like a component: " + ", ".join(f".{c}" for c in styled[:3])),
                                   (looped, "repeated (*ngFor / @for)"), (clickable, "clickable or a link")) if ok]
            if not forced and not ((styled and (looped or clickable)) or (looped and clickable and classes)):
                continue
            taken.append((line, end))
            snippet = "\n".join(walk.lines[local - 1:min(end - first + 1, local + 24)])[:900]
            found.append({"element": ELEMENT, "replacement": f"the library {forced['as']} (as pod-migration.json says)" if forced else DEFAULT,
                          "file": file, "line": line, "tag": tag, "class": " ".join(classes), "why": why or ["named in pod-migration.json"],
                          "snippet": snippet, "css": {c: css[c][:300] for c in classes if c in css}})
    return found


def candidates(app: Path, known: set[tuple[str, int]]) -> list[dict]:
    return find(app, known)


def describe(items: list[dict]) -> str:
    """For the AI agent: what each block is, why it was picked, its CSS and its markup."""
    lines = []
    for i in items[:25]:
        css = "; ".join(f".{c} {{{v.strip()[:200]}}}" for c, v in (i.get("css") or {}).items())
        lines.append(f"- {i['file']}:{i['line']} <{i.get('tag', '')} class=\"{i.get('class', '')}\"> ({'; '.join(i.get('why', []))})"
                     + (f"\n  CSS: {css}" if css else "") + f"\n  Markup:\n{i.get('snippet', '')}")
    more = len(items) - 25
    return "\n".join(lines) + (f"\n(and {more} more of the same kind in these files)" if more > 0 else "")
