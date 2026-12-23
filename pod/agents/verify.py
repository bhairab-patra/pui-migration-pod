"""Verification: the app must build; then compare screenshots and console errors with the baseline."""
import fnmatch
import functools
import json
import os
import re
import threading
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from .. import shell
from . import probe, web, web_parity


def _build(app: Path, log: Path, framework: str = "angular") -> tuple[bool, str]:
    if os.environ.get("POD_FAKE_BUILD"):  # tests only
        broken = any("POD_BREAK" in p.read_text(encoding="utf-8", errors="ignore")
                     for kind in ("*.html", "*.jsx", "*.tsx") for p in app.rglob(kind) if "node_modules" not in p.parts)
        return not broken, "fake build error" if broken else ""
    if web.is_web(framework):
        return web.build(app, framework, log, app / ".pod-dist")
    code, output = shell.run(["node", "node_modules/@angular/cli/bin/ng.js", "build", "--configuration",
                              "development", "--output-path", ".pod-dist"], app, log=log)
    return code == 0, re.sub(r"\x1b\[[0-9;]*m", "", output)[-30000:] if code else ""


def _paths(text: str) -> set[str]:
    """Route paths in a routing file, children joined to their parent. Paths with a parameter (:id) or ** are skipped."""
    stack: list[list] = []
    found = set()
    for m in re.finditer(r"[{}\[\]]|\bpath\s*:\s*(['\"`])([^'\"`]*)\1", text):
        token = m.group(0)
        if token in "{[":
            stack.append([token, None])
        elif token in "}]":
            if stack:
                stack.pop()
        elif stack and stack[-1][0] == "{":
            stack[-1][1] = m.group(2)
            parts = [e[1] for e in stack if e[0] == "{" and e[1] is not None]
            full = "/".join(p.strip("/") for p in parts if p.strip("/"))
            if not re.search(r"[:*]", full):
                found.add(full)
    return found


def config(app: Path) -> dict:
    """pod-validation.json in the app folder (optional): routes, API answers and sign-in state for the page checks."""
    path = app / "pod-validation.json"
    try:
        return json.loads(path.read_text(encoding="utf-8-sig")) if path.is_file() else {}
    except (OSError, ValueError):
        return {}


def routes(app: Path) -> list[str]:
    """Routes declared in the app (app.routes.ts, *-routing.module.ts, nested children) plus any named in pod-validation.json."""
    found = {""}
    for file in sorted((app / "src").rglob("*.ts")):
        if file.name.endswith((".spec.ts", ".d.ts")) or "node_modules" in file.parts:
            continue
        text = file.read_text(encoding="utf-8", errors="ignore")
        if re.search(r"\bRoutes\b|RouterModule|provideRouter", text) and "path" in text:
            found |= _paths(text)
    found |= {str(r).strip("/") for r in config(app).get("routes", [])}
    return sorted(found)[:20]


def react_routes(app: Path) -> list[str]:
    """Routes of React Router: <Route path="..."> (nested ones joined to their parent) and { path: '...' } objects."""
    found, hashed = set(), False
    for name in web.source_files(app, "react"):
        text = web.text_of(app / name)
        hashed = hashed or bool(re.search(r"<HashRouter|createHashRouter", text))
        if re.search(r"createBrowserRouter|createHashRouter|useRoutes|RouteObject", text):
            found |= _paths(text)
        stack: list[str] = []
        for m in re.finditer(r"</Route\s*>|<Route(?=[\s>])", text):
            if m[0].startswith("</"):
                stack and stack.pop()
                continue
            tag = text[m.start():web_parity._tag_end(text, m.end())]
            own = re.search(r"\spath=\{?[\"'`]([^\"'`]*)", tag)
            path = own[1] if own else ""
            full = path if path.startswith("/") else "/".join(p.strip("/") for p in [*stack, path] if p.strip("/"))
            if own and not re.search(r"[:*]", full):
                found.add(full.strip("/"))
            if not tag.rstrip().endswith("/>"):
                stack.append(full)
    extra = {str(r).strip("/") for r in config(app).get("routes", [])}
    return sorted({"", *(f"#/{r}" if hashed and r else r for r in found), *extra})[:20]


