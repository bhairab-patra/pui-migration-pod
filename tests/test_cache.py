import json
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from pod import cache


def app(text='{"name":"a"}') -> Path:
    d = Path(tempfile.mkdtemp())
    (d / "package.json").write_text(text, encoding="utf-8")
    (d / "package-lock.json").write_text("{}", encoding="utf-8")
    (d / "src").mkdir()
    (d / "src" / "a.ts").write_text("export const a = 1;\n", encoding="utf-8")
    return d


class Repeat(unittest.TestCase):
    def setUp(self):
        patcher = mock.patch.object(cache, "CACHE", Path(tempfile.mkdtemp()))
        patcher.start()
        self.addCleanup(patcher.stop)

    def test_a_finished_runs_packages_are_moved_in_for_the_same_package_files_only(self):
        from pod import store
        home = Path(tempfile.mkdtemp())
        runs, work = home / "runs", home / "work"
        old = work / "run-old"
        old.mkdir(parents=True)
        (runs / "run-old").mkdir(parents=True)
        (runs / "run-old" / "state.json").write_text('{"status": "completed"}', encoding="utf-8")
        for name in ("package.json", "package-lock.json"):
            (old / name).write_text(f"{name}-same", encoding="utf-8")
        (old / "node_modules" / "left-pad").mkdir(parents=True)
        (old / "node_modules" / "left-pad" / "index.js").write_text("x", encoding="utf-8")
        with mock.patch.object(store, "RUNS", runs), mock.patch.object(store, "WORK", work):
            self.assertFalse(cache.installed(old))
            cache.stamp(old)
            self.assertTrue(cache.installed(old), "a resumed run does not install again")
            different = app('{"name":"other"}')
            self.assertFalse(cache.restore_packages(different), "other package files mean a real install")
            self.assertTrue((old / "node_modules").is_dir())
            same = app()
            (same / "package.json").write_text("package.json-same", encoding="utf-8")
            (same / "package-lock.json").write_text("package-lock.json-same", encoding="utf-8")
            (runs / "run-old" / "state.json").write_text('{"status": "waiting"}', encoding="utf-8")
            self.assertFalse(cache.restore_packages(same), "a run that is still going keeps its packages")
            (runs / "run-old" / "state.json").write_text('{"status": "completed"}', encoding="utf-8")
            self.assertTrue(cache.restore_packages(same))
            self.assertTrue((same / "node_modules" / "left-pad" / "index.js").is_file())
            self.assertFalse((old / "node_modules").exists(), "moved, not copied")
            self.assertTrue(cache.installed(same))
            (same / "package.json").write_text('{"name":"b"}', encoding="utf-8")
            self.assertFalse(cache.installed(same), "and a changed package.json is noticed")

    def test_the_baseline_is_reused_only_for_unchanged_code(self):
        first, run1 = app(), Path(tempfile.mkdtemp())
        (run1 / "shots" / "baseline").mkdir(parents=True)
        (run1 / "shots" / "baseline" / "home.png").write_bytes(b"png")
        result = {"label": "baseline", "ok": True, "pages": [{"route": "/", "image": "home.png"}]}
        cache.save_baseline(first, run1, result)
        second, run2 = app(), Path(tempfile.mkdtemp())
        self.assertEqual(cache.restore_baseline(second, run2), result)
        self.assertTrue((run2 / "shots" / "baseline" / "home.png").is_file())
        (second / "src" / "a.ts").write_text("export const a = 2;\n", encoding="utf-8")
        self.assertIsNone(cache.restore_baseline(second, Path(tempfile.mkdtemp())), "a changed file is built and captured again")

    def test_the_audit_is_asked_once_a_day_per_lock_file(self):
        d, calls = app(), []

        def make():
            calls.append(1)
            return {"status": "completed", "findings": []}
        cache.audit_cached(d / "package-lock.json", make)
        cache.audit_cached(d / "package-lock.json", make)
        self.assertEqual(len(calls), 1)
        (d / "package-lock.json").write_text('{"x":1}', encoding="utf-8")
        cache.audit_cached(d / "package-lock.json", make)
        self.assertEqual(len(calls), 2)


if __name__ == "__main__":
    unittest.main()
