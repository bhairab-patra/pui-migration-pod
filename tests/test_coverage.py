"""What is counted as migrated, and what a repeat run sends to the AI agent again. No AI and no npm needed."""
import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

os.environ.setdefault("POD_HOME", tempfile.mkdtemp(prefix="pod-test-home-"))  # never the real runs or ledger

from pod import coverage, indexer, store

TEMPLATE = """<form><mat-form-field><mat-label>Name</mat-label><input matInput></mat-form-field></form>
<mat-table><ng-container matColumnDef="a"><mat-header-cell *matHeaderCellDef>A</mat-header-cell>
<mat-cell *matCellDef="let r"><button type="button" role="switch">on</button></mat-cell></ng-container></mat-table>
<div mat-dialog-content><span class="spinner-border"></span></div><div mat-dialog-actions></div>
<pui-lib-button>Done</pui-lib-button>
"""


class Coverage(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.app = Path(temp.name) / "app"
        (self.app / "src").mkdir(parents=True)
        (self.app / "package.json").write_text('{"dependencies":{"@angular/core":"20.0.0"}}', encoding="utf-8")
        (self.app / "src" / "a.component.html").write_text(TEMPLATE, encoding="utf-8")
        (self.app / "src" / "a.component.ts").write_text("export class A {}", encoding="utf-8")
        (self.app / "src" / "note.service.ts").write_text(
            "export class N { private s = inject(MatSnackBar); }", encoding="utf-8")
        catalog = Path(__file__).resolve().parents[1] / "catalog"  # the real library, not another test's fixture
        for patch in (mock.patch.object(store, "ROOT", Path(temp.name) / "home"), mock.patch.object(store, "CATALOG", catalog)):
            patch.start()
            self.addCleanup(patch.stop)
        self.catalog = indexer.latest()

    def found(self):
        return sorted(c["element"] for c in coverage.candidates(self.app, self.catalog))

    def test_parts_move_with_their_parent_and_material_services_and_bootstrap_are_found(self):
        self.assertEqual(self.found(), ["class:spinner", "input:text", "mat-dialog", "mat-table", "service:snackbar", "switch"])

    def test_the_percent_is_read_from_the_code(self):
        snap = coverage.snapshot(self.app, str(self.app))
        self.assertEqual((snap["done"], snap["total"], snap["percent"]), (1, 7, 14))

    def test_a_reviewed_file_is_left_alone_until_it_changes(self):
        source, file = str(self.app), "src/a.component.html"
        kept = [{"file": file, "element": "mat-table", "reason": "custom cells"}]
        coverage.remember(source, self.app, [file], kept, self.catalog)
        self.assertEqual(coverage.reviewed(source, self.app)[file]["mat-table"], "custom cells")
        status = {f["file"]: f["status"] for f in coverage.snapshot(self.app, source)["files"]}
        self.assertEqual(status, {file: "kept", "src/note.service.ts": "todo"})
        with (self.app / file).open("a", encoding="utf-8") as handle:
            handle.write("<button type=\"button\">New</button>\n")
        self.assertEqual(coverage.reviewed(source, self.app), {}, "an edited file is looked at again")

    def test_an_answer_about_unchanged_files_is_not_bought_twice(self):
        calls = []

        def work():
            calls.append(1)
            return {"by": "AI agent"}

        for _ in range(2):
            coverage.cached(str(self.app), self.app, "@analysis", ["src/a.component.ts"], work)
        self.assertEqual(len(calls), 1)


if __name__ == "__main__":
    unittest.main()