def _prefix(root: Path) -> str:
    """An app built for a sub-folder (Vite `base`, CRA `homepage`) asks for /app/assets/...: that part of the address."""
    for ref in re.findall(r"<(?:script|link)\b[^>]*\s(?:src|href)=[\"'](/[^\"'?#]+)", web.text_of(root / "index.html")):
        parts = ref.strip("/").split("/")
        for i in range(len(parts)):
            if (root / "/".join(parts[i:])).is_file():
                return "/" + "/".join(parts[:i]) if i else ""
    return ""


class _Spa(SimpleHTTPRequestHandler):
    def log_message(self, *args):
        pass

    prefix = ""

    def send_head(self):
        if self.prefix and self.path.startswith(self.prefix + "/"):
            self.path = self.path[len(self.prefix):]
        if not os.path.exists(self.translate_path(self.path)):
            self.path = "/index.html"
        return super().send_head()


def _fixtures(context, cfg: dict) -> None:
    """Answer the app's API calls from pod-validation.json, and put sign-in state in the browser, so pages show data."""
    for key, store in (("storage", "localStorage"), ("session", "sessionStorage")):
        if cfg.get(key):
            context.add_init_script(f"for (const [k, v] of Object.entries({json.dumps(cfg[key])})) "
                                    f"{store}.setItem(k, typeof v === 'string' ? v : JSON.stringify(v));")
    for fixture in cfg.get("fixtures") or []:
        def answer(route, fixture=fixture):
            headers = {"access-control-allow-origin": "*", "access-control-allow-headers": "*", "access-control-allow-methods": "*"}
            if route.request.method == "OPTIONS":
                return route.fulfill(status=204, headers=headers)
            route.fulfill(status=int(fixture.get("status", 200)), content_type="application/json",
                          headers=headers, body=json.dumps(fixture.get("json", {})))
        if fixture.get("url"):
            context.route(fixture["url"], answer)  # registered after the catch-all, so it wins


def _screens(app: Path, out: Path, framework: str = "angular") -> tuple[list[dict], str | None]:
    if framework == "html":  # nothing is built: the folder itself is the site
        root, wanted = app, web.pages(app)[:12]
        if not wanted:
            return [], "no HTML page found"
    else:
        dist = app / ".pod-dist"
        root = next((p.parent for p in sorted(dist.rglob("index.html"), key=lambda p: len(p.parts))), None)
        if not root:
            return [], "no index.html in the build output"
        wanted = routes(app) if framework == "angular" else react_routes(app)
    try:
        from playwright.sync_api import sync_playwright
    except ImportError:
        return [], "playwright is not installed"
    prefix = _prefix(root) if framework == "react" else ""
    server = ThreadingHTTPServer(("127.0.0.1", 0), functools.partial(type("Spa", (_Spa,), {"prefix": prefix}), directory=str(root)))
    threading.Thread(target=server.serve_forever, daemon=True).start()
    base = f"http://127.0.0.1:{server.server_port}{prefix}"
    pages = []
    out.mkdir(parents=True, exist_ok=True)
    try:
        with sync_playwright() as p:
            browser = p.chromium.launch(channel=os.environ.get("POD_BROWSER", "msedge"))
            context = browser.new_context(viewport={"width": 1280, "height": 800})
            # No traffic leaves the machine: the app under test cannot reach real back ends.
            context.route("**/*", lambda r: r.continue_() if r.request.url.startswith(base) else r.abort())
            _fixtures(context, config(app))
            for number, route in enumerate(wanted):
                shell.checkpoint()  # a pause or Stop takes effect between pages
                shell.say(f"taking a screenshot of page /{route}")
                page = context.new_page()
                errors = []
                page.on("console", lambda m, e=errors: m.type == "error" and e.append(m.text[:300]))
                page.on("pageerror", lambda x, e=errors: e.append(str(x)[:300]))
                page.goto(f"{base}/{route}", wait_until="load", timeout=30000)
                page.add_style_tag(content="*,*::before,*::after{animation:none!important;transition:none!important;caret-color:transparent!important}")
                page.wait_for_timeout(1000)
                name = f"{number:02d}.png"
                page.screenshot(path=str(out / name))
                pages.append({"route": "/" + route, "image": name, "errors": errors, "probe": probe.inspect(page),
                              # Library elements draw in a shadow DOM, which inner_text does not see, so controls count too.
                              "blank": len(page.inner_text("body").strip()) < 20
                                       and not page.locator("input, button, textarea, select, table, img, canvas, svg").count()})
                page.close()
            browser.close()
    except Exception as error:  # screenshots are evidence; the build is the hard check
        return pages, f"screenshots stopped: {str(error)[:300]}"
    finally:
        server.shutdown()
    return pages, None


