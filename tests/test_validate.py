"""The migration validation agent: what a component did before must still be possible after."""
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

PROJECT = Path(__file__).resolve().parent.parent
os.environ.setdefault("POD_HOME", tempfile.mkdtemp(prefix="pod-validate-"))
sys.path.insert(0, str(PROJECT))

from pod.agents import parity, probe, validate, verify  # noqa: E402

CATALOG = json.loads((PROJECT / "catalog" / "1.1.0.json").read_text(encoding="utf-8"))

TS = """import { Component } from '@angular/core';
@Component({ selector: 'app-u', templateUrl: './u.component.html' })
export class U {
  dataSource = new MatTableDataSource<any>([]);
  selection = new SelectionModel<any>(true, []);
  constructor(private svc: Service) {}
  edit(row: any) { this.svc.edit(row); }
  remove(rows: any[]) { this.svc.remove(rows); }
  applyFilter(event: Event) { this.dataSource.filter = (event.target as HTMLInputElement).value; }
}
"""
OLD = """<mat-form-field><input matInput (keyup)="applyFilter($event)" placeholder="Filter users"></mat-form-field>
<table mat-table [dataSource]="dataSource" matSort>
  <ng-container matColumnDef="name"><th mat-header-cell *matHeaderCellDef mat-sort-header>Name</th><td mat-cell *matCellDef="let r">{{r.name}}</td></ng-container>
  <tr mat-header-row *matHeaderRowDef="cols"></tr>
  <tr mat-row *matRowDef="let r; columns: cols" (click)="edit(r)"></tr>
  <tr mat-footer-row *matFooterRowDef="cols"></tr>
</table>
<mat-paginator [pageSizeOptions]="[5,10]"></mat-paginator>
<button (click)="remove(selection.selected)">Delete</button>
<form [formGroup]="form"><input formControlName="email" required></form>"""
PATH = "src/app/u/u.component"


def compare(new_html: str, new_ts: str = TS, old_html: str = OLD, old_ts: str = TS):
    before = {PATH + ".ts": old_ts, PATH + ".html": old_html}
    after = {PATH + ".ts": new_ts, PATH + ".html": new_html}
    return parity.compare(list(before), before.get, after.get, CATALOG)


def kinds(report, severity=None):
    return {f["kind"] for f in report["findings"] if severity in (None, f["severity"])}


class CapabilityMap(unittest.TestCase):
    def test_every_name_in_the_map_exists_in_the_library(self):
        # A name that is not in the indexed library would make the agent demand something that cannot be bound.
        self.assertEqual(parity.stale_entries(CATALOG), [])

    def test_a_stale_map_is_reported_not_trusted(self):
        broken = {"components": [c for c in CATALOG["components"] if "table" not in c["selector"]]}
        self.assertTrue(any(line.startswith("table.sort") for line in parity.stale_entries(broken)))


