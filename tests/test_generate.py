"""New UI: the folder check, a generation on an existing and on a new project, what is refused, and Undo.
Only npm, the scaffolding tools and the AI service are faked."""
import json
import os
import shutil
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

PROJECT = Path(__file__).resolve().parent.parent
FIXTURES = PROJECT / "tests" / "fixtures"
HOME = Path(tempfile.mkdtemp(prefix="pod-test-gen-"))
os.environ.setdefault("POD_HOME", str(HOME))
os.environ.update(POD_FAKE_BUILD="1", POD_AI_PARALLEL="1")
sys.path.insert(0, str(PROJECT))

from pod import generate, indexer, store  # noqa: E402
from pod.agents import llm  # noqa: E402

PAGE_TS = """import { Component } from '@angular/core';
import { ButtonComponent, PuiInputComponent } from '@solifi/platform-ui-lib';

@Component({ selector: 'app-orders', imports: [ButtonComponent, PuiInputComponent], templateUrl: './orders.html' })
export class Orders {}
"""
PAGE_HTML = "<h2>Orders</h2><pui-lib-input label=\"Search\"></pui-lib-input><pui-lib-button>Add order</pui-lib-button>\n"
ROUTES = "import { Routes } from '@angular/router';\nexport const routes: Routes = [];\n"


def angular_project(parent: Path, name="shop") -> Path:
    app = parent / name
    (app / "src" / "app").mkdir(parents=True)
    (app / "angular.json").write_text("{}", encoding="utf-8")
    (app / "package.json").write_text(json.dumps({"name": name, "dependencies": {"@angular/core": "20.0.0"}}), encoding="utf-8")
    (app / "src" / "app" / "app.routes.ts").write_text(ROUTES, encoding="utf-8")
    return app


def answer(files=None, changes=None, notes=None):
    return llm.Edits(files=files or [], changes=changes or [], notes=notes or ["criterion 1: orders.html"])


