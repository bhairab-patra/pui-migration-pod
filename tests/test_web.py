"""React and plain HTML apps: their own agents, install and wiring. npm, builds and the AI are faked."""
import json
import os
import shutil
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

PROJECT = Path(__file__).resolve().parent.parent
HOME = Path(tempfile.mkdtemp(prefix="pod-test-"))
os.environ.setdefault("POD_HOME", str(HOME))
os.environ.update(POD_FAKE_BUILD="1", POD_ENABLE_STEPS="prepare,upgrade", POD_AI_PARALLEL="1")
sys.path.insert(0, str(PROJECT))

from langgraph.types import Command  # noqa: E402

from pod import indexer, runner, shell, store  # noqa: E402
from pod.agents import llm, setup, verify, web  # noqa: E402

TAGS = ["app-shell", "header", "sidebar", "button", "input", "tag"]


def react_app() -> Path:
    app = Path(tempfile.mkdtemp(prefix="pod-app-"))
    (app / "src").mkdir()
    (app / "package.json").write_text('{"name":"r","dependencies":{"react":"^19.1.0"},"scripts":{"build":"vite build"}}', encoding="utf-8")
    (app / "index.html").write_text('<html><head></head><body><div id="root"></div><script type="module" src="/src/main.jsx"></script></body></html>', encoding="utf-8")
    (app / "src" / "main.jsx").write_text("import App from './App.jsx'\n", encoding="utf-8")
    (app / "src" / "App.jsx").write_text("export default () => <main><button>Go</button><input /></main>\n", encoding="utf-8")
    return app