class StaticParity(unittest.TestCase):
    def test_a_table_that_lost_everything_fails(self):
        report = compare('<pui-lib-data-table [columns]="cols" [data]="rows"></pui-lib-data-table><button>Delete</button>',
                         "export class U { }")
        self.assertFalse(report["ok"])
        failed = kinds(report, "fail")
        self.assertIn("handler-lost", failed)          # edit(), remove(), applyFilter() are never called
        self.assertIn("capability-lost", failed)       # sorting and paging are not bound
        self.assertIn("capability-gap", failed)        # the footer row has no library equivalent
        self.assertIn("form-lost", failed)             # formControlName="email" is gone
        self.assertTrue(any("remove" in f["what"] for f in report["findings"] if f["kind"] == "handler-lost"))

    def test_a_faithful_table_passes_apart_from_what_the_library_cannot_do(self):
        report = compare('<pui-lib-data-table [columns]="cols" [data]="rows" [sortable]="true" [searchable]="true" [paginated]="true" '
                         '[selectable]="true" (selectionChange)="selection=$event" (rowClick)="edit($event)"></pui-lib-data-table>'
                         '<button (click)="remove(selection)">Delete</button><form [formGroup]="form"><pui-lib-input formControlName="email" required></pui-lib-input></form>',
                         TS + "// Name Filter users")
        fails = [f for f in report["findings"] if f["severity"] == "fail"]
        self.assertEqual([f["kind"] for f in fails], ["capability-gap"])  # only the footer row
        self.assertIn("footer", fails[0]["what"])
        self.assertTrue(any("sorting" in p for p in report["preserved"]))
        self.assertTrue(any("row selection" in p for p in report["preserved"]))

    def test_selection_without_the_output_is_lost(self):
        report = compare('<pui-lib-data-table [columns]="c" [data]="d" [selectable]="true" [sortable]="true" [paginated]="true" [searchable]="true"></pui-lib-data-table>'
                         '<button (click)="remove(selection.selected)">Delete</button>')
        selection = [f for f in report["findings"] if "selection" in f["what"]]
        self.assertTrue(selection, "SelectionModel was used; without (selectionChange) the selected rows are never updated")

    def test_an_element_that_stays_is_not_a_loss(self):
        report = compare(OLD.replace("Delete", "Remove all"))  # nothing converted
        self.assertTrue(report["ok"], report["findings"])

    def test_a_handler_the_library_does_itself_is_a_warning(self):
        report = compare('<pui-lib-data-table [columns]="c" [data]="d" [sortable]="true" [searchable]="true" [paginated]="true" [selectable]="true" '
                         '(selectionChange)="selection=$event" (rowClick)="edit($event)"></pui-lib-data-table><button (click)="remove(selection)">Delete</button>'
                         '<form [formGroup]="form"><pui-lib-input formControlName="email" required></pui-lib-input></form>')
        obsolete = [f for f in report["findings"] if f["kind"] == "handler-obsolete"]
        self.assertEqual([f["severity"] for f in obsolete], ["warn"])
        self.assertIn("applyFilter", obsolete[0]["what"])

    def test_a_validation_rule_dropped_is_a_failure(self):
        old = '<form [formGroup]="f"><input formControlName="age" required minlength="3"></form>'
        report = compare('<form [formGroup]="f"><pui-lib-input formControlName="age"></pui-lib-input></form>', TS, old)
        self.assertIn("validation-lost", kinds(report, "fail"))

    def test_a_link_and_a_two_way_binding(self):
        old = '<a routerLink="/orders">Orders</a><input [(ngModel)]="query">'
        report = compare('<span>Orders</span><pui-lib-input></pui-lib-input>', TS, old)
        self.assertIn("link-lost", kinds(report, "fail"))
        self.assertIn("binding-lost", kinds(report, "fail"))

    def test_a_component_the_dead_code_step_removed_is_not_a_loss(self):
        before = {PATH + ".ts": TS, PATH + ".html": OLD}
        report = parity.compare(list(before), before.get, {}.get, CATALOG)
        self.assertTrue(report["ok"], report["findings"])
        self.assertEqual(report["units"], 0)

    def test_icon_glyph_names_are_not_visible_text(self):
        old = '<button mat-icon-button><mat-icon>delete_forever</mat-icon></button>'
        report = compare('<pui-lib-icon-button icon="trash"></pui-lib-icon-button>', TS, old)
        self.assertNotIn("text-lost", kinds(report))

    def test_dialog_result_must_reach_the_caller(self):
        ts = "export class C { constructor(private dialog: MatDialog) {} ask() { this.dialog.open(D).afterClosed().subscribe(r => this.done(r)); } done(r) {} }"
        old = '<mat-dialog-content>Sure?</mat-dialog-content><mat-dialog-actions><button [mat-dialog-close]="true">Yes</button></mat-dialog-actions>'
        lost = compare('<pui-lib-confirm-dialog [open]="open" message="Sure?"></pui-lib-confirm-dialog>', ts, old, ts)
        self.assertIn("capability-lost", kinds(lost))
        kept = compare('<pui-lib-confirm-dialog [open]="open" message="Sure?" (confirmed)="done(true)"></pui-lib-confirm-dialog>', ts, old, ts)
        self.assertNotIn("capability-lost", kinds(kept, "fail"))

    def test_inline_template_in_the_typescript(self):
        ts = "@Component({template: `<button (click)=\"save()\">Save</button>`}) export class A { save() {} }"
        after = "@Component({template: `<pui-lib-button>Save</pui-lib-button>`}) export class A { save() {} }"
        report = parity.compare(["a.ts"], {"a.ts": ts}.get, {"a.ts": after}.get, CATALOG)
        self.assertIn("handler-lost", kinds(report, "fail"))


class Contract(unittest.TestCase):
    def test_contract_names_methods_and_gaps_for_the_ai_agent(self):
        with tempfile.TemporaryDirectory() as folder:
            app = Path(folder)
            (app / "src/app/u").mkdir(parents=True)
            (app / (PATH + ".ts")).write_text(TS, encoding="utf-8")
            (app / (PATH + ".html")).write_text(OLD, encoding="utf-8")
            text = parity.contract(app, [PATH + ".ts"], CATALOG)
        self.assertIn("edit", text)
        self.assertIn("footer", text)
        self.assertIn("do NOT convert", text)
        self.assertIn("pui-lib-data-table", text)