class Generate(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        indexer.index(str(FIXTURES / "library"), force=True)

    def setUp(self):
        self.parent = Path(tempfile.mkdtemp(prefix="pod-gen-"))
        self.addCleanup(shutil.rmtree, self.parent, ignore_errors=True)
        patches = [mock.patch.object(llm, "available", lambda: (True, "fake")), mock.patch.object(llm, "check_sign_in", lambda: (True, "")),
                   mock.patch.object(llm, "repair", lambda *a, **k: ["repair asked"])]
        for p in patches:
            p.start()
            self.addCleanup(p.stop)

    def run_it(self, folder, name, ask, tech="angular", prompt="Build an orders screen with a table", criteria="has an Add button"):
        with mock.patch.object(llm, "ask_edits", ask):
            run_id = generate.start(str(folder), name, tech, prompt, criteria)
            generate._threads[run_id].join(60)
        return run_id, generate.get(run_id)

    # ---- the folder check
    def test_the_folder_check_says_what_will_happen(self):
        shop = angular_project(self.parent)
        found = generate.inspect(str(self.parent), "shop", "angular")
        self.assertTrue(found["ok"] and found["exists"], found)
        again = generate.inspect(str(shop), "", "angular")  # the project folder itself, no name
        self.assertTrue(again["ok"] and again["exists"] and again["target"] == str(shop))
        new = generate.inspect(str(self.parent), "fresh", "react")
        self.assertTrue(new["ok"] and not new["exists"], new)

    def test_the_folder_check_explains_what_is_wrong(self):
        angular_project(self.parent)
        self.assertIn("Angular project", generate.inspect(str(self.parent), "shop", "react")["message"])
        self.assertIn("project name", generate.inspect(str(self.parent), "", "angular")["message"])
        self.assertIn("start with a letter", generate.inspect(str(self.parent), "9 bad name", "angular")["message"])
        (self.parent / "stuff").mkdir()
        (self.parent / "stuff" / "a.txt").write_text("x", encoding="utf-8")
        self.assertIn("not a", generate.inspect(str(self.parent), "stuff", "angular")["message"])
        self.assertFalse(generate.inspect("relative/path", "x", "angular")["ok"])

    # ---- an existing project
    def test_a_screen_is_written_into_an_existing_project_and_undone(self):
        shop = angular_project(self.parent)
        route = ("import { Routes } from '@angular/router';\n"
                 "export const routes: Routes = [{ path: '', loadComponent: () => import('./features/orders/orders').then(m => m.Orders) }];\n")
        seen = {}

        def ask(task, app, paths, catalog, focus, system):
            seen.update(task=task, paths=paths, system=system, focus=focus)
            return answer(files=[llm.FileEdit(path="src/app/features/orders/orders.ts", content=PAGE_TS),
                                 llm.FileEdit(path="src/app/features/orders/orders.html", content=PAGE_HTML)],
                          changes=[llm.Change(path="src/app/app.routes.ts", find="routes: Routes = [];",
                                              replace=route.split("export const ")[1])])
        run_id, state = self.run_it(self.parent, "shop", ask)
        self.assertEqual(state["status"], "completed", state.get("error"))
        self.assertTrue((shop / "src/app/features/orders/orders.html").is_file())
        self.assertIn("loadComponent", (shop / "src/app/app.routes.ts").read_text(encoding="utf-8"))
        self.assertEqual(state["result"]["created"], ["src/app/features/orders/orders.ts", "src/app/features/orders/orders.html"])
        self.assertEqual(state["result"]["modified"], ["src/app/app.routes.ts"])
        self.assertEqual(state["result"]["run"], "npm start")
        self.assertEqual(state["steps"]["project"]["summary"], "existing project used")
        self.assertNotIn("Still to fix", " ".join(state["result"]["notes"]))  # every tag and import was right
        self.assertTrue((shop / "library.txt").exists())  # the library was attached
        # the agent was told the request, the criteria, the project files and to use only library components
        self.assertIn("has an Add button", seen["task"])
        self.assertIn("src/app/app.routes.ts", seen["task"])
        self.assertIn("ONLY the platform UI library", seen["system"])
        self.assertEqual(seen["focus"], ["*"])
        self.assertIn("src/app/app.routes.ts", seen["paths"])
        # undo puts everything back
        generate.undo(run_id)
        self.assertFalse((shop / "src/app/features").exists())
        self.assertEqual((shop / "src/app/app.routes.ts").read_text(encoding="utf-8"), ROUTES)
        self.assertEqual(generate.get(run_id)["status"], "undone")

    # ---- existing code is never thrown away
    def test_existing_code_that_the_agent_deletes_is_put_back_and_asked_again(self):
        shop = angular_project(self.parent)
        routes = "import { Routes } from '@angular/router';\nexport const routes: Routes = [\n" + "".join(
            f"  {{ path: 'page{i}', title: 'Page {i}' }},\n" for i in range(20)) + "];\n"
        (shop / "src/app/app.routes.ts").write_text(routes, encoding="utf-8")
        calls = []

        def ask(task, app, paths, catalog, focus, system):
            calls.append(task)
            if len(calls) == 1:  # rewrites the whole routes file and loses the old pages
                return answer(files=[llm.FileEdit(path="src/app/app.routes.ts", content="export const routes = [];\n"),
                                     llm.FileEdit(path="src/app/features/orders/orders.html", content=PAGE_HTML),
                                     llm.FileEdit(path="src/app/features/orders/orders.ts", content=PAGE_TS)])
            return answer(changes=[llm.Change(path="src/app/app.routes.ts", find="  { path: 'page0', title: 'Page 0' },",
                                              replace="  { path: 'page0', title: 'Page 0' },\n  { path: 'orders', title: 'Orders' },")])
        run_id, state = self.run_it(self.parent, "shop", ask)
        self.assertEqual(state["status"], "completed", state.get("error"))
        self.assertEqual(len(calls), 2)
        self.assertIn("deleted most of the existing", calls[1])
        kept = (shop / "src/app/app.routes.ts").read_text(encoding="utf-8")
        self.assertTrue(all(f"page{i}" in kept for i in range(20)))  # nothing old was lost
        self.assertIn("'orders'", kept)
        self.assertTrue(any("kept 23 of 23" in n and "added 1" in n for n in state["result"]["notes"]), state["result"]["notes"])

    def test_a_file_the_agent_keeps_deleting_is_left_alone_and_reported(self):
        shop = angular_project(self.parent)
        routes = "export const routes = [\n" + "".join(f"  {{ path: 'p{i}' }},\n" for i in range(20)) + "];\n"
        (shop / "src/app/app.routes.ts").write_text(routes, encoding="utf-8")

        def ask(*a, **k):
            return answer(files=[llm.FileEdit(path="src/app/app.routes.ts", content="export const routes = [];\n"),
                                 llm.FileEdit(path="src/app/features/orders/orders.html", content=PAGE_HTML),
                                 llm.FileEdit(path="src/app/features/orders/orders.ts", content=PAGE_TS)])
        run_id, state = self.run_it(self.parent, "shop", ask)
        self.assertEqual((shop / "src/app/app.routes.ts").read_text(encoding="utf-8"), routes)
        self.assertTrue(any("NOT changed" in n for n in state["result"]["notes"]), state["result"]["notes"])
        self.assertTrue((shop / "src/app/features/orders/orders.html").is_file())  # the new screen is still there

    # ---- a new project
    def test_a_new_project_is_created_when_the_folder_has_none(self):
        made = []

        def scaffold(target, tech, log):
            made.append((target, tech))
            angular_project(target.parent, target.name)

        with mock.patch.object(generate, "_scaffold", scaffold):
            run_id, state = self.run_it(self.parent, "brand-new", lambda *a, **k: answer(
                files=[llm.FileEdit(path="src/app/features/orders/orders.ts", content=PAGE_TS),
                       llm.FileEdit(path="src/app/features/orders/orders.html", content=PAGE_HTML)]))
        self.assertEqual(state["status"], "completed", state.get("error"))
        self.assertEqual(made, [(self.parent / "brand-new", "angular")])
        self.assertEqual(state["steps"]["project"]["summary"], "new project created")

    # ---- what is refused
    def test_unsafe_paths_and_made_up_tags_are_not_accepted(self):
        shop = angular_project(self.parent)
        bad = PAGE_HTML + "<pui-lib-teleporter></pui-lib-teleporter>\n"
        run_id, state = self.run_it(self.parent, "shop", lambda *a, **k: answer(files=[
            llm.FileEdit(path="../outside.ts", content="x"),
            llm.FileEdit(path="package.json", content="{}"),
            llm.FileEdit(path="src/app/.env", content="x"),
            llm.FileEdit(path="src/app/features/orders/orders.ts", content=PAGE_TS),
            llm.FileEdit(path="src/app/features/orders/orders.html", content=bad)]))
        self.assertEqual(state["result"]["created"], ["src/app/features/orders/orders.ts", "src/app/features/orders/orders.html"])
        self.assertFalse((self.parent / "outside.ts").exists())
        self.assertFalse((shop / "src/app/.env").exists())
        notes = " ".join(state["result"]["notes"])
        self.assertIn("not written", notes)
        self.assertIn("pui-lib-teleporter", notes)  # reported, not hidden

    def test_a_component_that_is_not_imported_is_caught(self):
        angular_project(self.parent)
        no_import = PAGE_TS.replace("imports: [ButtonComponent, PuiInputComponent]", "imports: [CardComponent]")
        _, state = self.run_it(self.parent, "shop", lambda *a, **k: answer(files=[
            llm.FileEdit(path="src/app/features/orders/orders.ts", content=no_import),
            llm.FileEdit(path="src/app/features/orders/orders.html", content=PAGE_HTML)]))
        self.assertIn("ButtonComponent", " ".join(state["result"]["notes"]))

    def test_an_answer_with_nothing_to_write_fails_clearly(self):
        angular_project(self.parent)
        _, state = self.run_it(self.parent, "shop", lambda *a, **k: answer(notes=["I could not"]))
        self.assertEqual(state["status"], "failed")
        self.assertIn("no files", state["error"])
        self.assertEqual(state["steps"]["generate"]["status"], "failed")

    def test_it_needs_the_ai_agent_and_a_prompt(self):
        angular_project(self.parent)
        with mock.patch.object(llm, "available", lambda: (False, "no credentials")):
            with self.assertRaisesRegex(Exception, "AI agent is needed"):
                generate.start(str(self.parent), "shop", "angular", "Build an orders screen", "")
        with self.assertRaisesRegex(Exception, "Describe the UI"):
            generate.start(str(self.parent), "shop", "angular", "short", "")

    # ---- build and check: the AI agent reads a failed build and fixes it
    def _two_files(self):
        return lambda *a, **k: answer(files=[llm.FileEdit(path="src/app/features/orders/orders.ts", content=PAGE_TS),
                                             llm.FileEdit(path="src/app/features/orders/orders.html", content=PAGE_HTML)])

    def test_a_failed_build_is_analysed_and_fixed_by_the_ai_agent(self):
        shop = angular_project(self.parent)
        builds, asked = [], []

        def build_once(run_id, target, tech, log):
            builds.append(1)
            broken = "BROKEN" in (target / "src/app/features/orders/orders.html").read_text(encoding="utf-8")
            return (False, "Error: src/app/features/orders/orders.html:1:1 - NG8001 BROKEN is not a known element") if broken else (True, "")

        def repair(app, changed, error, catalog, system=None, intro=None):
            asked.append((changed, error, intro))
            (app / "src/app/features/orders/orders.html").write_text(PAGE_HTML, encoding="utf-8")
            return ["Cause: an unknown element. Fix: removed it."]

        def ask(*a, **k):
            return answer(files=[llm.FileEdit(path="src/app/features/orders/orders.ts", content=PAGE_TS),
                                 llm.FileEdit(path="src/app/features/orders/orders.html", content="<BROKEN></BROKEN>\n")])
        with mock.patch.object(generate, "_build_once", build_once), mock.patch.object(llm, "repair", repair):
            _, state = self.run_it(self.parent, "shop", ask)
        self.assertEqual(state["status"], "completed", state.get("error"))
        self.assertEqual(len(builds), 2)  # failed, repaired, built again
        self.assertEqual(state["steps"]["build"]["summary"], "the project builds after 1 AI fix")
        self.assertIn("orders.html", asked[0][1])
        self.assertIn("ROOT CAUSE", asked[0][2])
        notes = " ".join(state["result"]["notes"])
        self.assertIn("Build error 1", notes)
        self.assertIn("Cause: an unknown element", notes)
        self.assertIn("NG8001", notes)

    def test_a_build_the_agent_cannot_fix_is_reported_with_its_analysis(self):
        angular_project(self.parent)
        calls = []

        def repair(*a, **k):
            calls.append(1)
            return ["Cause: unclear"]  # changes no file
        with mock.patch.object(generate, "_build_once", lambda *a: (False, "Error: src/app/x.ts:1 - TS2304 nope")), \
                mock.patch.object(llm, "repair", repair):
            _, state = self.run_it(self.parent, "shop", self._two_files())
        self.assertEqual(state["status"], "failed")
        self.assertEqual(len(calls), 1)  # a repair that changes nothing is not repeated
        self.assertIn("does not build", state["error"])
        self.assertIn("the repair changed no file", " ".join(state["result"]["notes"]))
        self.assertEqual(state["steps"]["build"]["status"], "failed")

    def test_the_agent_may_fix_an_existing_file_the_error_names_and_undo_restores_it(self):
        shop = angular_project(self.parent)
        config = shop / "src/app/app.config.ts"
        config.write_text("export const original = 1;\n", encoding="utf-8")
        state_ok = {"fixed": False}

        def build_once(run_id, target, tech, log):
            return (True, "") if state_ok["fixed"] else (False, "Error: src/app/app.config.ts:1:1 - TS2304 missing provider")

        def repair(app, changed, error, catalog, system=None, intro=None):
            self.assertIn("src/app/app.config.ts", changed)
            (app / "src/app/app.config.ts").write_text("export const fixed = 1;\n", encoding="utf-8")
            state_ok["fixed"] = True
            return ["Cause: provider. Fix: added it."]
        with mock.patch.object(generate, "_build_once", build_once), mock.patch.object(llm, "repair", repair):
            run_id, state = self.run_it(self.parent, "shop", self._two_files())
        self.assertEqual(state["status"], "completed", state.get("error"))
        self.assertIn("src/app/app.config.ts", state["result"]["modified"])
        generate.undo(run_id)
        self.assertEqual(config.read_text(encoding="utf-8"), "export const original = 1;\n")

    # ---- retry one stage
    def test_a_failed_build_can_be_retried_without_asking_the_agent_to_write_again(self):
        shop = angular_project(self.parent)
        ok = {"v": False}
        asked = []
        with mock.patch.object(generate, "_build_once", lambda *a: (ok["v"], "" if ok["v"] else "Error: nope")), \
                mock.patch.object(llm, "repair", lambda *a, **k: ["AI: nothing"]):
            run_id, state = self.run_it(self.parent, "shop", self._two_files())
            self.assertEqual(state["status"], "failed")
            ok["v"] = True
            with mock.patch.object(llm, "ask_edits", lambda *a, **k: asked.append(1)):
                generate.retry(run_id, "build")
                generate._threads[run_id].join(60)
        state = generate.get(run_id)
        self.assertEqual(state["status"], "completed", state.get("error"))
        self.assertEqual(asked, [])  # the generate stage was not repeated
        self.assertEqual(len(state["result"]["created"]), 2)
        self.assertTrue((shop / "src/app/features/orders/orders.html").is_file())

    def test_retrying_generate_starts_from_the_original_files(self):
        shop = angular_project(self.parent)
        route = "export const routes: Routes = [];\n"
        run_id, state = self.run_it(self.parent, "shop", lambda *a, **k: answer(
            files=[llm.FileEdit(path="src/app/features/orders/orders.ts", content=PAGE_TS)],
            changes=[llm.Change(path="src/app/app.routes.ts", find=route, replace="export const routes: Routes = []; // v1\n")]))
        self.assertIn("v1", (shop / "src/app/app.routes.ts").read_text(encoding="utf-8"))
        seen = {}

        def ask(task, app, *a, **k):
            seen["routes"] = (app / "src/app/app.routes.ts").read_text(encoding="utf-8")
            seen["old"] = (app / "src/app/features/orders/orders.ts").exists()
            return answer(files=[llm.FileEdit(path="src/app/features/orders/orders2.ts", content=PAGE_TS)])
        with mock.patch.object(llm, "ask_edits", ask):
            generate.retry(run_id, "generate")
            generate._threads[run_id].join(60)
        self.assertNotIn("v1", seen["routes"])
        self.assertFalse(seen["old"])
        state = generate.get(run_id)
        self.assertEqual(state["result"]["created"], ["src/app/features/orders/orders2.ts"])

    def test_retry_refuses_while_working_and_when_an_earlier_stage_has_not_passed(self):
        angular_project(self.parent)
        run_id, _ = self.run_it(self.parent, "shop", self._two_files())
        with self.assertRaisesRegex(Exception, "Unknown stage"):
            generate.retry(run_id, "nope")
        store.update_state(run_id, step=("library", {"title": "x", "status": "failed", "summary": ""}))
        with self.assertRaisesRegex(Exception, "earlier stage"):
            generate.retry(run_id, "build")

    # ---- more requests in the same task, and screenshots
    PNG = "data:image/png;base64,iVBORw0KGgo="

    def test_a_second_request_changes_the_same_project_and_can_be_retried_alone(self):
        shop = angular_project(self.parent)
        run_id, state = self.run_it(self.parent, "shop", lambda *a, **k: answer(
            files=[llm.FileEdit(path="src/app/features/orders/orders.ts", content=PAGE_TS),
                   llm.FileEdit(path="src/app/features/orders/orders.html", content=PAGE_HTML)]))
        self.assertEqual(state["status"], "completed", state.get("error"))
        seen = {}

        def second(task, app, paths, *a, **k):
            seen.update(task=task, paths=paths, pictures=list(llm.IMAGES.get()))
            return answer(files=[llm.FileEdit(path="src/app/features/orders/orders.html", content=PAGE_HTML + "<p>v2</p>\n"),
                                 llm.FileEdit(path="src/app/features/orders/extra.ts", content=PAGE_TS)])
        with mock.patch.object(llm, "ask_edits", second):
            generate.follow_up(run_id, "Remove the search box and add a total row", [{"name": "a.png", "data": self.PNG}])
            generate._threads[run_id].join(60)
        state = generate.get(run_id)
        self.assertEqual(state["status"], "completed", state.get("error"))
        self.assertEqual(len(state["requests"]), 2)
        self.assertIn("<already_built>", seen["task"])
        self.assertIn("Remove the search box", seen["task"])
        self.assertIn("src/app/features/orders/orders.html", seen["paths"])  # the earlier files are sent
        self.assertEqual(len(seen["pictures"]), 1)
        self.assertEqual(state["requests"][1]["images"], ["2-1.png"])
        self.assertIn("v2", (shop / "src/app/features/orders/orders.html").read_text(encoding="utf-8"))
        self.assertEqual(state["result"]["created"], ["src/app/features/orders/orders.ts", "src/app/features/orders/orders.html",
                                                      "src/app/features/orders/extra.ts"])
        self.assertEqual(state["result"]["modified"], [])  # a file made by this task is not listed as a changed one
        # retrying the generate stage undoes only the second request
        with mock.patch.object(llm, "ask_edits", lambda *a, **k: seen.update(back=(shop / "src/app/features/orders/orders.html").read_text(
                encoding="utf-8"), extra=(shop / "src/app/features/orders/extra.ts").exists()) or answer(
                files=[llm.FileEdit(path="src/app/features/orders/orders.html", content=PAGE_HTML + "<p>v3</p>\n")])):
            generate.retry(run_id, "generate")
            generate._threads[run_id].join(60)
        self.assertNotIn("v2", seen["back"])
        self.assertFalse(seen["extra"])
        self.assertTrue((shop / "src/app/features/orders/orders.ts").is_file())  # the first request stays
        with self.assertRaisesRegex(Exception, "already set up"):
            generate.retry(run_id, "project")
        generate.undo(run_id)  # and Undo still removes the whole task
        self.assertFalse((shop / "src/app/features/orders").exists())

    def test_pictures_are_checked_and_one_box_holds_the_requirements(self):
        angular_project(self.parent)
        with self.assertRaisesRegex(Exception, "PNG, JPEG"):
            generate.start(str(self.parent), "shop", "angular", "Build an orders screen", "", [{"data": "data:text/html;base64,AAAA"}])
        with self.assertRaisesRegex(Exception, "at most"):
            generate.start(str(self.parent), "shop", "angular", "Build an orders screen", "", [{"data": self.PNG}] * 5)
        with self.assertRaisesRegex(Exception, "larger than"):
            big = "data:image/png;base64," + "A" * 6_000_000
            generate.start(str(self.parent), "shop", "angular", "Build an orders screen", "", [{"data": big}])
        run_id, state = self.run_it(self.parent, "shop", self._two_files(), prompt="Orders table.\nAcceptance:\n- sortable", criteria="")
        self.assertEqual(state["requests"][0]["text"], "Orders table.\nAcceptance:\n- sortable")

    def test_a_request_cannot_be_added_while_the_last_one_is_not_finished(self):
        angular_project(self.parent)
        with mock.patch.object(generate, "_build_once", lambda *a: (False, "Error: nope")), mock.patch.object(llm, "repair", lambda *a, **k: []):
            run_id, state = self.run_it(self.parent, "shop", self._two_files())
        self.assertEqual(state["status"], "failed")
        with self.assertRaisesRegex(Exception, "Finish or retry"):
            generate.follow_up(run_id, "Add a footer")

    def test_a_plain_html_project_is_created_and_gets_the_library(self):
        def ask(*a, **k):
            return answer(files=[llm.FileEdit(path="orders.html", content="<!doctype html><html><head></head><body>"
                                                                           "<pui-lib-button>Go</pui-lib-button></body></html>")])
        with mock.patch("pod.generate.web.add_library", lambda app, *a, **k: (app / "library.txt").write_text("x") or {}):
            run_id, state = self.run_it(self.parent, "pages", ask, tech="html")
        self.assertEqual(state["status"], "completed", state.get("error"))
        self.assertTrue((self.parent / "pages" / "index.html").is_file())  # created by the pod
        self.assertTrue((self.parent / "pages" / "orders.html").is_file())
        self.assertEqual(state["result"]["run"], "Open index.html in a browser")


if __name__ == "__main__":
    unittest.main()
