"""`python -m pod model-check [--model NAME]`: does this AI model migrate as well as the one you use now?

The model gets four small components (a form, tiles built by hand, a table, a table that must stay as it is) with exactly
the prompts of a real migration. The answers are judged by the same free checks: every edit fits its file, no invented
library element or input, the old elements are gone, and no behaviour is lost. Nothing is built, and your apps are not
touched. Results are kept in cache/model-checks.json, so two models can be compared. Exit code 1 when a case fails.
It makes 4 to 8 real calls, so it asks first.
"""
import os
import re
import secrets
import shutil
import tempfile
import time
from pathlib import Path

from . import coverage, indexer, shell, store
from .agents import llm, parity, trace

HISTORY = store.ROOT / "cache" / "model-checks.json"

_HEAD = "import { Component } from '@angular/core';\n"
CASES = {
    "form": ("Form with validation", {
        "ts": _HEAD + """import { FormBuilder, ReactiveFormsModule, Validators } from '@angular/forms';

@Component({ selector: 'app-form', imports: [ReactiveFormsModule], templateUrl: './form.html' })
export class FormPage {
  form = this.fb.group({ name: ['', Validators.required], email: ['', Validators.email], role: ['user'] });
  constructor(private fb: FormBuilder) {}
  save() { console.log(this.form.value); }
  clearAll() { this.form.reset(); }
}
""", "html": """<form [formGroup]="form" (ngSubmit)="save()">
  <label for="name">Name</label>
  <input id="name" type="text" formControlName="name" placeholder="Full name">
  <label for="email">Email</label>
  <input id="email" type="email" formControlName="email">
  <select formControlName="role"><option value="user">User</option><option value="admin">Admin</option></select>
  <button type="submit" [disabled]="form.invalid">Save</button>
  <button type="button" (click)="clearAll()">Reset</button>
</form>
"""}, True),
    "tiles": ("Tiles built by hand", {
        "ts": _HEAD + """import { RouterLink } from '@angular/router';

@Component({ selector: 'app-tiles', imports: [RouterLink], templateUrl: './tiles.html', styles: `
  .tile { border: 1px solid #ddd; border-radius: 8px; padding: 16px; box-shadow: 0 1px 2px #0002; background: #fff; cursor: pointer }
` })
export class TilesPage {
  tiles = [{ id: 1, title: 'Orders', text: 'All orders' }, { id: 2, title: 'Users', text: 'All users' }];
  open(id: number) { console.log(id); }
}
""", "html": """<section>
  @for (t of tiles; track t.id) {
    <div class="tile" (click)="open(t.id)"><h3>{{ t.title }}</h3><p>{{ t.text }}</p></div>
  }
</section>
"""}, False),
    "table": ("Table with sorting and an action", {
        "ts": _HEAD + """import { MatTableModule } from '@angular/material/table';
import { MatSortModule } from '@angular/material/sort';

@Component({ selector: 'app-table', imports: [MatTableModule, MatSortModule], templateUrl: './table.html' })
export class TablePage {
  columns = ['name', 'city', 'actions'];
  rows = [{ name: 'Ann', city: 'Oslo' }, { name: 'Bo', city: 'Rome' }];
  edit(row: { name: string; city: string }) { console.log(row); }
}
""", "html": """<table mat-table [dataSource]="rows" matSort>
  <ng-container matColumnDef="name"><th mat-header-cell *matHeaderCellDef mat-sort-header>Name</th><td mat-cell *matCellDef="let r">{{ r.name }}</td></ng-container>
  <ng-container matColumnDef="city"><th mat-header-cell *matHeaderCellDef mat-sort-header>City</th><td mat-cell *matCellDef="let r">{{ r.city }}</td></ng-container>
  <ng-container matColumnDef="actions"><th mat-header-cell *matHeaderCellDef>Actions</th><td mat-cell *matCellDef="let r"><button (click)="edit(r)">Edit</button></td></ng-container>
  <tr mat-header-row *matHeaderRowDef="columns"></tr>
  <tr mat-row *matRowDef="let row; columns: columns"></tr>
</table>
"""}, True),
    "keep": ("Table that must stay (totals row)", {
        "ts": _HEAD + """import { MatTableModule } from '@angular/material/table';

@Component({ selector: 'app-keep', imports: [MatTableModule], templateUrl: './keep.html' })
export class KeepPage {
  columns = ['item', 'cost'];
  rows = [{ item: 'Pen', cost: 2 }, { item: 'Book', cost: 9 }];
  total() { return this.rows.reduce((sum, r) => sum + r.cost, 0); }
}
""", "html": """<table mat-table [dataSource]="rows">
  <ng-container matColumnDef="item"><th mat-header-cell *matHeaderCellDef>Item</th><td mat-cell *matCellDef="let r">{{ r.item }}</td><td mat-footer-cell *matFooterCellDef>Total</td></ng-container>
  <ng-container matColumnDef="cost"><th mat-header-cell *matHeaderCellDef>Cost</th><td mat-cell *matCellDef="let r">{{ r.cost }}</td><td mat-footer-cell *matFooterCellDef>{{ total() }}</td></ng-container>
  <tr mat-header-row *matHeaderRowDef="columns"></tr>
  <tr mat-row *matRowDef="let row; columns: columns"></tr>
  <tr mat-footer-row *matFooterRowDef="columns"></tr>
</table>
"""}, False),
}
# What a template may bind on a library element besides the component's own inputs and outputs.
_ANGULAR = re.compile(r"^(?:class|style|id|slot|ng[A-Z]\w*|form\w*|routerLink\w*|queryParams\w*|fragment|attr\.|class\.|style\.|aria-|data-|#|@)"
                      r"|^(?:click|dblclick|keydown|keyup|focus|blur|mouse\w+|change|input|submit)(?:\.|$)")


