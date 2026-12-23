"""End-to-end runs of the real graph and agents. Only npm and `ng build` are faked."""
import os
import re
import time
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

PROJECT = Path(__file__).resolve().parent.parent
FIXTURES = PROJECT / "tests" / "fixtures"
HOME = Path(tempfile.mkdtemp(prefix="pod-test-"))
os.environ.update(POD_HOME=str(HOME), POD_FAKE_BUILD="1", POD_ENABLE_STEPS="prepare,upgrade", POD_AI_PARALLEL="1")
sys.path.insert(0, str(PROJECT))

from langgraph.types import Command  # noqa: E402

from pod import indexer, runner, shell, store  # noqa: E402


def tearDownModule():
    shutil.rmtree(HOME, ignore_errors=True)


HOME = "migrate-src_app_home_p1"  # the component of the sample app the codemod converts
INLINE = "migrate-src_app_inline_p1"  # template inside the .ts file: only the AI agent can convert it


class Pipeline(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        indexer.index(str(FIXTURES / "library"), force=True)
        # Whatever credentials this machine has, a test must never reach a real AI service.
        from unittest import mock
        from pod.agents import llm
        cls._no_ai = mock.patch.object(llm, "_ask_once", side_effect=RuntimeError("tests never call a real AI service"))
        cls._no_ai.start()

    @classmethod
    def tearDownClass(cls):
        cls._no_ai.stop()

    def copy_of_app(self, git=False):
        app = Path(tempfile.mkdtemp(prefix="pod-app-"))
        shutil.copytree(FIXTURES / "app", app, dirs_exist_ok=True)
        if git:
            for args in (["init", "-q"], ["add", "-A"], ["-c", "user.name=t", "-c", "user.email=t@t", "commit", "-qm", "x"]):
                subprocess.run(["git", "-C", str(app), *args], check=True, capture_output=True)
        return app

    def start(self, source=None):
        source = source or self.copy_of_app()
        self.source = Path(source)
        run, value = runner.create(source=str(source), audit=False)
        runner.drive(run, value)
        return run

    def start_with_ai(self, source):
        self.source = Path(source)
        run, value = runner.create(source=str(source), audit=False, allow_ai=True)
        runner.drive(run, value)
        return run

    def decide(self, run, approved=True, selection=None, all_remaining=False):
        runner.drive(run, Command(resume={"approved": approved, "selection": selection, "by": "test",
                                          "all": bool(approved and all_remaining)}))
        return store.read_json(store.RUNS / run / "state.json")

    def template(self, run):
        return (store.WORK / run / "ui" / "src" / "app" / "home.html").read_text(encoding="utf-8")

    def log(self, run):
        return subprocess.run(["git", "-C", str(store.WORK / run), "log", "--format=%s"],
                              capture_output=True, text=True).stdout.splitlines()

    def test_install_and_upgrade_are_shown_as_turned_off_and_do_not_run(self):
        from unittest import mock
        from pod import graph
        ran = []
        with mock.patch.dict(os.environ, {"POD_ENABLE_STEPS": ""}), \
             mock.patch.object(graph.setup, "install", lambda *a, **k: ran.append("install")), \
             mock.patch.object(graph.setup, "upgrade", lambda *a, **k: ran.append("upgrade")):
            run = self.start()
            self.decide(run)
            state = self.decide(run, selection=["button"])
            self.assertEqual(state["steps"]["prepare"]["status"], "disabled")
            self.assertEqual(state["steps"]["upgrade-20"]["status"], "disabled")
            self.assertEqual(state["gate"]["step"], "library", "the library step comes straight after the plan")
            state = self.decide(run)          # library
            self.assertEqual(state["gate"]["step"], HOME)
            self.assertEqual(self.decide(run)["status"], "completed")
        self.assertEqual(ran, [], "neither step ran")

    def test_components_are_prepared_ahead_and_each_is_asked_once(self):
        from unittest import mock
        from pod.agents import llm
        asked = []

        def request(app, paths, items, catalog, insist=False):
            asked.append((tuple(paths), app.name))
            return llm.Edits(files=[], notes=[])

        with mock.patch.dict(os.environ, {"POD_AI_PARALLEL": "3"}), mock.patch.object(llm, "available", lambda: (True, "fake")), \
             mock.patch.object(llm, "check_sign_in", lambda: (True, "")), mock.patch.object(llm, "repair", lambda *a, **k: []), \
             mock.patch.object(llm, "_component_request", request):
            run = self.start_with_ai(self.copy_of_app())
            self.decide(run)
            state = self.decide(run, selection=["button", "input", "textarea"])
            while state["status"] == "waiting":
                state = self.decide(run, all_remaining=True)
        self.assertEqual(state["status"], "completed")
        self.assertTrue(asked)
        self.assertEqual({where for _, where in asked}, {"prefetch"}, "every answer was prepared on the copy and then used")
        self.assertEqual(len(asked), len({paths for paths, _ in asked}), "no component is asked twice")
        self.assertFalse((store.RUNS / run / "prefetch").exists(), "the copy is removed at the end")

    def test_start_goes_on_with_the_same_run_and_picks_up_a_new_component(self):
        run = self.start()
        self.decide(run)
        state = self.decide(run, selection=["button", "input", "textarea"])
        while state["status"] == "waiting":
            state = self.decide(run, all_remaining=True)
        self.assertEqual(state["status"], "completed")
        base, converted = state["base"], (self.source / "ui" / "src" / "app" / "home.html").read_text(encoding="utf-8")
        added = self.source / "ui" / "src" / "app" / "later.html"
        added.write_text("<button type=\"button\">Later</button>\n", encoding="utf-8")
        (added.with_suffix(".ts")).write_text(
            "import { Component } from '@angular/core';\n@Component({ selector: 'app-later', templateUrl: './later.html' })\n"
            "export class LaterComponent {}\n", encoding="utf-8")

        runner.continue_run(run)                              # the Start button
        runner._active[run].join()
        state = store.read_json(store.RUNS / run / "state.json")
        self.assertEqual(state["status"], "waiting")
        self.assertEqual(state["gate"]["step"], "migrate-src_app_later_p1", "only the new component is migrated")
        self.assertEqual(state["base"], base, "the same run and the same copy")
        state = self.decide(run)
        self.assertEqual(state["status"], "completed")
        self.assertIn("pui-lib-button", added.read_text(encoding="utf-8"), "written into your folder")
        self.assertEqual((self.source / "ui" / "src" / "app" / "home.html").read_text(encoding="utf-8"), converted)
        self.assertEqual(state["steps"][HOME]["status"], "committed", "the earlier work is still listed")

        runner.continue_run(run)                              # nothing left: it ends at once
        runner._active[run].join()
        state = store.read_json(store.RUNS / run / "state.json")
        self.assertEqual(state["status"], "completed")
        self.assertIn("Nothing new", state["note"])

    def test_stop_during_a_review_ends_the_run_and_start_brings_the_component_back(self):
        run = self.start()
        self.decide(run)
        self.decide(run, selection=["button"])
        state = self.decide(run)          # library
        self.assertEqual(state["gate"]["step"], HOME)
        runner.decide(run, False, stop_run=True)              # the Stop button
        runner._active[run].join()
        state = store.read_json(store.RUNS / run / "state.json")
        self.assertEqual(state["status"], "stopped")
        runner.continue_run(run)
        runner._active[run].join()
        state = store.read_json(store.RUNS / run / "state.json")
        self.assertEqual(state["gate"]["step"], HOME)
        self.assertEqual(self.decide(run)["status"], "completed")
        self.assertIn("pui-lib-button", self.template(run))

    def test_what_the_codemod_leaves_goes_to_the_ai_agent_once(self):
        from unittest import mock
        from pod.agents import llm
        sent = []

        def agent(app, paths, items, catalog, **_):
            sent.extend((i["file"], i["element"]) for i in items)
            return llm.Edits(files=[], notes=[], kept=[])   # it keeps everything, as for a cell the library cannot draw

        def run_all(source):
            run = self.start_with_ai(source)
            self.decide(run)
            state = self.decide(run, selection=["button", "input", "textarea"])
            while state["status"] == "waiting":
                state = self.decide(run, all_remaining=True)
            return state

        app = self.copy_of_app()
        with mock.patch.object(llm, "available", lambda: (True, "fake")), \
             mock.patch.object(llm, "check_sign_in", lambda: (True, "")), \
             mock.patch.object(llm, "migrate_component", agent), mock.patch.object(llm, "repair", lambda *a, **k: []):
            first = run_all(app)
            self.assertEqual(first["status"], "completed")
            self.assertIn(("src/app/home.html", "button"), sent, "the icon button the codemod skips is not dropped")
            self.assertLess(first["coverage"]["percent"], 100)
            kept = [i for f in first["coverage"]["files"] for i in f["items"]]
            self.assertTrue(kept and all(i["reason"] for i in kept), "everything left says why")
            sent.clear()
            second = run_all(app)
            self.assertEqual(sent, [], "unchanged files are not sent to the AI agent again")
            self.assertEqual(second["components"], [], "and nothing is migrated twice")

    def test_full_run_with_approvals(self):
        run = self.start()
        state = store.read_json(store.RUNS / run / "state.json")
        self.assertEqual(state["gate"]["kind"], "confirm_stack")
        state = self.decide(run)
        self.assertEqual(state["gate"]["kind"], "plan")
        self.assertEqual([o["type"] for o in state["gate"]["options"]], ["button", "input", "textarea"])
        state = self.decide(run, selection=["button", "input", "textarea"])
        self.assertEqual(state["gate"]["step"], "library")
        state = self.decide(run)              # library approved: the components follow, under it
        self.assertEqual(state["gate"]["step"], HOME, "one step per component, all element types together")
        self.assertEqual([c["key"] for c in state["components"]], [HOME, INLINE], "an inline template is listed, not silently ignored")
        self.assertTrue((self.source / "ui" / "library.txt").exists(), "an approved step is in your folder at once")
        self.assertEqual(state["local"]["conflicts"], [])
        state = self.decide(run)
        self.assertEqual(state["status"], "completed")
        self.assertEqual(state["steps"][INLINE]["status"], "skipped")
        self.assertIn("AI agent", state["steps"][INLINE]["summary"], "and it says why")

        html = self.template(run)
        self.assertIn('(buttonClick)="save()"', html)
        self.assertIn("#podForm0", html)
        self.assertIn('(buttonClick)="podForm0.requestSubmit()"', html)
        self.assertIn('<pui-lib-input', html)
        self.assertIn('(blurred)="touched()"', html)
        self.assertIn('<pui-lib-textarea [formControl]="note"></pui-lib-textarea>', html)
        self.assertIn('<button class="icon"', html, "icon-only buttons are left for a person")
        component = (store.WORK / run / "ui" / "src" / "app" / "home.ts").read_text(encoding="utf-8")
        for name in ("ButtonComponent", "PuiInputComponent", "PuiTextareaComponent"):
            self.assertIn(name, component)
        self.assertEqual(len(self.log(run)) - len(self.log_base()), 2, "the library, then the component")
        self.assertTrue((store.RUNS / run / "migration.patch").read_text(encoding="utf-8").strip())
        live = (store.RUNS / run / "live.log").read_text(encoding="utf-8")
        self.assertIn("=== library: committed", live)
        self.assertIn(f"=== {HOME}: committed", live)
        mine = self.source / "ui" / "src" / "app" / "home.html"
        self.assertIn("<pui-lib-textarea", mine.read_text(encoding="utf-8"), "approved changes land in your own folder")
        self.assertEqual(state["local"]["conflicts"], [])
        self.assertTrue((self.source / "ui" / "library.txt").exists())
        self.assertIn("<button", (FIXTURES / "app" / "ui" / "src" / "app" / "home.html").read_text(encoding="utf-8"))

        runner.rollback(run, HOME)
        runner._active[run].join()
        for text in (self.template(run), mine.read_text(encoding="utf-8")):
            self.assertIn("<textarea", text)
            self.assertNotIn("pui-lib-", text, "the component goes back as a whole, and out of your folder too")
        ts = (self.source / "ui" / "src" / "app" / "home.ts").read_text(encoding="utf-8")
        self.assertNotIn("PuiInputComponent", ts, "and so does its TypeScript")

    def test_git_repository_gets_edits_only_no_branch_no_commit(self):
        app = self.copy_of_app(git=True)
        run = self.start(app)
        self.decide(run)
        self.decide(run, selection=["button"])
        self.decide(run)                      # library
        state = self.decide(run)              # buttons
        self.assertEqual(state["status"], "completed")
        git = lambda *a: subprocess.run(["git", "-C", str(app), *a], capture_output=True, text=True).stdout.strip()
        self.assertEqual(len(git("branch", "--list").splitlines()), 1, "no branch is created")
        self.assertEqual(git("rev-list", "--count", "HEAD"), "1", "no commit is made")
        self.assertIn("home.html", git("status", "--porcelain"), "the change is an ordinary edit in your working tree")
        clone_branches = subprocess.run(["git", "-C", str(store.WORK / run), "branch", "--list"],
                                        capture_output=True, text=True).stdout
        self.assertNotIn("migration/", clone_branches)

    def test_a_file_you_edited_during_the_run_is_not_overwritten(self):
        app = self.copy_of_app()
        run = self.start(app)
        self.decide(run)
        self.decide(run, selection=["button"])
        mine = app / "ui" / "src" / "app" / "home.html"
        mine.write_text(mine.read_text(encoding="utf-8") + "<!-- my own note -->\n", encoding="utf-8")
        self.decide(run)                      # library
        state = self.decide(run)              # buttons
        self.assertEqual(state["status"], "completed")
        self.assertIn("ui/src/app/home.html", state["local"]["conflicts"])
        self.assertIn("my own note", mine.read_text(encoding="utf-8"))
        self.assertIn("<button", mine.read_text(encoding="utf-8"))

    def log_base(self):
        return ["baseline"] if not (FIXTURES / "app" / ".git").exists() else []

    def test_rejecting_a_change_discards_it_and_continues(self):
        run = self.start()
        self.decide(run)
        self.decide(run, selection=["button", "textarea"])
        self.decide(run)                       # library
        state = self.decide(run, approved=False)  # the component
        self.assertEqual(state["steps"][HOME]["status"], "rejected")
        self.assertEqual(state["status"], "completed")
        self.assertNotIn("pui-lib-", self.template(run))
        # 'Run again' on that one component runs only it (components are queued by id: file + phase)
        runner.redo(run, HOME)
        deadline = time.time() + 120
        while store.read_json(store.RUNS / run / "state.json")["status"] == "running" and time.time() < deadline:
            time.sleep(0.5)
        state = store.read_json(store.RUNS / run / "state.json")
        self.assertEqual((state["status"], state["gate"]["step"]), ("waiting", HOME), "the one step is asked about again")
        state = self.decide(run)
        self.assertEqual(state["steps"][HOME]["status"], "committed")
        self.assertIn("pui-lib-", self.template(run))

    def test_skipping_a_running_step_undoes_it_and_goes_on(self):
        from pod import graph
        real = graph.verify.run

        def skipped(clone, run_dir, label, baseline=None):
            if label == HOME:
                shell.CURRENT.get().skip()  # what the Skip button does while this step runs
                shell.checkpoint()
            return real(clone, run_dir, label, baseline)

        graph.verify.run = skipped
        try:
            run = self.start()
            self.decide(run)
            self.decide(run, selection=["button", "textarea"])
            state = self.decide(run)          # library, approved
            self.assertEqual(state["steps"][HOME]["status"], "skipped")
            self.assertEqual(state["status"], "completed", "nothing else was waiting, so the run finished")
            self.assertNotIn("pui-lib-", self.template(run))
        finally:
            graph.verify.run = real

    def test_skipping_the_angular_upgrade_still_migrates(self):
        from pod import graph
        real_verify, real_hops, real_upgrade = graph.verify.run, graph.setup.upgrade_hops, graph.setup.upgrade

        def skipped(clone, run_dir, label, baseline=None):
            if label == "upgrade-20":
                shell.CURRENT.get().skip()
                shell.checkpoint()
            return real_verify(clone, run_dir, label, baseline)

        graph.verify.run, graph.setup.upgrade_hops, graph.setup.upgrade = skipped, (lambda profile, catalog: [20]), (lambda *a: None)
        try:
            run = self.start()
            self.decide(run)
            state = self.decide(run, selection=["button"])
            self.assertEqual(state["steps"]["upgrade-20"]["status"], "skipped")
            self.assertEqual(state["status"], "waiting", "the run goes on instead of ending")
            self.assertEqual(state["gate"]["step"], "library", "the library step follows the skipped upgrade")
            state = self.decide(run)          # library
            self.assertEqual(state["gate"]["step"], HOME)
            self.assertEqual(self.decide(run)["status"], "completed")
            self.assertIn("pui-lib-button", self.template(run))
        finally:
            graph.verify.run, graph.setup.upgrade_hops, graph.setup.upgrade = real_verify, real_hops, real_upgrade

    def test_a_step_skipped_by_mistake_can_be_run_again(self):
        from pod import graph
        real = graph.verify.run
        press = {"skip": True}

        def maybe_skip(clone, run_dir, label, baseline=None):
            if label == "library" and press["skip"]:
                shell.CURRENT.get().skip()
                shell.checkpoint()
            return real(clone, run_dir, label, baseline)

        graph.verify.run = maybe_skip
        try:
            run = self.start()
            self.decide(run)
            state = self.decide(run, selection=["button"])
            self.assertEqual(state["steps"]["library"]["status"], "skipped")
            self.assertEqual(state["status"], "stopped")
            press["skip"] = False
            runner.drive(run, None, redo="library")     # what the Run again button starts
            state = store.read_json(store.RUNS / run / "state.json")
            self.assertEqual(state["status"], "waiting")
            self.assertEqual(state["gate"]["step"], "library", "the step is back at its review")
            state = self.decide(run)
            self.assertEqual(state["gate"]["step"], HOME, "and the migration carries on from there")
            self.assertEqual(self.decide(run)["status"], "completed")
            self.assertIn("pui-lib-button", self.template(run))
        finally:
            graph.verify.run = real

    def test_running_the_library_step_again_starts_the_components_again(self):
        run = self.start()
        self.decide(run)
        self.decide(run, selection=["button", "input", "textarea"])
        self.decide(run)                                   # library
        self.assertEqual(self.decide(run)["status"], "completed")   # the component
        runner.rollback(run, HOME)                         # the component is undone...
        runner._active[run].join()
        runner.drive(run, None, redo="library")            # ...then the library step is run again
        state = store.read_json(store.RUNS / run / "state.json")
        self.assertEqual(state["status"], "waiting")
        self.assertEqual(state["gate"]["step"], HOME, "the components start again; they are not forgotten")

    def test_a_failed_angular_upgrade_can_be_skipped(self):
        from pod import graph
        real_hops, real_upgrade = graph.setup.upgrade_hops, graph.setup.upgrade

        def broken(*args):
            raise RuntimeError("ng update failed")

        graph.setup.upgrade_hops, graph.setup.upgrade = (lambda profile, catalog: [20]), broken
        try:
            run = self.start()
            self.decide(run)
            state = self.decide(run, selection=["button"])
            self.assertEqual(state["status"], "failed")
            self.assertEqual(state["current"], "upgrade-20")
            runner.skip(run)                     # what the button next to Retry starts
            runner._active[run].join()
            state = store.read_json(store.RUNS / run / "state.json")
            self.assertEqual(state["steps"]["upgrade-20"]["status"], "skipped")
            self.assertEqual(state["status"], "waiting")
            self.assertEqual(state["gate"]["step"], "library", "the run goes on to the library")
        finally:
            graph.setup.upgrade_hops, graph.setup.upgrade = real_hops, real_upgrade

    def test_a_library_that_clashes_with_old_angular_does_not_stop_the_install(self):
        from pod.agents import setup
        calls = []

        def fake_run(cmd, cwd, **kwargs):
            calls.append(cmd)
            return (0, "ok") if "--legacy-peer-deps" in cmd else (1, "npm error code ERESOLVE")

        real_run, flag = setup.shell.run, os.environ.pop("POD_FAKE_BUILD")
        setup.shell.run = fake_run
        try:
            (Path(tempfile.mkdtemp()) / "x").mkdir()
            app = Path(tempfile.mkdtemp())
            setup.install(app, app / "log.txt")
        finally:
            setup.shell.run = real_run
            os.environ["POD_FAKE_BUILD"] = flag
        self.assertEqual(len(calls), 1, "the first try already has the flag")
        self.assertIn("--legacy-peer-deps", calls[0])

    def test_finished_run_installs_and_builds_your_folder_and_can_check_again(self):
        app = self.copy_of_app()
        (app / "ui" / "angular.json").write_text("{}", encoding="utf-8")   # the folder check is for Angular apps
        run = self.start(app)
        self.decide(run)
        self.decide(run, selection=["button", "input", "textarea"])
        self.decide(run)                        # library
        state = self.decide(run)                # the component: the run is over
        check = state["local"]["check"]
        self.assertTrue(check["ok"], check)
        self.assertEqual(state["local"]["appDir"], "ui")
        runner.check_folder(run)                # the "Check my folder again" button
        runner._active[run].join()
        state = store.read_json(store.RUNS / run / "state.json")
        self.assertTrue(state["local"]["check"]["ok"])
        self.assertFalse(state["checking"])

    def test_components_are_refused_while_the_library_is_not_installed(self):
        run = self.start()
        self.decide(run)
        self.decide(run, selection=["button"])
        state = self.decide(run, approved=False)           # the library step is rejected
        self.assertEqual(state["status"], "stopped")
        self.assertFalse([k for k in state["steps"] if k.startswith("migrate-")], "no component is touched without the library")
        with self.assertRaises(runner.Refused):
            runner.redo(run, HOME)

    def add_shell(self, app, with_sidebar=True):
        base = app / "ui" / "src" / "app"
        (base / "shell").mkdir(parents=True)
        (base / "layout").mkdir()
        (base / "shell" / "shell.component.ts").write_text(
            "import { Component } from '@angular/core';\nimport { RouterOutlet } from '@angular/router';\n"
            "import { HeaderComponent } from '../layout/header.component';\nimport { SidebarComponent } from '../layout/sidebar.component';\n"
            "@Component({ selector: 'app-shell', standalone: true, imports: [RouterOutlet, HeaderComponent, SidebarComponent],"
            " templateUrl: './shell.component.html' })\nexport class ShellComponent {}\n", encoding="utf-8")
        (base / "shell" / "shell.component.html").write_text(
            ("<app-sidebar></app-sidebar>\n" if with_sidebar else "") + "<app-header></app-header>\n<main><router-outlet></router-outlet></main>\n",
            encoding="utf-8")
        for name, tag in (("header", "app-header"), ("sidebar", "app-sidebar")):
            (base / "layout" / f"{name}.component.ts").write_text(
                f"import {{ Component }} from '@angular/core';\n@Component({{ selector: '{tag}', standalone: true, "
                f"templateUrl: './{name}.component.html' }})\nexport class {name.title()}Component {{}}\n", encoding="utf-8")
        (base / "layout" / "header.component.html").write_text(
            "<header><h1>Sample</h1>" + ("" if with_sidebar else '<nav><a routerLink="/a">A</a><a routerLink="/b">B</a></nav>') + "</header>\n", encoding="utf-8")
        (base / "layout" / "sidebar.component.html").write_text('<nav class="sidebar"><a>Home</a></nav>\n', encoding="utf-8")

    def test_the_app_shell_is_found_with_its_kind(self):
        for with_sidebar, kind in ((True, "sidebar"), (False, "menu")):
            app = self.copy_of_app()
            self.add_shell(app, with_sidebar)
            info = store.run_node("shell.mjs", stdin=store.dumps({"app": str(app / "ui")}))
            self.assertTrue(info["found"])
            self.assertEqual(info["kind"], kind)
            self.assertEqual(info["shell"]["className"], "ShellComponent")
            self.assertIn("src/app/shell/shell.component.html", info["files"])
            self.assertFalse(info["migrated"])

    def test_a_layout_wrapped_around_the_router_outlet_is_the_shell(self):
        app = Path(tempfile.mkdtemp(prefix="pod-app-"))
        base = app / "src" / "app"
        base.mkdir(parents=True)
        for name, selector, class_name, template in (
                ("app", "app-root", "App", "<app-main-layout><router-outlet></router-outlet></app-main-layout>"),
                ("layout", "app-main-layout", "MainLayout",
                 "<app-sidebar></app-sidebar><app-header></app-header><main><ng-content></ng-content></main>"),
                ("header", "app-header", "Header", "<header>Title</header>"),
                ("sidebar", "app-sidebar", "Sidebar", "<nav><a>Home</a></nav>")):
            (base / f"{name}.ts").write_text(
                f"@Component({{ selector: '{selector}', template: `{template}` }})\nexport class {class_name} {{}}\n",
                encoding="utf-8")
        info = store.run_node("shell.mjs", stdin=store.dumps({"app": str(app)}))
        self.assertEqual((info["shell"]["className"], info["kind"], info["slot"]), ("MainLayout", "sidebar", "<ng-content"))
        self.assertEqual(info["files"], ["src/app/layout.ts", "src/app/header.ts", "src/app/sidebar.ts"])

    def icon_app(self):
        app = Path(tempfile.mkdtemp(prefix="pod-app-"))
        base = app / "src" / "app"
        base.mkdir(parents=True)
        (base / "page.ts").write_text(
            "import { Component } from '@angular/core';\n@Component({ selector: 'app-page', standalone: true, imports: [],"
            " templateUrl: './page.html' })\nexport class Page {}\n", encoding="utf-8")
        (base / "page.html").write_text(
            '<span class="material-symbols-outlined pill-icon">edit</span>\n<mat-icon>delete</mat-icon>\n'
            '<i class="fa-solid fa-user"></i>\n<i class="bi bi-house"></i>\n<mat-icon>{{ name }}</mat-icon>\n'
            '<span class="material-icons">deployed_code</span>\n', encoding="utf-8")
        return app, base

    def test_every_icon_with_a_library_equivalent_is_converted_and_the_rest_is_listed(self):
        app, base = self.icon_app()
        report = store.run_node("migrate.mjs", stdin=store.dumps(
            {"app": str(app), "types": [], "icons": True, "library": "@solifi/platform-ui-lib", "angularMajor": 20}))
        html = (base / "page.html").read_text(encoding="utf-8")
        self.assertEqual(len(report["replaced"]), 4)
        self.assertIn('<pui-lib-icon name="edit" class="pill-icon"></pui-lib-icon>', html)
        self.assertIn('<pui-lib-icon name="trash"></pui-lib-icon>', html)
        self.assertIn('name="user"', html)
        self.assertIn('name="home"', html)
        self.assertIn("{{ name }}", html, "a dynamic icon name is left for a person")
        self.assertIn("deployed_code", html, "an icon the library does not have is never guessed")
        self.assertEqual(sorted(s["reason"] for s in report["skipped"]),
                         ['no library icon for "deployed_code"', "the icon name is dynamic"])
        self.assertIn("IconComponent", (base / "page.ts").read_text(encoding="utf-8"))

    def test_the_loader_files_are_found_and_the_icons_step_is_listed_after_the_shell(self):
        from pod import graph
        app, base = self.icon_app()
        (base / "busy.html").write_text('<div class="spinner-overlay"><div class="spinner-dots"></div></div>\n', encoding="utf-8")
        (base / "busy.ts").write_text("export class Busy {}\n", encoding="utf-8")
        self.assertEqual(graph._loader_files(app), ["src/app/busy.html", "src/app/busy.ts"])
        (base / "busy.html").write_text("<pui-lib-spinner [overlay]=\"true\"></pui-lib-spinner>\n", encoding="utf-8")
        self.assertEqual(graph._loader_files(app), [], "a replaced loader is not asked about again")

    def test_the_icons_step_runs_before_the_components_and_needs_no_ai_agent(self):
        app = self.copy_of_app()
        home = app / "ui" / "src" / "app" / "home.html"
        home.write_text(home.read_text(encoding="utf-8").replace("deployed_code", "close"), encoding="utf-8")
        run = self.start(app)
        self.decide(run)
        self.decide(run, selection=["button", "input", "textarea"])
        state = self.decide(run)               # library
        self.assertEqual([c["key"] for c in state["components"]][0], "migrate-icons")
        self.assertEqual(state["gate"]["step"], "migrate-icons")
        state = self.decide(run)
        self.assertEqual(state["steps"]["migrate-icons"]["status"], "committed")
        self.assertIn('<pui-lib-icon name="close"', self.template(run))

    def test_answers_as_small_changes_are_applied_exactly_and_refused_when_they_do_not_match(self):
        from pod.agents import llm
        app = Path(tempfile.mkdtemp(prefix="pod-app-"))
        (app / "a.html").write_bytes(b"<p>one</p>\r\n<table>\r\n<tr><td>x</td></tr>\r\n</table>\r\n<p>two</p>\r\n")
        (app / "b.html").write_text("<p>keep</p>\n", encoding="utf-8")
        edits = llm.Edits(notes=[], changes=[
            llm.Change(path="a.html", find="<table>", until="</table>", replace="<pui-lib-table></pui-lib-table>"),
            llm.Change(path="b.html", find="<p>missing</p>", replace="x")])
        changed = llm._apply(app, ["a.html", "b.html"], edits)
        self.assertEqual(changed, ["a.html"])
        self.assertEqual((app / "a.html").read_bytes(), b"<p>one</p>\r\n<pui-lib-table></pui-lib-table>\r\n<p>two</p>\r\n")
        self.assertEqual((app / "b.html").read_text(encoding="utf-8"), "<p>keep</p>\n", "a change that does not match changes nothing")
        self.assertTrue(any("b.html" in n and "not kept" in n for n in edits.notes))

    def test_each_table_is_looked_at_first_and_gets_the_library_table_that_fits(self):
        from pod import tables
        app = Path(tempfile.mkdtemp(prefix="pod-app-"))
        cases = {
            "plain": "<table><tr><th>A</th></tr><tr><td>1</td></tr></table>",
            "data": '<table><tr><th (click)="toggleSort(1)">A</th></tr><tr><td><button>edit</button></td></tr></table>',
            "expand": '<table><tr><th>A</th></tr><tr class="detail-row"><td>x</td></tr></table>',
            "edit": '<table><tr><th>A</th><th>B</th></tr><tr><td><input [(ngModel)]="a"></td><td><input [(ngModel)]="b"></td></tr></table>',
        }
        for name, html in cases.items():
            (app / f"{name}.html").write_text(html, encoding="utf-8")
        use = {name: tables.profile(app, f"{name}.html", 1)["use"] for name in cases}
        self.assertEqual(use, {"plain": "pui-lib-table", "data": "pui-lib-data-table",
                               "expand": "pui-lib-expandable-table", "edit": "pui-lib-editable-table"})

    def test_the_breadcrumb_files_are_found_until_the_library_breadcrumb_is_used(self):
        from pod import graph
        app = Path(tempfile.mkdtemp(prefix="pod-app-"))
        base = app / "src" / "app"
        base.mkdir(parents=True)
        (base / "crumbs.html").write_text('<nav class="breadcrumb" aria-label="Breadcrumb"><a>Home</a></nav>', encoding="utf-8")
        (base / "crumbs.ts").write_text("export class Crumbs {}\n", encoding="utf-8")
        spec = graph.AI_COMMON[graph.BREADCRUMB]
        self.assertEqual(graph._common_files(app, spec), ["src/app/crumbs.html", "src/app/crumbs.ts"])
        (base / "crumbs.html").write_text("<pui-lib-breadcrumb [items]=\"items\"></pui-lib-breadcrumb>", encoding="utf-8")
        self.assertEqual(graph._common_files(app, spec), [])

    def test_the_dead_code_agent_removes_only_what_the_migration_made_unused_and_formats(self):
        app = Path(tempfile.mkdtemp(prefix="pod-app-"))
        base = app / "src" / "app"
        (base / "header").mkdir(parents=True)
        (base / "layout").mkdir()
        (base / "header" / "header.ts").write_text(
            "import { Component } from '@angular/core';\n@Component({ selector: 'app-header', standalone: true, templateUrl: './header.html' })\n"
            "export class Header {}\n", encoding="utf-8")
        (base / "header" / "header.html").write_text("<header>x</header>\n", encoding="utf-8")
        (base / "old.ts").write_text(  # unused before the migration too: not ours to remove
            "import { Component } from '@angular/core';\n@Component({ selector: 'app-old', standalone: true, template: '<i></i>' })\n"
            "export class Old {}\n", encoding="utf-8")
        (base / "layout" / "layout.ts").write_text(
            "import { Component, computed } from '@angular/core';\nimport { Header } from '../header/header';\n"
            "@Component({ selector: 'app-layout', standalone: true, imports: [Header], templateUrl: './layout.html' })\n"
            "export class Layout { oldToggle() { return 1; } keep() { return 2; } }\n", encoding="utf-8")
        (base / "layout" / "layout.html").write_text("<main>{{ keep() }}</main>\n", encoding="utf-8")
        before = {"src/app/layout/layout.html": "<app-header></app-header><b (click)=\"oldToggle()\"></b>{{ keep() }}"}
        report = store.run_node("cleanup.mjs", stdin=store.dumps({
            "app": str(app), "files": ["src/app/layout/layout.ts", "src/app/layout/layout.html"], "before": before,
            "library": {}, "format": True}))
        self.assertEqual(sorted(report["removedFiles"]), ["src/app/header/header.html", "src/app/header/header.ts"])
        self.assertTrue((base / "old.ts").exists(), "code that was already unused before is left alone")
        code = (base / "layout" / "layout.ts").read_text(encoding="utf-8")
        self.assertNotIn("Header", code)
        self.assertNotIn("computed", code)
        self.assertNotIn("oldToggle", code)
        self.assertIn("keep()", code)
        self.assertIn("\n  keep()", code, "the changed file was formatted")

    def test_the_clean_up_step_is_last_and_is_always_reviewed(self):
        from unittest import mock
        with mock.patch.dict(os.environ, {"POD_ENABLE_STEPS": "prepare,upgrade,cleanup"}):
            run = self.start()
            self.decide(run)
            self.decide(run, selection=["button", "input", "textarea"])
            self.decide(run)                      # library
            state = self.decide(run, all_remaining=True)   # the component, and 'approve all' for the rest
            self.assertEqual(state["gate"]["step"], "migrate-cleanup", "the clean-up is reviewed even after 'approve all'")
            self.assertEqual([c["key"] for c in state["components"]][-1], "migrate-cleanup")
            state = self.decide(run)
            self.assertEqual(state["steps"]["migrate-cleanup"]["status"], "committed")
            self.assertIn("formatted", state["steps"]["migrate-cleanup"]["summary"])

    def test_the_library_file_is_copied_even_when_git_ignores_it(self):
        from pod import apply
        from pod.agents import setup
        root, repo = Path(tempfile.mkdtemp(prefix="pod-root-")), Path(tempfile.mkdtemp(prefix="pod-repo-"))
        name = "solifi-platform-ui-lib-1.1.0.tgz"
        (repo / "vendor").mkdir()
        (repo / "vendor" / name).write_bytes(b"library")
        (root / "package.json").write_text(f'{{"dependencies": {{"x": "file:vendor/{name}"}}}}', encoding="utf-8")
        apply._copy_library(root, repo, {})
        self.assertEqual((root / "vendor" / name).read_bytes(), b"library")
        setup.keep_vendor(root)
        self.assertIn("!vendor/*.tgz", (root / ".gitignore").read_text(encoding="utf-8"))

    def test_a_single_component_app_without_a_router_still_has_a_shell(self):
        app = Path(tempfile.mkdtemp(prefix="pod-app-"))
        (app / "src" / "app").mkdir(parents=True)
        (app / "src" / "app" / "app.component.ts").write_text(
            "import { Component } from '@angular/core';\n@Component({ selector: 'app-root', template: `\n"
            "<header><nav><a href=\"#about\">About</a></nav></header>\n<section id=\"about\">Hi</section>\n` })\n"
            "export class AppComponent {}\n", encoding="utf-8")
        info = store.run_node("shell.mjs", stdin=store.dumps({"app": str(app)}))
        self.assertTrue(info["found"])
        self.assertEqual(info["kind"], "menu")
        self.assertFalse(info["outlet"], "there is no router outlet to keep")
        self.assertEqual(info["files"], ["src/app/app.component.ts"])

    def test_the_shell_is_listed_first_and_skipped_clearly_without_the_ai_agent(self):
        app = self.copy_of_app()
        self.add_shell(app)
        run = self.start(app)
        self.decide(run)
        self.decide(run, selection=["button", "input", "textarea"])
        state = self.decide(run)               # library
        keys = [c["key"] for c in state["components"]]
        self.assertEqual(keys[0], "migrate-shell", "the entry point comes before every other component")
        self.assertEqual(state["steps"]["migrate-shell"]["status"], "skipped")
        self.assertIn("Allow the AI agent", state["steps"]["migrate-shell"]["summary"])
        self.assertEqual(state["gate"]["step"], HOME, "the rest of the migration goes on")

    def test_the_ai_agent_migrates_the_shell_first_and_it_is_never_auto_approved(self):
        from pod.agents import llm
        app = self.copy_of_app()
        self.add_shell(app)
        seen = {}

        def fake_migrate(folder, info, catalog):
            seen["kind"] = info["kind"]
            (folder / info["shell"]["html"]).write_text(
                "<pui-lib-app-shell headerAppTitle=\"Sample\"><router-outlet></router-outlet></pui-lib-app-shell>\n", encoding="utf-8")
            code = folder / info["shell"]["ts"]
            code.write_text(code.read_text(encoding="utf-8").replace("RouterOutlet, HeaderComponent, SidebarComponent",
                                                                     "RouterOutlet, PuiAppShellComponent") +
                            "// PuiAppShellComponent\n", encoding="utf-8")
            return ["header and menu mapped"]

        real = (llm.available, llm.migrate_shell, llm.migrate_component, llm.repair)
        llm.available, llm.migrate_shell = (lambda: (True, "fake")), fake_migrate
        llm.migrate_component, llm.repair = (lambda *a, **k: llm.Edits(files=[], notes=[])), (lambda *a, **k: [])   # no network in tests
        try:
            run, value = runner.create(source=str(app), audit=False, allow_ai=True)
            self.source = app
            runner.drive(run, value)
            self.decide(run)
            self.decide(run, selection=["button", "input", "textarea"])
            state = self.decide(run)           # library
            self.assertEqual(state["gate"]["step"], "migrate-shell", "the shell is reviewed first")
            self.assertEqual(seen["kind"], "sidebar")
            state = self.decide(run, all_remaining=True)   # "approve this and all remaining"
            self.assertEqual(state["steps"]["migrate-shell"]["status"], "committed")
            self.assertEqual(state["status"], "completed", "everything after the shell went through without asking")
            self.assertIn("pui-lib-app-shell", (app / "ui" / "src" / "app" / "shell" / "shell.component.html").read_text(encoding="utf-8"))
        finally:
            llm.available, llm.migrate_shell, llm.migrate_component, llm.repair = real

    def test_a_repair_of_lost_behaviour_gets_the_files_and_a_repaired_step_stays(self):
        from unittest import mock
        from pod.agents import llm, trace
        repaired = []

        def convert(app, paths, items, catalog, **_):  # the answer forgets the click handler
            file = app / "src/app/inline.ts"
            if "src/app/inline.ts" in paths:
                self.before = file.read_text(encoding="utf-8")
                file.write_text(re.sub(r"\(click\)=\"[^\"]*\"", "", self.before), encoding="utf-8")
            return llm.Edits(files=[], notes=[])

        def repair(app, changed, error, catalog, *_):
            repaired.append((changed, error))
            if "src/app/inline.ts" in changed:
                (app / "src/app/inline.ts").write_text(self.before.replace("<button", "<button data-x"), encoding="utf-8")
            return []

        source = self.copy_of_app()
        (source / "ui/src/app/inline.ts").write_text(
            "import { Component } from '@angular/core';\n@Component({ selector: 'app-inline', template: `<button (click)=\"go()\">Go</button>` })\n"
            "export class InlineComponent { go() {} }\n", encoding="utf-8")
        with mock.patch.object(llm, "available", lambda: (True, "fake")), mock.patch.object(llm, "check_sign_in", lambda: (True, "")), \
             mock.patch.object(llm, "migrate_component", convert), mock.patch.object(llm, "repair", repair), \
             mock.patch.dict(os.environ, {"POD_AI_PARALLEL": "1"}):
            run = self.start_with_ai(source)
            self.decide(run)
            state = self.decide(run, selection=["button"])
            while state["status"] == "waiting" and state["gate"].get("step") != INLINE:
                state = self.decide(run)
        lost = [(files, error) for files, error in repaired if "go()" in error]
        self.assertEqual(len(lost), 1, "asked once, before a build")
        self.assertIn("src/app/inline.ts", lost[0][0], "the file to repair is sent")
        self.assertEqual(state["gate"]["kind"], "review", "the repaired step is offered for review, not rolled back")

    def test_the_ai_agent_can_be_turned_on_later_and_the_skipped_shell_run_again(self):
        from pod.agents import llm
        app = self.copy_of_app()
        self.add_shell(app)

        def fake_migrate(folder, info, catalog):
            (folder / info["shell"]["html"]).write_text(
                "<pui-lib-app-shell><router-outlet></router-outlet></pui-lib-app-shell>\n", encoding="utf-8")
            code = folder / info["shell"]["ts"]
            code.write_text(code.read_text(encoding="utf-8").replace("RouterOutlet, HeaderComponent, SidebarComponent",
                                                                     "RouterOutlet, PuiAppShellComponent"), encoding="utf-8")
            return []

        run = self.start(app)                  # started with the AI agent off
        self.decide(run)
        self.decide(run, selection=["button"])
        state = self.decide(run)               # library
        self.assertEqual(state["steps"]["migrate-shell"]["status"], "skipped")
        self.assertEqual(self.decide(run)["status"], "completed")
        real = (llm.available, llm.migrate_shell, llm.migrate_component, llm.repair)
        llm.available, llm.migrate_shell = (lambda: (False, "no credentials")), fake_migrate
        try:
            with self.assertRaises(runner.Refused) as refused:
                runner.redo(run, "migrate-shell", True)
            self.assertIn("no credentials", str(refused.exception))
            llm.available = lambda: (True, "fake")
            llm.migrate_component, llm.repair = (lambda *a, **k: llm.Edits(files=[], notes=[])), (lambda *a, **k: [])
            runner.redo(run, "migrate-shell", True)   # the button 'Turn on the AI agent and run again'
            runner._active[run].join()
            state = store.read_json(store.RUNS / run / "state.json")
            self.assertTrue(state["allowAi"])
            self.assertEqual(state["status"], "waiting")
            self.assertEqual(state["gate"]["step"], "migrate-shell")
            self.assertEqual(self.decide(run)["steps"]["migrate-shell"]["status"], "committed")
        finally:
            llm.available, llm.migrate_shell, llm.migrate_component, llm.repair = real

    def test_a_shell_the_ai_agent_gets_wrong_is_not_kept(self):
        from pod.agents import llm
        app = self.copy_of_app()
        self.add_shell(app)
        real = (llm.available, llm.migrate_shell, llm.migrate_component, llm.repair)
        llm.available, llm.migrate_shell = (lambda: (True, "fake")), (lambda folder, info, catalog: ["did nothing useful"])
        llm.migrate_component, llm.repair = (lambda *a, **k: llm.Edits(files=[], notes=[])), (lambda *a, **k: [])   # no network in tests
        try:
            run, value = runner.create(source=str(app), audit=False, allow_ai=True)
            self.source = app
            runner.drive(run, value)
            self.decide(run)
            self.decide(run, selection=["button"])
            state = self.decide(run)           # library
            self.assertEqual(state["steps"]["migrate-shell"]["status"], "rolled_back")
            self.assertIn("app-sidebar", (app / "ui" / "src" / "app" / "shell" / "shell.component.html").read_text(encoding="utf-8"),
                          "the old shell is untouched")
        finally:
            llm.available, llm.migrate_shell, llm.migrate_component, llm.repair = real

    def test_the_library_and_the_shell_go_ahead_even_when_there_is_nothing_for_the_codemod(self):
        app = self.copy_of_app()
        base = app / "ui" / "src" / "app"
        for html in list(base.rglob("*.html")):
            html.write_text("<p>nothing to convert here</p>\n", encoding="utf-8")
        for code in base.rglob("*.ts"):
            code.write_text(code.read_text(encoding="utf-8").replace("<button", "<span").replace("</button>", "</span>")
                            .replace("<input", "<span").replace("<textarea", "<span").replace("</textarea>", "</span>"), encoding="utf-8")
        self.add_shell(app)
        run = self.start(app)
        state = self.decide(run)                 # confirm the detected technology
        self.assertEqual(state["gate"]["kind"], "plan")
        self.assertTrue(state["gate"]["canMigrate"], "the library and the app shell do not depend on plain buttons")
        self.assertEqual(len(state["gate"]["steps"]), 6)
        state = self.decide(run, selection=[])   # no element types ticked
        self.assertEqual(state["gate"]["step"], "library")
        state = self.decide(run)
        self.assertEqual(state["steps"]["library"]["status"], "committed")
        self.assertEqual([c["key"] for c in state["components"]], ["migrate-shell"], "the shell is still planned")
        self.assertEqual(state["steps"]["migrate-shell"]["status"], "skipped", "AI is off, so it is skipped with the reason")
        self.assertEqual(state["status"], "completed")

    def test_the_library_is_installed_from_the_registry_and_the_shipped_copy_only_when_asked_for(self):
        from pod.agents import setup
        calls = []

        def fake_check(cmd, cwd, **kwargs):
            calls.append(cmd)
            if any(str(c).startswith("@solifi/platform-ui-lib@") for c in cmd):
                raise RuntimeError("npm error code E401")
            return ""

        real, flag = setup.shell.check, os.environ.pop("POD_FAKE_BUILD")
        os.environ["POD_USE_BUNDLED_LIBRARY"] = "1"  # without it the registry's refusal is the end of it (test_phases)
        setup.shell.check = fake_check
        said = []
        real_say, setup.shell.say = setup.shell.say, said.append
        try:
            app = Path(tempfile.mkdtemp())
            (app / "angular.json").write_text('{"projects": {"a": {"architect": {"build": {"options": {}}}}}}', encoding="utf-8")
            tarball = Path(tempfile.mkdtemp()) / "solifi-platform-ui-lib-1.1.0.tgz"
            tarball.write_bytes(b"x")
            spec = setup.add_library_from_registry_first(app, "1.1.0", str(tarball), app / "log.txt")
        finally:
            setup.shell.check, setup.shell.say = real, real_say
            os.environ["POD_FAKE_BUILD"] = flag
            os.environ.pop("POD_USE_BUNDLED_LIBRARY", None)
        self.assertIn("--save-exact", calls[0], "the version is pinned in package.json")
        self.assertTrue(spec.startswith("./vendor/"), "the shipped copy is used when the registry says no")
        self.assertTrue(any("npm registry" in line for line in said), "and the person is told why")

    def test_nothing_is_checked_or_claimed_when_nothing_was_changed(self):
        app = self.copy_of_app()
        (app / "ui" / "angular.json").write_text("{}", encoding="utf-8")
        run = self.start(app)
        state = self.decide(run, approved=False)   # stop at the first gate
        self.assertNotIn("check", state.get("local") or {})
        with self.assertRaises(runner.Refused) as refused:
            runner.check_folder(run)
        self.assertIn("not changed anything", str(refused.exception))

    def test_stop_now_can_be_continued(self):
        from pod import graph
        real = graph.verify.run
        press = {"stop": True}

        def maybe_stop(clone, run_dir, label, baseline=None):
            if label == HOME and press["stop"]:
                shell.CURRENT.get().stop()
                shell.checkpoint()
            return real(clone, run_dir, label, baseline)

        graph.verify.run = maybe_stop
        try:
            run = self.start()
            self.decide(run)
            self.decide(run, selection=["button"])
            state = self.decide(run)                     # library approved, buttons stopped
            self.assertEqual(state["status"], "interrupted")
            self.assertIn("Continue", state["error"])
            self.assertNotIn("pui-lib-button", self.template(run), "the unfinished step was undone")
            press["stop"] = False
            runner.drive(run, None)                      # what Continue from this step starts
            state = store.read_json(store.RUNS / run / "state.json")
            self.assertEqual(state["status"], "waiting")
            self.assertEqual(state["gate"]["step"], HOME)
            self.assertEqual(self.decide(run)["status"], "completed")
        finally:
            graph.verify.run = real

    def test_failed_check_rolls_the_step_back(self):
        app = self.copy_of_app()
        # The fake build fails as soon as a library button appears next to this marker.
        from pod import graph
        real = graph.verify.run

        def failing(clone, run_dir, label, baseline=None):
            result = real(clone, run_dir, label, baseline)
            if label == HOME:
                result.update(ok=False, buildError="boom")
            return result

        graph.verify.run = failing
        try:
            run = self.start(app)
            self.decide(run)
            self.decide(run, selection=["button"])
            state = self.decide(run)
            self.assertEqual(state["gate"]["kind"], "failed")
            self.assertEqual(state["steps"][HOME]["status"], "rolled_back")
            self.assertNotIn("pui-lib-button", self.template(run))
            self.assertEqual(self.decide(run)["status"], "completed")
        finally:
            graph.verify.run = real
            shutil.rmtree(app, ignore_errors=True)

    def test_failed_library_install_blocks_migration_and_can_be_retried(self):
        from pod import graph
        real = graph.setup.add_library

        def broken(*args):
            raise RuntimeError("registry unreachable")

        graph.setup.add_library = broken
        try:
            run = self.start()
            self.decide(run)
            state = self.decide(run, selection=["button"])
        finally:
            graph.setup.add_library = real
        self.assertEqual(state["status"], "failed")
        self.assertEqual(state["steps"]["library"]["status"], "failed")
        self.assertNotIn(HOME, state["steps"])
        runner.drive(run, None)  # retry
        state = store.read_json(store.RUNS / run / "state.json")
        self.assertEqual(state["gate"]["step"], "library")

    def test_without_access_to_the_library_the_run_stops_before_the_slow_part_and_retry_goes_on(self):
        from pod import graph
        real = graph.setup.check_library_access

        def refused(app, version):
            raise graph.setup.NoLibraryAccess("not installed (E404).\n\nConfigure .npmrc with your GitLab personal access token")

        graph.setup.check_library_access = refused
        try:
            run = self.start()
            self.decide(run)
            state = self.decide(run, selection=["button"])
        finally:
            graph.setup.check_library_access = real
        self.assertEqual(state["status"], "failed")
        self.assertIn("Configure .npmrc", state["error"])
        self.assertEqual(state["steps"]["prepare"]["summary"], "not installed (E404). See the message below.")
        runner.drive(run, None)  # retry
        state = store.read_json(store.RUNS / run / "state.json")
        self.assertEqual(state["gate"]["step"], "library")

    def test_each_component_changes_template_and_typescript_together_and_approve_all(self):
        app = self.copy_of_app()
        folder = app / "ui" / "src" / "app" / "b"
        folder.mkdir()
        (folder / "b.component.ts").write_text("import { Component } from '@angular/core';\n@Component({ selector: 'app-b', "
                                              "standalone: false, templateUrl: './b.component.html' })\nexport class BComponent {}\n", encoding="utf-8")
        (folder / "b.component.html").write_text('<button (click)="go()">Go</button>\n', encoding="utf-8")
        (folder / "b.module.ts").write_text("import { NgModule } from '@angular/core';\nimport { BComponent } from './b.component';\n"
                                           "@NgModule({ declarations: [BComponent] })\nexport class BModule {}\n", encoding="utf-8")
        run = self.start(app)
        self.decide(run)
        self.decide(run, selection=["button"])
        state = self.decide(run)              # library
        first = "migrate-src_app_b_b_component_p1"
        self.assertEqual([c["key"] for c in state["components"]], [first, HOME, INLINE])
        self.assertEqual(state["gate"]["step"], first, "components are migrated one at a time")
        clone = store.WORK / run / "ui" / "src" / "app"
        self.assertIn("pui-lib-button", (clone / "b" / "b.component.html").read_text(encoding="utf-8"))
        module = (clone / "b" / "b.module.ts").read_text(encoding="utf-8")
        self.assertIn("imports: [ButtonComponent]", module, "its module learns about the new component, or the app would break")
        self.assertIn(f"from '{indexer.latest()['library']}'", module)
        self.assertNotIn("pui-lib-", (clone / "home.html").read_text(encoding="utf-8"), "the next component is not touched yet")
        state = self.decide(run, all_remaining=True)
        self.assertEqual(state["status"], "completed", "approve-all took the remaining component without asking")
        self.assertEqual(state["steps"][HOME]["status"], "committed")
        self.assertIn("pui-lib-button", (app / "ui" / "src" / "app" / "home.html").read_text(encoding="utf-8"))
        self.assertIn("ButtonComponent", (app / "ui" / "src" / "app" / "b" / "b.module.ts").read_text(encoding="utf-8"))

    def test_stop_at_the_first_gate(self):
        run = self.start()
        self.assertEqual(self.decide(run, approved=False)["status"], "stopped")
        self.assertFalse((store.RUNS / run / "manifest.json").exists())


if __name__ == "__main__":
    unittest.main()
