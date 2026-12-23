"""The private library: a clear message without access, a token added later counts, and npm's peer flag loses nothing."""
import json
import os
import tempfile
import threading
import unittest
from pathlib import Path
from unittest import mock

from pod import guard, shell, store
from pod.agents import setup

E404 = "npm error code E404\nnpm error 404 Not Found - GET https://registry.npmjs.org/@solifi%2fplatform-ui-lib - Not found"
TOKEN = "glpat-" + "x1Y2" * 5
NPMRC = f"@solifi:registry=https://gitlab.example/npm/\n//gitlab.example/npm/:_authToken={TOKEN}\n"


def package(folder: Path, **content) -> None:
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "package.json").write_text(json.dumps(content), encoding="utf-8")


class Case(unittest.TestCase):
    def setUp(self):
        self.root = Path(tempfile.mkdtemp())
        home = self.root / "home"
        home.mkdir()
        env = {k: v for k, v in os.environ.items() if k not in ("POD_FAKE_BUILD", "POD_USE_BUNDLED_LIBRARY", "POD_LIBRARY_REGISTRY")}
        for patch in (mock.patch.dict(os.environ, env, clear=True), mock.patch.object(Path, "home", lambda: home),
                      mock.patch.object(store, "WORK", self.root / "work"), mock.patch.object(store, "RUNS", self.root / "runs")):
            patch.start()
            self.addCleanup(patch.stop)

    def working_copy(self, tracked: bool = False):
        yours, repo = self.root / "app", store.WORK / "r1"
        package(yours, name="app")
        package(repo, name="app")
        if tracked:
            (repo / ".npmrc").write_text("save-exact=true\n", encoding="utf-8")
        shell.git(repo, "init", "--quiet")
        shell.commit(repo, "baseline")
        store.write_json(store.RUNS / "r1" / "state.json", {"source": str(yours)})
        return yours, repo


class Access(Case):
    def test_without_access_the_page_says_to_configure_npmrc(self):
        with mock.patch.object(shell, "run", lambda *a, **k: (1, E404)):
            with self.assertRaises(setup.NoLibraryAccess) as raised:
                setup.check_library_access(self.root, "1.1.0")
        text = str(raised.exception)
        for part in (".npmrc", "PAT", "read_api", "@solifi:registry=https://", ":_authToken=YOUR_GITLAB_PAT", "Press Start"):
            self.assertIn(part, text)
        self.assertLess(len(text), 1500, "the page keeps the last 1500 characters of a step's message")

    def test_other_trouble_does_not_blame_the_token(self):
        for output in ("npm error code ENOTFOUND registry", "npm error code E404\nnpm error 404 left-padd is not in this registry"):
            with mock.patch.object(shell, "run", lambda *a, **k: (1, output)):
                setup.check_library_access(self.root, "1.1.0")  # nothing raised

    def test_a_token_added_after_the_failure_is_used_and_never_reaches_git(self):
        for tracked in (False, True):
            with self.subTest(tracked=tracked):
                self.root = Path(tempfile.mkdtemp())
                with mock.patch.object(store, "WORK", self.root / "work"), mock.patch.object(store, "RUNS", self.root / "runs"):
                    yours, repo = self.working_copy(tracked)
                    setup.use_your_npmrc(repo)
                    (yours / ".npmrc").write_text(NPMRC, encoding="utf-8")
                    setup.use_your_npmrc(repo)
                    self.assertIn(TOKEN, (repo / ".npmrc").read_text(encoding="utf-8"))
                    self.assertEqual(setup.library_registry(repo), "https://gitlab.example/npm/")
                    self.assertEqual(shell.diff(repo), "")
                    shell.discard(repo)
                    setup.use_your_npmrc(repo)
                    self.assertIn(TOKEN, (repo / ".npmrc").read_text(encoding="utf-8"), "still there after a step is undone")
                    self.assertIsNone(shell.commit(repo, "x"))

    def test_the_token_is_hidden_in_logs(self):
        self.assertNotIn(TOKEN, guard.redact(NPMRC)[0])
        self.assertNotIn("abcdef123456", guard.redact("//h/:_authToken=abcdef123456")[0])
        self.assertIn("YOUR_GITLAB_PAT", guard.redact("a:_authToken=YOUR_GITLAB_PAT")[0])


class Peers(Case):
    def test_required_peers_that_the_flag_leaves_out_are_added_in_the_apps_angular_version(self):
        app = self.root / "ng"
        modules = app / "node_modules"
        package(app, dependencies={"@angular/core": "^16.0.0", setup.LIBRARY: "1.1.0", "x": "1"})
        package(modules / "@angular" / "core", version="16.2.1")
        package(modules / setup.LIBRARY, peerDependencies={"@angular/core": "^20.0.0", "@angular/forms": "^20.0.0", "rxjs": "^7.4.0"})
        package(modules / "x", peerDependencies={"y": "1", "z": "2"}, peerDependenciesMeta={"y": {"optional": True}})
        package(modules / "z", version="2.0.0")
        self.assertEqual(setup.missing_peers(app), ["@angular/forms@16.2.1", "rxjs@^7.4.0"])


class StateFile(Case):
    def test_the_page_can_read_while_the_pod_writes(self):
        path, errors, stop = self.root / "state.json", [], threading.Event()
        store.write_json(path, {"n": 0})

        def read():
            while not stop.is_set():
                try:
                    store.read_json(path)["n"]
                except Exception as error:
                    errors.append(error)

        readers = [threading.Thread(target=read) for _ in range(4)]
        for thread in readers:
            thread.start()
        try:
            for n in range(300):
                store.write_json(path, {"n": n, "text": "x" * 20000})
        finally:
            stop.set()
            for thread in readers:
                thread.join()
        self.assertEqual(errors, [])
        self.assertEqual(list(self.root.glob("*.tmp")), [])


if __name__ == "__main__":
    unittest.main()