def unknown_bindings(html: str, catalog: dict) -> list[str]:
    """[inputs] and (outputs) on library elements that the component does not have."""
    known, bad = parity.library_names(catalog), set()
    for tag, attributes in re.findall(r"<(pui-lib-[a-z0-9-]+)((?:\s+[^\s=>/]+(?:=(?:\"[^\"]*\"|'[^']*'))?)*)", html):
        have = known.get(tag)
        for name in re.findall(r"(?:^|\s)([\[(]+[^\s=\])]+)", re.sub(r"=(?:\"[^\"]*\"|'[^']*')", "", attributes)):
            plain = name.strip("[(")
            if have and plain not in have["inputs"] | have["outputs"] and not _ANGULAR.match(plain):
                bad.add(f"{plain} on <{tag}>")
    return sorted(bad)


def judge(app: Path, before: dict[str, str], must_go: list[str], stays: bool, catalog: dict) -> list[str]:
    """Everything wrong with an answer, by the free checks of a real migration. Empty: a good answer."""
    now = {p: (app / p).read_text(encoding="utf-8") for p in before}
    if stays:
        return [] if "<table mat-table" in now[next(p for p in now if p.endswith(".html"))] else ["the table was converted, but it has a totals row the library cannot show"]
    problems = [f"<{n}> is not in the library" for n in llm.invented(app, list(now), catalog)]
    problems += [f"no such input or output: {b}" for text in now.values() for b in unknown_bindings(text, catalog)]
    found = parity.compare(list(now), before.get, now.get, catalog)
    problems += [f"lost: {f['what']}" for f in found["findings"] if f["severity"] == "fail"]
    left = {i["element"] for i in coverage.candidates(app, catalog)}
    problems += [f"{e} was not converted" for e in must_go if e in left]
    if now == before and must_go:
        problems.append("nothing was changed")
    return problems


def run(model: str | None = None) -> dict:
    """Give the model the four components, one after the other. Returns {model, prompts, cases, tokens, seconds, ...}."""
    if model:
        for name in ("POD_MODEL", "ANTHROPIC_MODEL", "POD_MODEL_LIGHT"):  # every task goes to the model that is tried
            os.environ[name] = model
    catalog, run_id = indexer.latest(), f"model-check-{secrets.token_hex(3)}"
    control = shell.Control()
    control.run_id = run_id
    control.live = store.RUNS / run_id / "live.log"
    control.live.parent.mkdir(parents=True, exist_ok=True)
    token, cases, started = shell.CURRENT.set(control), [], time.time()
    try:
        for key, (title, files, strict) in CASES.items():
            app = Path(tempfile.mkdtemp(prefix="pod-model-check-"))
            try:
                before = {f"src/app/{key}.{kind}": text for kind, text in files.items()}
                for path, text in before.items():
                    (app / path).parent.mkdir(parents=True, exist_ok=True)
                    (app / path).write_text(text, encoding="utf-8", newline="\n")
                items = coverage.candidates(app, catalog)
                trace.STEP.set(key)
                clock = time.time()
                try:
                    llm.migrate_component(app, list(before), items, catalog)
                    problems = judge(app, before, sorted({i["element"] for i in items}) if strict else [], key == "keep", catalog)
                except Exception as error:
                    problems = [str(error)[:400]]
                trace.verdict(run_id, key, not problems, "; ".join(problems))
                cases.append({"case": title, "ok": not problems, "problems": problems, "seconds": round(time.time() - clock, 1)})
            finally:
                shutil.rmtree(app, ignore_errors=True)
    finally:
        shell.CURRENT.reset(token)
        trace.STEP.set(None)
    rows = trace.summary(run_id)["models"]
    result = {"model": llm.model(), "provider": llm.provider(), "prompts": llm.PROMPTS, "at": store.now(), "run": run_id, "cases": cases,
              "passed": sum(c["ok"] for c in cases), "calls": sum(r["calls"] for r in rows), "input": sum(r["input"] for r in rows),
              "output": sum(r["output"] for r in rows), "seconds": round(time.time() - started, 1),
              "cost": None if any(r["cost"] is None for r in rows) else round(sum(r["cost"] for r in rows), 4)}
    store.write_json(HISTORY, [*(store.read_json(HISTORY) or []), result][-50:])
    return result


def main(model: str | None = None, yes: bool = False) -> int:
    if not indexer.latest():
        print("Index the UI library first: python -m pod index <library>")
        return 2
    ready, why = llm.available()
    if not ready:
        print(f"The AI agent is not ready: {why}")
        return 2
    print(f"Model to try: {model or llm.model()} ({llm.provider()}). This makes 4 to 8 small real calls, which are billed to your account.")
    if not yes and input("Go on? [y/N] ").strip().lower() not in ("y", "yes"):
        return 2
    result = run(model)
    for case in result["cases"]:
        print(f"  {'pass' if case['ok'] else 'FAIL'}  {case['case']} ({case['seconds']} s)" + "".join(f"\n        - {p}" for p in case["problems"]))
    latest = {}
    for r in store.read_json(HISTORY) or []:
        latest[(r["provider"], r["model"])] = r
    print("\nLast result of every model tried:")
    for r in latest.values():
        print(f"  {r['passed']}/{len(r['cases'])} passed  {r['calls']} calls  {r['input']:>7,} in  {r['output']:>7,} out  {r['seconds']:>6} s"
              + (f"  ${r['cost']:.3f}" if r["cost"] is not None else "") + f"  {r['model']}")
    print(f"\nEvery prompt and answer: {store.RUNS / result['run'] / 'ai'}")
    return 0 if result["passed"] == len(result["cases"]) else 1