class RuntimeProbe(unittest.TestCase):
    TABLE = {"rows": 5, "columns": 3, "sort": True, "filter": True, "page": True, "select": True,
             "hasSort": True, "hasSearch": True, "hasPager": True, "hasSelect": True}
    PAGE = {"fields": 2, "buttons": ["Save", "Delete"], "links": ["Home"], "tabs": 0, "checks": 0, "selects": 0}

    def test_behaviour_that_worked_and_stopped_is_a_failure(self):
        before = {**self.PAGE, "tables": [self.TABLE]}
        after = {**self.PAGE, "tables": [{**self.TABLE, "sort": False, "filter": None, "hasSearch": False}]}
        findings, proved, _ = probe.compare("/users", before, after)
        failed = {f["kind"] for f in findings if f["severity"] == "fail"}
        self.assertEqual(failed, {"sort-broken", "filter-broken"})
        self.assertTrue(any("paging" in p or "next-page" in p for p in proved))

    def test_rows_that_vanish_fail_and_a_different_page_size_warns(self):
        before = {**self.PAGE, "tables": [self.TABLE]}
        gone = probe.compare("/u", before, {**self.PAGE, "tables": [{**self.TABLE, "rows": 0}]})[0]
        self.assertEqual([(f["kind"], f["severity"]) for f in gone if f["kind"] == "rows-lost"], [("rows-lost", "fail")])
        fewer = probe.compare("/u", before, {**self.PAGE, "tables": [{**self.TABLE, "rows": 3}]})[0]
        self.assertEqual([(f["kind"], f["severity"]) for f in fewer if f["kind"] == "rows-changed"], [("rows-changed", "warn")])

    def test_an_empty_table_is_reported_as_not_tried_never_as_proved(self):
        empty = {**self.TABLE, "rows": 0, "sort": None, "filter": None, "page": None, "select": None}
        findings, proved, unverified = probe.compare("/u", {**self.PAGE, "tables": [empty]}, {**self.PAGE, "tables": [empty]})
        self.assertEqual(findings, [])
        self.assertEqual(proved, [])
        self.assertTrue(unverified and "pod-validation.json" in unverified[0])

    def test_lost_buttons_and_fields_are_warnings_not_failures(self):
        after = {**self.PAGE, "fields": 1, "buttons": ["Save"], "tables": []}
        findings = probe.compare("/u", {**self.PAGE, "tables": []}, after)[0]
        self.assertEqual({f["severity"] for f in findings}, {"warn"})
        self.assertEqual({f["kind"] for f in findings}, {"fields-fewer", "buttons-lost"})

    def test_icon_only_names_do_not_count(self):
        self.assertEqual(probe._missing(["x", "Save", "Save"], ["Save"]), ["Save"])


class VerifyHelpers(unittest.TestCase):
    def test_routes_find_nested_and_module_routes_but_not_parameters(self):
        text = "const routes: Routes = [{path:'', component:A},{path:'users', children:[{path:'list', component:L},{path:':id', component:D}]},{path:'**', redirectTo:''}]"
        self.assertEqual(sorted(verify._paths(text)), ["", "users", "users/list"])

    def test_problems_text_carries_the_lost_behaviour_for_the_repair(self):
        result = {"buildError": "", "newConsoleErrors": [],
                  "parity": {"findings": [{"source": "static", "unit": "a.ts", "severity": "fail", "kind": "handler-lost",
                                           "what": "save() lost", "fix": "call it"},
                                          {"source": "static", "unit": "a.ts", "severity": "warn", "kind": "text-lost", "what": "x", "fix": ""}]}}
        text = verify.problems(result)
        self.assertIn("save() lost", text)
        self.assertNotIn("text-lost", text)


class Restore(unittest.TestCase):
    def test_a_component_with_lost_behaviour_is_put_back_exactly_as_it_was(self):
        with tempfile.TemporaryDirectory() as folder:
            repo = Path(folder)
            run = lambda *a: subprocess.run(["git", "-C", folder, "-c", "user.name=t", "-c", "user.email=t@t", *a], check=True, capture_output=True)
            run("init", "-q")
            (repo / "src/app/u").mkdir(parents=True)
            (repo / (PATH + ".ts")).write_text(TS, encoding="utf-8")
            (repo / (PATH + ".html")).write_text(OLD, encoding="utf-8")
            (repo / "src/app/other.ts").write_text("export const a = 1;", encoding="utf-8")
            run("add", "-A")
            run("commit", "-qm", "before")
            (repo / (PATH + ".html")).write_text("<pui-lib-data-table></pui-lib-data-table>", encoding="utf-8")
            (repo / (PATH + ".ts")).write_text("export class U {}", encoding="utf-8")
            (repo / "src/app/other.ts").write_text("export const a = 2;", encoding="utf-8")
            result = validate.attach({"ok": True, "buildError": "", "newConsoleErrors": [], "pages": []}, repo, CATALOG)
            self.assertFalse(result["ok"])
            self.assertEqual(validate.failing_units(result), [PATH + ".ts"])
            put_back = validate.restore(repo, result)
            self.assertEqual(put_back, [PATH + ".html", PATH + ".ts"])
            self.assertEqual((repo / (PATH + ".html")).read_text(encoding="utf-8"), OLD)
            self.assertEqual((repo / "src/app/other.ts").read_text(encoding="utf-8"), "export const a = 2;")  # unrelated work stays
            again = validate.attach({"ok": True, "buildError": "", "newConsoleErrors": [], "pages": []}, repo, CATALOG)
            self.assertTrue(again["ok"], again["parity"]["findings"])

    def test_the_agent_does_not_judge_a_step_whose_build_failed(self):
        result = {"ok": False, "buildError": "boom", "newConsoleErrors": [], "pages": []}
        self.assertEqual(validate.attach(result, Path("."), CATALOG), {"ok": False, "buildError": "boom", "newConsoleErrors": [], "pages": []})


if __name__ == "__main__":
    unittest.main()