class Web(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        catalog = {"library": "@solifi/platform-ui-lib", "version": "1.1.0", "peerDependencies": {},
                   "components": [{"name": t, "selector": f"pui-lib-{t}", "inputs": [], "outputs": []} for t in TAGS]}
        cls.patches = [mock.patch.object(indexer, "latest", lambda: catalog),
                       mock.patch.object(llm, "_ask_once", side_effect=RuntimeError("tests never call a real AI service"))]
        for patch in cls.patches:
            patch.start()

    @classmethod
    def tearDownClass(cls):
        for patch in cls.patches:
            patch.stop()

    def run_all(self, app, allow_ai=False):
        run, value = runner.create(source=str(app), audit=False, allow_ai=allow_ai)
        runner.drive(run, value)
        for _ in range(12):
            state = store.read_json(store.RUNS / run / "state.json")
            if state["status"] != "waiting":
                break
            runner.drive(run, Command(resume={"approved": True, "selection": None, "by": "test", "all": False}))
        return run, store.read_json(store.RUNS / run / "state.json")

    def test_react_without_the_ai_agent_gets_the_library_and_says_why_nothing_else(self):
        app = react_app()
        _, state = self.run_all(app)
        self.assertEqual(state["status"], "completed", state.get("error"))
        self.assertIn("elements", (app / "src" / "main.jsx").read_text(encoding="utf-8"))
        self.assertFalse(any(k.startswith("upgrade") for k in state["steps"]), "no Angular upgrade for a React app")
        for key in ("migrate-shell", "migrate-src_App_jsx"):
            self.assertEqual(state["steps"][key]["status"], "skipped")
            self.assertIn("AI agent", state["steps"][key]["summary"])

    def ai(self, answer):
        """A stand-in AI agent: `answer(task, path, text)` returns the new file text."""
        def fake(task, folder, paths, catalog, focus, effort, max_tokens, system=None, schema=llm.Edits, light=False):
            if schema is web.Analysis:
                return web.Analysis(shell_files=[], menu_kind="none", notes=[], files=[web.FilePlan(
                    path="src/App.jsx", items=[web.Use(element="button", tag="pui-lib-button", count=1),
                                               web.Use(element="table", tag="pui-lib-made-up", count=1)])])
            path = "src/App.jsx"
            return llm.Edits(files=[llm.FileEdit(path=path, content=answer(task, (folder / path).read_text(encoding="utf-8")))], notes=[])
        return [mock.patch.object(llm, "_ask_once", fake), mock.patch.object(llm, "available", lambda: (True, "fake")),
                mock.patch.object(llm, "check_sign_in", lambda: (True, ""))]

    def run_with(self, answer):
        patches = self.ai(answer)
        for patch in patches:
            patch.start()
        try:
            app = react_app()
            return app, *self.run_all(app, allow_ai=True)
        finally:
            for patch in patches:
                patch.stop()

    def test_react_agent_adds_the_layout_first_then_converts(self):
        def answer(task, text):
            if "layout FIRST" in task:
                return text.replace("<main>", '<><pui-lib-header appTitle="r" /><main>').replace("</main>", "</main></>")
            return text.replace("<button>Go</button>", "<pui-lib-button><span>Go</span></pui-lib-button>")
        app, _, state = self.run_with(answer)
        self.assertEqual([c["key"] for c in state["components"]], ["migrate-shell", "migrate-src_App_jsx"])
        self.assertEqual(state["steps"]["migrate-shell"]["status"], "committed", state["steps"]["migrate-shell"])
        self.assertEqual(state["steps"]["migrate-src_App_jsx"]["status"], "committed")
        code = (app / "src" / "App.jsx").read_text(encoding="utf-8")
        self.assertIn("<pui-lib-header", code)
        self.assertIn("<pui-lib-button", code, "written into your folder")
        self.assertEqual(state["analysis"]["files"][0]["items"][0]["replacement"], "pui-lib-button")
        self.assertEqual(len(state["analysis"]["files"][0]["items"]), 1, "a tag the library does not have is dropped")

    def test_wrapping_the_app_in_the_app_shell_or_inventing_a_tag_is_refused(self):
        def answer(task, text):
            if "layout FIRST" in task:
                return text.replace("<main>", "<pui-lib-app-shell><pui-lib-header /><main>").replace("</main>", "</main></pui-lib-app-shell>")
            return text.replace("<button>Go</button>", "<pui-lib-superbutton>Go</pui-lib-superbutton>")
        app, _, state = self.run_with(answer)
        self.assertEqual(state["steps"]["migrate-shell"]["status"], "rolled_back")
        self.assertIn("events", state["steps"]["migrate-shell"]["summary"])
        self.assertEqual(state["steps"]["migrate-src_App_jsx"]["status"], "rolled_back")
        self.assertNotIn("pui-lib", (app / "src" / "App.jsx").read_text(encoding="utf-8"), "nothing refused reaches your folder")

    def test_a_react_install_does_not_pull_in_angular(self):
        from pod import shell
        from pod.agents import setup
        app, calls = react_app(), []
        with mock.patch.dict(os.environ, {"POD_FAKE_BUILD": ""}), \
             mock.patch.object(shell, "run", lambda cmd, cwd, **k: (calls.append(cmd), (0, ""))[1]):
            setup.install(app, app / "log.txt")
            library = app / "node_modules" / "@solifi" / "platform-ui-lib"
            library.mkdir(parents=True)
            (library / "package.json").write_text('{"peerDependencies": {"@angular/core": "^20.0.0"}}', encoding="utf-8")
            pkg = json.loads((app / "package.json").read_text(encoding="utf-8"))
            pkg.setdefault("dependencies", {})["@solifi/platform-ui-lib"] = "1.1.0"
            (app / "package.json").write_text(json.dumps(pkg), encoding="utf-8")
            self.assertEqual(setup.missing_peers(app), [])
        self.assertIn("--legacy-peer-deps", calls[0])

    def test_deleting_runs_removes_only_the_pods_records(self):
        app = react_app()
        first, state = self.run_all(app)
        second, _ = self.run_all(react_app())
        self.assertEqual(state["status"], "completed")
        before = (app / "src" / "main.jsx").read_text(encoding="utf-8")
        runner.delete(first)
        self.assertFalse((store.RUNS / first).exists())
        self.assertFalse((store.WORK / first).exists())
        self.assertEqual((app / "src" / "main.jsx").read_text(encoding="utf-8"), before, "your folder is untouched")
        with self.assertRaises(runner.Refused):
            runner.delete(first)
        with self.assertRaises(runner.Refused):
            runner.delete("..")
        self.assertTrue((store.RUNS / second).exists())
        deleted, problems = runner.delete_many([second, "../runs", "no-such-run"])
        self.assertEqual(deleted, 1)
        self.assertEqual(len(problems), 2, "bad ids are reported and nothing else is removed")
        self.assertFalse((store.RUNS / second).exists())
        self.assertTrue(store.RUNS.exists())

    def test_plain_html_without_a_package_json(self):
        app = Path(tempfile.mkdtemp(prefix="pod-app-"))
        (app / "pages").mkdir()
        (app / "index.html").write_text("<html><head></head><body><button>Go</button></body></html>", encoding="utf-8")
        (app / "pages" / "a.html").write_text("<html><head></head><body><p>a</p></body></html>", encoding="utf-8")
        _, state = self.run_all(app)
        self.assertEqual(state["status"], "completed", state.get("error"))
        self.assertIn('src="vendor/platform-ui/pui-elements.js"', (app / "index.html").read_text(encoding="utf-8"))
        self.assertIn('src="../vendor/platform-ui/pui-elements.js"', (app / "pages" / "a.html").read_text(encoding="utf-8"))
        self.assertEqual(state["steps"]["library"]["status"], "committed")

    # ---- roll back ----

    def roll_back(self, run, key, answer=None):
        """Roll back one step with the real check (only npm, the build tool and the browser are stand-ins).
        `answer(command)` may return (exit code, output) for a command; returns the commands and the state."""
        real, commands = shell.run, []

        def command(cmd, cwd, **options):
            if cmd[0] == "git":
                return real(cmd, cwd, **options)
            commands.append(" ".join(cmd))
            return (answer and answer(commands[-1])) or (0, "")

        installs = []

        def install(app, log):
            installs.append(app)
            vite = app / "node_modules" / "vite" / "bin" / "vite.js"
            vite.parent.mkdir(parents=True, exist_ok=True)
            vite.write_text("", encoding="utf-8")

        with mock.patch.dict(os.environ, {"POD_FAKE_BUILD": ""}), mock.patch.object(shell, "run", command), \
             mock.patch.object(setup, "install", install), mock.patch.object(verify, "_screens", lambda *a: ([], None)):
            runner.rollback(run, key)
            runner._active[run].join()
        return commands, installs, store.read_json(store.RUNS / run / "state.json")

    def convert(self, task, text):
        if "layout FIRST" in task:
            return text.replace("<main>", '<><pui-lib-header appTitle="r" /><main>').replace("</main>", "</main></>")
        return text.replace("<button>Go</button>", "<pui-lib-button><span>Go</span></pui-lib-button>")

    def head(self, run):
        return shell.git(store.WORK / run, "rev-parse", "HEAD")

    def test_a_react_step_is_rolled_back_with_the_react_build(self):
        app, run, _ = self.run_with(self.convert)
        commands, installs, state = self.roll_back(run, "migrate-src_App_jsx")
        self.assertIsNone(state["error"])
        self.assertEqual(state["steps"]["migrate-src_App_jsx"]["status"], "reverted")
        self.assertTrue(any("vite.js build" in c for c in commands), commands)
        self.assertFalse(any("ng.js" in c for c in commands), "no Angular build for a React app")
        self.assertEqual(len(installs), 1, "another run may have taken this one's packages")
        code = (app / "src" / "App.jsx").read_text(encoding="utf-8")
        self.assertNotIn("<pui-lib-button", code, "out of your folder too")
        self.assertIn("<pui-lib-header", code, "the other step stays")

    def test_a_roll_back_that_breaks_the_app_is_undone_and_says_why(self):
        app, run, _ = self.run_with(self.convert)
        before, code = self.head(run), (app / "src" / "App.jsx").read_text(encoding="utf-8")
        _, _, state = self.roll_back(run, "migrate-src_App_jsx", lambda c: (1, "App.jsx: Boom is not defined") if "vite" in c else None)
        self.assertEqual(state["status"], "completed")
        self.assertEqual(state["steps"]["migrate-src_App_jsx"]["status"], "committed")
        self.assertIn("Boom is not defined", state["error"], "the real reason is shown")
        self.assertEqual(self.head(run), before)
        self.assertEqual((app / "src" / "App.jsx").read_text(encoding="utf-8"), code, "your folder is as it was")

    def test_a_crash_during_the_roll_back_leaves_the_step_in_place(self):
        _, run, _ = self.run_with(self.convert)
        before = self.head(run)

        def crash(command):
            raise OSError("node is not installed")
        _, _, state = self.roll_back(run, "migrate-src_App_jsx", crash)
        self.assertIn("node is not installed", state["error"])
        self.assertEqual(self.head(run), before, "the half-done roll back is not kept in the pod's copy")

        def stop(command):  # the Stop button
            raise shell.Cancelled()
        _, _, state = self.roll_back(run, "migrate-src_App_jsx", stop)
        self.assertEqual((state["status"], state["steps"]["migrate-src_App_jsx"]["status"]), ("completed", "committed"))
        self.assertIn("stopped by you", state["error"])
        self.assertEqual(self.head(run), before)

    def test_a_step_under_a_later_change_is_not_rolled_back_and_says_what_to_do(self):
        def answer(task, text):  # both steps change the same line
            if "layout FIRST" in task:
                return self.convert(task, text)
            return text.replace("appTitle=", "class='x' appTitle=")
        _, run, state = self.run_with(answer)
        self.assertEqual(state["steps"]["migrate-src_App_jsx"]["status"], "committed", state["steps"])
        before = self.head(run)
        _, _, state = self.roll_back(run, "migrate-shell")
        self.assertIn("later step", state["error"])
        self.assertEqual(self.head(run), before)
        self.assertEqual(shell.git(store.WORK / run, "status", "--porcelain"), "")

    def test_the_library_stays_while_a_step_uses_it(self):
        def add(app, package, log, **options):  # what `npm install` does to package.json
            pkg = json.loads((app / "package.json").read_text(encoding="utf-8"))
            pkg["dependencies"]["@solifi/platform-ui-lib"] = "1.1.0"
            (app / "package.json").write_text(json.dumps(pkg), encoding="utf-8")
            return "@solifi/platform-ui-lib@1.1.0"
        with mock.patch.object(setup, "add_library", add):
            app, run, _ = self.run_with(self.convert)
        self.assertIn("platform-ui-lib", (app / "package.json").read_text(encoding="utf-8"))
        with self.assertRaisesRegex(runner.Refused, "Roll back first: .*App.jsx.*layout"):
            runner.rollback(run, "library")
        for key in ("migrate-src_App_jsx", "migrate-shell", "library"):
            _, installs, state = self.roll_back(run, key)
            self.assertEqual(state["steps"][key]["status"], "reverted", state["error"])
        self.assertTrue(installs, "package.json changed, so the packages are installed again")
        self.assertNotIn("platform-ui-lib", (app / "package.json").read_text(encoding="utf-8"))
        self.assertNotIn("pui", (app / "src" / "main.jsx").read_text(encoding="utf-8"))

    def test_a_plain_html_step_is_rolled_back_without_any_build(self):
        app = Path(tempfile.mkdtemp(prefix="pod-app-"))
        page = "<html><head></head><body><button>Go</button></body></html>"
        (app / "index.html").write_text(page, encoding="utf-8")
        run, state = self.run_all(app)
        self.assertIn("platform-ui", (app / "index.html").read_text(encoding="utf-8"), state)
        commands, installs, state = self.roll_back(run, "library")
        self.assertIsNone(state["error"])
        self.assertEqual(state["steps"]["library"]["status"], "reverted")
        self.assertEqual((commands, installs), ([], []), "nothing to build or install")
        self.assertEqual((app / "index.html").read_text(encoding="utf-8"), page)
        self.assertFalse((app / "vendor" / "platform-ui" / "pui-elements.js").exists())


def tearDownModule():
    shutil.rmtree(HOME, ignore_errors=True)


if __name__ == "__main__":
    unittest.main()
