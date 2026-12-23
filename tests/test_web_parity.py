"""React and plain HTML: nothing is lost without being noticed, and forms go on working."""
import functools
import os
import tarfile
import tempfile
import threading
import unittest
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from unittest import mock

from pod import shell
from pod.agents import discovery, llm, setup, verify, web, web_parity

OUTPUTS = {"valueChange", "buttonClick"}


def kinds(old, new, **options):
    return sorted({f["kind"] for f in web_parity.compare("x", old, new, outputs=OUTPUTS, **options)[0]})


def folder(**files) -> Path:
    root = Path(tempfile.mkdtemp())
    for name, text in files.items():
        path = root / name.replace("__", "/").replace("_dot_", ".")
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(text if isinstance(text, bytes) else text.encode())
    return root


class Html(unittest.TestCase):
    OLD = ('<form id="f"><input id="mail" name="mail" required><button>Save</button></form>'
           '<button onclick="more()">More</button><a href="b.html">B</a>')

    def test_a_faithful_change_passes(self):
        new = ('<form id="f"><pui-lib-input id="mail" name="mail" required></pui-lib-input><pui-lib-button type="submit">Save</pui-lib-button></form>'
               '<pui-lib-button onclick="more()">More</pui-lib-button><a href="b.html">B</a>')
        self.assertEqual(kinds(self.OLD, new, scripts="document.getElementById('mail')"), [])

    def test_every_loss_is_noticed(self):
        new = '<form id="f"><pui-lib-input id="mail"></pui-lib-input><pui-lib-button>Save</pui-lib-button></form><pui-lib-button showIcon="1">More</pui-lib-button>'
        self.assertEqual(kinds(self.OLD, new, scripts="document.querySelectorAll('form button')"),
                         ["attribute-case", "field-name-lost", "handler-lost", "link-lost", "required-lost", "selector-broken", "submit-lost"])
        self.assertEqual(kinds('<p id="a"></p>', "<p></p>", others="#a { color: red }"), ["id-lost"])
        self.assertEqual(kinds('<p id="a"></p>', "<p></p>"), [], "nobody used that id")
        self.assertIn("select-api", kinds("<select></select>", "<pui-lib-select></pui-lib-select>", scripts="s.selectedIndex"))

    def test_wiring_keeps_the_encoding_and_line_endings_and_is_not_ignored(self):
        app = folder(index_dot_html=b"<html><head>\r\n<title>Caf\xe9</title></head><body></body></html>", _dot_gitignore="vendor/\n",
                     nohead_dot_html="<!doctype html><title>x</title><body>x</body>", part_dot_html="<p>part</p>")
        shell.git(app, "init", "--quiet")
        shell.commit(app, "baseline")
        with mock.patch.dict(os.environ, {"POD_FAKE_BUILD": "1"}):
            self.assertEqual(sorted(web.wire(app, "html")), ["index.html", "nohead.html"])
        raw = (app / "index.html").read_bytes()
        self.assertIn(b"Caf\xe9", raw)
        self.assertEqual(raw.count(b"\n"), raw.count(b"\r\n"))
        self.assertIn("vendor/platform-ui/pui-forms.js", shell.git(app, "ls-files", "--others", "--exclude-standard"))

    def test_the_ai_agent_can_change_a_page_in_the_windows_encoding(self):
        app = folder(a_dot_html=b"<p>Caf\xe9</p><button>Go</button>")
        edits = llm.Edits(files=[llm.FileEdit(path="a.html", content="<p>Café</p><pui-lib-button>Go →</pui-lib-button>")], notes=[])
        self.assertEqual(llm.apply(app, ["a.html"], edits), ["a.html"])
        self.assertEqual((app / "a.html").read_bytes(), b"<p>Caf\xe9</p><pui-lib-button>Go &#8594;</pui-lib-button>")


