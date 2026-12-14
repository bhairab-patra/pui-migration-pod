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

    def test_material_and_bootstrap_selectors_are_found_and_the_rest_is_listed(self):
        (self.app / "src" / "a.component.html").write_text("""
<a mat-raised-button href="#">go</a><button mat-icon-button>x</button>
<mat-form-field><input matInput [matDatepicker]="d"><mat-datepicker-toggle></mat-datepicker-toggle><mat-datepicker #d></mat-datepicker></mat-form-field>
<mat-select></mat-select><mat-checkbox></mat-checkbox><mat-radio-group></mat-radio-group><mat-slide-toggle></mat-slide-toggle>
<mat-autocomplete></mat-autocomplete><mat-chip-row></mat-chip-row><mat-card></mat-card><mat-tab-group></mat-tab-group>
<nav mat-tab-nav-bar></nav><mat-expansion-panel></mat-expansion-panel><mat-paginator></mat-paginator><mat-menu></mat-menu>
<mat-list></mat-list><mat-toolbar></mat-toolbar><mat-sidenav></mat-sidenav><mat-progress-bar></mat-progress-bar><mat-spinner></mat-spinner>
<mat-icon matBadge="1" matTooltip="t">home</mat-icon><table mat-table></table>
<mat-slider></mat-slider><mat-stepper></mat-stepper>
<nav class="navbar"></nav><ul class="nav nav-pills"></ul><div class="card"><div class="card-body"></div></div>
<div class="modal"><div class="modal-body"></div></div><span class="badge"></span><div class="alert alert-info"></div>
<div class="dropdown"></div><ul class="pagination"></ul><ol class="breadcrumb"></ol><div class="accordion"></div>
<div class="list-group"></div><div class="toast"></div><div class="offcanvas"></div><div class="progress"></div>
<p class="placeholder-glow"></p><button class="btn" data-bs-toggle="tooltip">b</button><span data-bs-toggle="popover">p</span>
<select class="form-select"></select><input class="form-check-input" type="checkbox">
""", encoding="utf-8")
        (self.app / "src" / "note.service.ts").write_text(
            "export class N { constructor(private t: ToastrService, private b: MatBottomSheet) {} }", encoding="utf-8")
        expected = {"a:button", "button", "input:date", "mat-datepicker", "mat-select", "mat-checkbox", "mat-radio-group",
                    "mat-slide-toggle", "mat-autocomplete", "mat-chip-row", "mat-card", "mat-tab-group", "mat-tab-nav-bar",
                    "mat-expansion-panel", "mat-paginator", "mat-menu", "mat-list", "mat-toolbar", "mat-sidenav",
                    "mat-progress-bar", "mat-spinner", "mat-icon", "matBadge", "matTooltip", "table", "header", "class:tabs",
                    "class:card", "class:modal", "class:badge", "class:dropdown", "class:pagination", "class:breadcrumb",
                    "class:accordion", "class:list-group", "class:toast", "class:offcanvas", "class:progress",
                    "class:skeleton", "class:tooltip", "class:popover", "select", "input:checkbox", "service:snackbar",
                    "service:bottomsheet"}
        self.assertEqual(set(self.found()), expected)
        listed = {u["element"] for u in coverage.snapshot(self.app, str(self.app))["unsupported"]}
        self.assertEqual(listed, {"mat-slider", "mat-stepper", "class:alert"})
        self.assertEqual(self.found().count("class:modal"), 1, "a dialog is counted once")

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