def _difference(before: Path, after: Path) -> float | None:
    try:
        from PIL import Image, ImageChops
    except ImportError:
        return None
    a, b = Image.open(before).convert("RGB"), Image.open(after).convert("RGB")
    if a.size != b.size:
        return 100.0
    mask = ImageChops.difference(a, b).convert("L").point(lambda v: 255 if v > 16 else 0)
    return round(100 * mask.histogram()[255] / (a.width * a.height), 2)


def _normalise(message: str) -> str:
    return re.sub(r"\d+|https?://\S+", "#", message)


def run(app: Path, run_dir: Path, label: str, baseline: dict | None = None, framework: str = "angular") -> dict:
    """Return {ok, buildError, pages, newConsoleErrors, note}. `baseline` is an earlier result."""
    log = run_dir / "logs" / f"{label}.log"
    ok, build_error = _build(app, log, framework)
    result = {"label": label, "ok": ok, "buildError": build_error, "pages": [], "newConsoleErrors": [], "note": None}
    if not ok or os.environ.get("POD_FAKE_BUILD"):
        return result
    result["pages"], result["note"] = _screens(app, run_dir / "shots" / label, framework)
    if baseline:
        old_pages = {p["route"]: p for p in baseline["pages"]}
        found, proved, unverified = [], [], []
        for page in result["pages"]:
            old = old_pages.get(page["route"])
            if not old:
                continue
            seen = {_normalise(e) for e in old["errors"]}
            result["newConsoleErrors"] += [f"{page['route']}: {e}" for e in page["errors"] if _normalise(e) not in seen]
            page["before"] = f"{baseline['label']}/{old['image']}"
            page["changedPercent"] = _difference(run_dir / "shots" / baseline["label"] / old["image"],
                                                 run_dir / "shots" / label / page["image"])
            if page["blank"] and not old["blank"]:
                result["newConsoleErrors"].append(f"{page['route']}: page became blank")
            f, p, u = probe.compare(page["route"], old.get("probe"), page.get("probe"))
            found += f
            proved += p
            unverified += u
        result["parity"] = {"findings": found, "proved": proved, "unverified": unverified}
        result["ok"] = not result["newConsoleErrors"] and not any(f["severity"] == "fail" for f in found)
    return result


def problems(result: dict) -> str:
    """Everything that makes a step fail, as one text: for the person, and for the AI agent that repairs it."""
    parts = [result.get("buildError") or "", *(result.get("newConsoleErrors") or [])]
    parts += [f"BEHAVIOUR LOST ({f['kind']}) {f['unit']}: {f['what']}. {f['fix']}".strip()
              for f in (result.get("parity") or {}).get("findings", []) if f["severity"] == "fail"]
    return "\n".join(p for p in parts if p).strip()