class Left(unittest.TestCase):
    """What stays has a reason a person can use, and is asked about once more when there is none."""
    CATALOG = {"components": [{"name": "CardComponent", "selector": "pui-lib-card", "inputs": [], "outputs": []},
                              {"name": "ButtonComponent", "selector": "pui-lib-button", "inputs": [], "outputs": []}]}

    def convert(self, *answers):
        app = folder(a_dot_html='<html><body><div class="card"><h6>Users</h6><h2>128</h2></div>\n<button>Go</button></body></html>')
        tasks, answers = [], list(answers)

        def ask(task, folder_, paths, catalog, focus, system):
            tasks.append(task)
            return answers.pop(0)

        with mock.patch.object(llm, "ask_edits", ask):
            return web.migrate_component(app, "html", None, "a.html", [{"element": "button", "replacement": "pui-lib-button", "count": 1}],
                                         self.CATALOG), tasks

    def test_an_element_left_without_a_reason_is_asked_about_once_more(self):
        go = llm.Change(path="a.html", find="<button>Go</button>", replace="<pui-lib-button>Go</pui-lib-button>")
        done, tasks = self.convert(llm.Edits(notes=[], changes=[go]),
                                   llm.Edits(notes=[], kept=[llm.Kept(element="class:card", reason="It holds a form.")]))
        self.assertEqual(len(tasks), 2)
        self.assertIn("class:card -> <pui-lib-card>, line 1", tasks[0])
        self.assertNotIn("button", tasks[1].split("For every")[0])
        self.assertEqual(done["kept"], [{"file": "a.html", "element": "class:card", "reason": "It holds a form."}])

    def test_a_reason_given_at_once_costs_one_question(self):
        kept = [llm.Kept(element=e, reason="because") for e in ("class:card", "button")]
        self.assertEqual(len(self.convert(llm.Edits(notes=[], kept=kept))[1]), 1)

    def test_an_old_entry_without_a_reason_is_looked_at_again(self):
        from pod import coverage, store
        app = folder(a_dot_html="x", b_dot_html="x")
        entry = lambda why: {"digest": coverage._digest(app / "a.html"), "rules": coverage.RULES, "kept": {"class:card": why}}
        with mock.patch.object(coverage, "_ledger", lambda source: app / "ledger.json"):
            store.write_json(app / "ledger.json", {"a.html": entry(coverage.NO_REASON_THEN), "b.html": entry("It holds a form.")})
            self.assertEqual(coverage.reviewed("s", app), {"a.html": {}, "b.html": {"class:card": "It holds a form."}})

    def test_content_inside_a_library_card_is_refused_and_data_is_not(self):
        self.assertEqual(kinds("", '<pui-lib-card id="a"></pui-lib-card>'), [])
        self.assertEqual(kinds("", "<pui-lib-card><button>Go</button></pui-lib-card>"), ["content-moved"])
        self.assertEqual(kinds("", "<pui-lib-card data='{}'></pui-lib-card>"), ["property-dead"])
        self.assertEqual(kinds("", "<pui-lib-card data={{ title }} />", react=19), [])


class React(unittest.TestCase):
    def test_events_and_values_that_react_drops_without_a_word(self):
        old = "<input value={a} onChange={(e) => setA(e.target.value)} />"
        good = "<pui-lib-input value={a} onvalueChange={(e) => setA(e.detail)} />"
        self.assertEqual(kinds(old, good, react=19), [])
        self.assertEqual(kinds(old, good, react=18), ["event-dead"])
        self.assertEqual(kinds(old, good.replace("onvalue", "onValue"), react=19), ["event-dead"])
        self.assertEqual(kinds(old, good.replace("(e) => setA(e.detail)", "() => {}"), react=19), ["handler-lost"])
        self.assertEqual(kinds("", '<pui-lib-select className="x" options={[1]} />', react=17), ["class-lost", "property-dead"])

    def test_routes_are_found_and_a_sub_folder_is_understood(self):
        app = folder(src__a_dot_jsx='<Route path="/" element={<A b={1 > 0} />}><Route path="users"><Route path="new" /><Route path=":id" /></Route></Route>',
                     src__b_dot_jsx="createBrowserRouter([{ path: 'admin', children: [{ path: 'log' }] }])")
        self.assertEqual(verify.react_routes(app), ["", "admin", "admin/log", "users", "users/new"])
        site = folder(index_dot_html='<script src="/shop/assets/a.js"></script>', assets__a_dot_js="1")
        self.assertEqual(verify._prefix(site), "/shop")

    def test_a_large_app_is_read_in_parts_and_jsx_in_js_files_counts(self):
        app = folder(**{f"src__c{i}_dot_js": "export const A = () => <button>x</button>" for i in range(130)}, src__big_dot_js="x" * 95_000)
        paths = web.source_files(app, "react")
        self.assertEqual((len(paths), [len(g) for g in web._batches(app, paths)]), (130, [60, 60, 10]))
        found = web.scan(app, "react", {"components": [{"selector": "pui-lib-button"}]})
        self.assertEqual(len(found["files"]), 130)
        self.assertIn("src/big.js", found["notes"][0])

    def test_a_server_rendered_app_is_named(self):
        app = folder(package_dot_json='{"dependencies": {"react": "19", "next": "15"}}')
        with mock.patch.object(discovery.store, "RUNS", app / "runs"):
            self.assertEqual(discovery.run("r", app)["buildTool"], "Next.js")


