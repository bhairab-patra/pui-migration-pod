"""End-to-end runs of the real graph and agents. Only npm and `ng build` are faked."""
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

PROJECT = Path(__file__).resolve().parent.parent
FIXTURES = PROJECT / "tests" / "fixtures"
HOME = Path(tempfile.mkdtemp(prefix="pod-test-"))
os.environ.update(POD_HOME=str(HOME), POD_FAKE_BUILD="1")
sys.path.insert(0, str(PROJECT))

from langgraph.types import Command  # noqa: E402

from pod import indexer, runner, store  # noqa: E402


def tearDownModule():
    shutil.rmtree(HOME, ignore_errors=True)


class Pipeline(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        indexer.index(str(FIXTURES / "library"), force=True)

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

    def decide(self, run, approved=True, selection=None):
        runner.drive(run, Command(resume={"approved": approved, "selection": selection, "by": "test"}))
        return store.read_json(store.RUNS / run / "state.json")

    def template(self, run):
        return (store.WORK / run / "ui" / "src" / "app" / "home.html").read_text(encoding="utf-8")

    def log(self, run):
        return subprocess.run(["git", "-C", str(store.WORK / run), "log", "--format=%s"],
                              capture_output=True, text=True).stdout.splitlines()

    def test_full_run_with_approvals(self):
        run = self.start()
        state = store.read_json(store.RUNS / run / "state.json")
        self.assertEqual(state["gate"]["kind"], "confirm_stack")
        state = self.decide(run)
        self.assertEqual(state["gate"]["kind"], "plan")
        self.assertEqual([o["type"] for o in state["gate"]["options"]], ["button", "input", "textarea"])
        state = self.decide(run, selection=["button", "input", "textarea"])
        self.assertEqual(state["gate"]["step"], "library")
        for step in ("migrate-button", "migrate-input", "migrate-textarea"):
            state = self.decide(run)
            self.assertEqual(state["gate"]["step"], step)
        state = self.decide(run)
        self.assertEqual(state["status"], "completed")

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
        self.assertEqual(len(self.log(run)) - len(self.log_base()), 4)
        self.assertTrue((store.RUNS / run / "migration.patch").read_text(encoding="utf-8").strip())
        live = (store.RUNS / run / "logs" / "live.log").read_text(encoding="utf-8")
        self.assertIn("=== library ===", live)
        mine = self.source / "ui" / "src" / "app" / "home.html"
        self.assertIn("<pui-lib-textarea", mine.read_text(encoding="utf-8"), "approved changes land in your own folder")
        self.assertEqual(state["local"]["conflicts"], [])
        self.assertTrue((self.source / "ui" / "library.txt").exists())
        self.assertIn("<button", (FIXTURES / "app" / "ui" / "src" / "app" / "home.html").read_text(encoding="utf-8"))

        runner.rollback(run, "migrate-textarea")
        runner._active[run].join()
        self.assertIn("<textarea", self.template(run))
        self.assertIn("<pui-lib-input", self.template(run))
        self.assertIn("<textarea", mine.read_text(encoding="utf-8"), "a rolled back step leaves your folder too")
        self.assertIn("<pui-lib-input", mine.read_text(encoding="utf-8"))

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
        state = self.decide(run, approved=False)  # buttons
        self.assertEqual(state["steps"]["migrate-button"]["status"], "rejected")
        self.assertEqual(state["gate"]["step"], "migrate-textarea")
        self.assertNotIn("pui-lib-button", self.template(run))

    def test_failed_check_rolls_the_step_back(self):
        app = self.copy_of_app()
        # The fake build fails as soon as a library button appears next to this marker.
        from pod import graph
        real = graph.verify.run

        def failing(clone, run_dir, label, baseline=None):
            result = real(clone, run_dir, label, baseline)
            if label == "migrate-button":
                result.update(ok=False, buildError="boom")
            return result

        graph.verify.run = failing
        try:
            run = self.start(app)
            self.decide(run)
            self.decide(run, selection=["button"])
            state = self.decide(run)
            self.assertEqual(state["gate"]["kind"], "failed")
            self.assertEqual(state["steps"]["migrate-button"]["status"], "rolled_back")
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
        self.assertNotIn("migrate-button", state["steps"])
        runner.drive(run, None)  # retry
        state = store.read_json(store.RUNS / run / "state.json")
        self.assertEqual(state["gate"]["step"], "library")

    def test_stop_at_the_first_gate(self):
        run = self.start()
        self.assertEqual(self.decide(run, approved=False)["status"], "stopped")
        self.assertFalse((store.RUNS / run / "manifest.json").exists())


if __name__ == "__main__":
    unittest.main()
