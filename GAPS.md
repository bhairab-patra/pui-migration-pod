# Platform UI Pod: gaps and real risks

Found by reading the pipeline (`graph.py`, `runner.py`, `agents/verify.py`, `agents/llm.py`, `tools/migrate.mjs`), not by guessing.
**Status** says what this change did about each one.

## The core gap: a step passed on "it builds and looks similar"

`verify.run()` accepted a step when the app built, no page turned blank and no new console error appeared. The screenshot
difference (`changedPercent`) was shown but never decided anything. The README said so: *"Unit and end-to-end tests are not run."*

The effect, with the example that started this work: a `mat-table` has sorting (`matSort`), paging (`mat-paginator`), filtering
(`MatTableDataSource.filter`), selection (`SelectionModel`), expandable rows, a footer row, sticky columns, drag and drop. The
library tables carry some of these and not others. A conversion that drops one still builds, still renders a table and still
passes. Nobody finds out until a user does.

| # | Gap | Where | Status |
|---|---|---|---|
| 1 | Behaviour is not compared before and after, only build + blank page + console errors | `agents/verify.py:run` | **Fixed**: validation agent (static + runtime parity, repair, put-back) |
| 2 | An element with a feature the library cannot do is converted anyway (footer row, frozen columns, drag and drop, `compareWith`, `filterPredicate`, stepper, tree, slider, removable chips) | `agents/llm.py` rules | **Fixed**: `catalog/capability-map.json` lists them; the AI is told not to convert them, and a step that does is put back |
| 3 | Event handlers silently orphaned: the old `(click)="edit(row)"` is no longer called by anything | codemod and AI answers | **Fixed**: every handler called by the old template must still be reachable |
| 4 | Dropped form bindings, validation rules (`required`, `minlength`, `Validators.*`), links, two-way models | codemod and AI answers | **Fixed** (static parity) |
| 5 | Dialog results (`afterClosed`, `MAT_DIALOG_DATA`, `disableClose`) not carried to the caller | `agents/llm.py` dialogs | **Fixed**: checked against the library dialog's outputs |
| 6 | Screenshot routes came only from `*.routes.ts`: apps with `app-routing.module.ts`, nested `children`, or any route file were mostly checked on `/` only | `verify.routes` | **Fixed**: all routing files, children joined to parents, plus routes in `pod-validation.json` |
| 7 | Pages behind a login guard or an API screenshot as the login page / empty. Before and after look "the same" because both are empty | `verify._screens` (all requests aborted) | **Fixed**: `pod-validation.json` gives API answers (fixtures) and sign-in state. Without it the agent says *"not tried"* instead of "passed" |
| 8 | Screenshots flaky: animations and a fixed 1 s wait | `verify._screens` | **Fixed**: animations off before the shot |
| 9 | The AI agent is only told what to convert, never what must survive | `llm.COMPONENT_RULES` | **Fixed**: a *behaviour contract* per component is sent with the request |
| 10 | The app's own unit/e2e tests (`ng test`, Playwright, Cypress, `By.css('mat-table')`, `MatTableHarness`) are never run and are not updated; they break silently | not handled | **Open**. Next step: run `ng test --watch=false` on baseline and after each step; compare pass counts |
| 11 | Build is `ng build --configuration development`: no production AOT, budgets, strict-template or lint check | `verify._build` | **Open**. A production build is slower; make it a final check in `_finish` |
| 12 | `catalog/native-map.json` has `"reviewed": false` and `catalog.md` says the mapping is *not yet reviewed by a human* | catalog | **Open** (needs a person). The agent only checks that the map is consistent with the indexed library |
| 13 | React and plain HTML apps have no template comparison, only page checks. Events are in JSX/`onclick`, which the Angular compiler cannot read | `graph._change` | **Open**. Runtime probes do cover these |
| 14 | Lazy-loaded route children (`loadChildren`) get no prefix, and parameter routes (`/users/:id`) are skipped | `verify._paths` | **Open**. Name them in `pod-validation.json` → `routes` |
| 15 | Clicks that change data (save, delete, submit) are never made, and forms are never submitted | by design | **Open, accepted**. Try these by hand |
| 16 | A table conversion is *allowed* to change behaviour (toggle → badge + action, inline edit → dialog); only the AI's notes say so | `llm.COMPONENT_RULES` | **Improved**: such a change shows up as a finding on the review page instead of a sentence in notes |
| 17 | Material `pageIndex` is 0-based; the library's `page` numbering is not documented in the catalog | `catalog` | **Open**. The map carries a note; confirm with the library owners |
| 18 | The whole test suite takes more than 4 minutes: the pipeline tests run real `git` and `node` for every case | `tests/test_pipeline.py` | **Open** |

## What the validation agent proves and does not prove

| Check | Angular | React | Plain HTML |
|---|---|---|---|
| Handlers, bindings, form controls, links, validation rules still there (static) | yes | no | no |
| Old third-party feature carried by a library input/output, or kept (static, `capability-map.json`) | yes | no | no |
| Table rows, sort, search, paging, selection work before and after (runtime) | yes | yes | yes |
| Form fields, tabs, checkboxes, dropdowns, buttons, links counted before and after (runtime) | yes | yes | yes |
| New console errors, blank pages, build | yes | yes | yes |

It cannot prove behaviour on a page that shows no data. Those are listed as **not tried**, never as passed.
Supply API answers in `pod-validation.json` to make them testable:

```json
{
  "routes": ["/users", "/orders/42"],
  "storage": { "token": "test" },
  "fixtures": [
    { "url": "**/api/users**", "json": [{ "id": 1, "name": "Ann" }, { "id": 2, "name": "Bo" }] }
  ]
}
```