class Npm(unittest.TestCase):
    def test_an_old_npm_cache_does_not_stop_the_install(self):
        calls = []

        def run(cmd, cwd, **options):
            calls.append(cmd)
            return (1, "npm error code ETARGET\nnpm error notarget No matching version") if "--prefer-offline" in cmd else (0, "")

        app = folder(package_dot_json="{}")
        with mock.patch.object(shell, "run", run), mock.patch.dict(os.environ, {"POD_FAKE_BUILD": ""}):
            setup.install(app, app / "l.log")
        self.assertIn("--prefer-online", calls[-1])


class Quiet(SimpleHTTPRequestHandler):
    def log_message(self, *args):
        pass


class Browser(unittest.TestCase):
    def test_forms_with_library_fields_work_like_native_ones(self):
        try:
            from playwright.sync_api import sync_playwright
        except ImportError:
            self.skipTest("playwright is not installed")
        package = next(setup.BUNDLED.glob("*.tgz"), None)
        if not package:
            self.skipTest("the library is not shipped here")
        app = folder(index_dot_html="""<!doctype html><html><head></head><body><form id="f"><pui-lib-input id="a" name="a"></pui-lib-input><pui-lib-password-input id="p"></pui-lib-password-input>
            <pui-lib-checkbox id="c" name="c" label="C"></pui-lib-checkbox><pui-lib-button id="s" type="submit">Save</pui-lib-button></form>
            <script>log = []; f.addEventListener('submit', (e) => { e.preventDefault(); log.push('sent ' + new URLSearchParams(new FormData(f))); });
            p.addEventListener('change', () => log.push('p'));
            for (const el of [a, c]) el.addEventListener('change', (e) => log.push(e.target.id + ' ' + (e.target.value ?? e.target.checked)));</script></body></html>""")
        source = app / "node_modules" / setup.LIBRARY / "elements"
        source.mkdir(parents=True)
        with tarfile.open(package) as tar:
            for member in tar.getmembers():
                if member.name.startswith("package/elements/") and member.isfile():
                    (source / Path(member.name).name).write_bytes(tar.extractfile(member).read())
        web.wire(app, "html")
        server = ThreadingHTTPServer(("127.0.0.1", 0), functools.partial(Quiet, directory=str(app)))
        threading.Thread(target=server.serve_forever, daemon=True).start()
        try:
            with sync_playwright() as p:
                browser = p.chromium.launch(channel=os.environ.get("POD_BROWSER", "msedge"))
                page = browser.new_page()
                page.goto(f"http://127.0.0.1:{server.server_port}/index.html")
                page.locator("#a input").press_sequentially("hi")
                page.keyboard.press("Enter")
                page.locator("#c input").click(force=True)
                page.locator("#p input").first.press_sequentially("z")
                page.keyboard.press("Tab")  # its rules appear when it is left, and move the button below
                page.wait_for_timeout(300)
                page.locator("#s").click()
                self.assertEqual(page.evaluate("log"), ["a hi", "sent a=hi", "c true", "p", "sent a=hi&c=on"])
                browser.close()
        finally:
            server.shutdown()
            server.server_close()


if __name__ == "__main__":
    unittest.main()
