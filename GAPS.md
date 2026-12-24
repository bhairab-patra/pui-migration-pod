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

## AI calls, cost, speed and changing the model

Found in the records of a real run (22 calls, 189,000 tokens) and by reading the AI path.

| # | Gap | Effect | Status |
|---|---|---|---|
| A1 | Only the total number of calls and tokens was kept | Nobody could see which prompt failed, or why | **Fixed**: every call is recorded with prompt, answer, tokens and the result of the checks (`agents/trace.py`, card **AI calls**) |
| A2 | `.env` was read for 8 names only: `POD_MODEL`, `POD_MODEL_LIGHT`, `POD_AI_TOKEN_BUDGET`, `POD_LIBRARY_REGISTRY` ... were ignored | Changing the model there did nothing | **Fixed**: every `POD_...` name is read |
| A3 | One request shape for every model | An older or newer model answers with a 400 and the step fails | **Fixed**: `agents/models.py`; an unknown setting is left out and remembered |
| A4 | Removing the Material icon font from `index.html` counted as "lost navigation" | A paid repair, then the package clean-up was undone | **Fixed**: `<link href>` is not navigation |
| A5 | A snippet with other indentation made the pod throw away every change to that file | A paid answer lost | **Fixed**: spaces and line breaks may differ if the place is unique; otherwise only the misfits are asked for again |
| A6 | A step that changed nothing was still built and captured | About a minute each, 5 times in that run | **Fixed** |
| A7 | Lost behaviour was found only after the build and page checks; a repair that changed nothing was built again | Minutes | **Fixed**: checked before the build |
| A8 | A repair got the whole library without its types | More tokens, worse answers | **Fixed**: only the components in play, with types |
| A9 | A table that must stay was asked about again with "convert it now" | A paid answer that is put back | **Fixed** |
| A10 | An answer with "... rest of the code" could overwrite real code; a whole-file answer changed line endings | Lost code, noisy diffs | **Fixed**: refused; line endings and byte order mark are kept |
| A11 | Secrets were hidden in files but not in build errors, which quote code | A secret could reach the provider | **Fixed** |
| A12 | A problem at the AI service threw away what the rules had already converted | Free work lost | **Fixed** |
| A13 | Nothing measured a model before a migration | A model change was a gamble | **Fixed**: `python -m pod model-check`. The four cases are small; add cases from your own apps in `pod/model_check.py` |
| A14 | The catalog is rarely read from the prompt cache, because it differs per component | Little to gain: output tokens and failed calls cost far more | **Open, accepted** |
| A15 | `model-check` judges the code but does not build it | A type error is seen only in a real run | **Open** |
| A16 | After the behaviour check had staged the files, the repair step looked for *unstaged* changes and found none: the AI agent was asked to repair lost behaviour without getting a single file | All four such repairs in that run failed, and the components were put back | **Fixed** |

## Installing the private library (run 20261223-185955-0ec0)

| # | Gap | Effect | Status |
|---|---|---|---|
| N1 | A `.npmrc` added after the run started never reached the pod's working copy | Retry failed with the same E404 although access was fixed | **Fixed**: read from your folder before every npm command; never in git, diffs or AI prompts |
| N2 | Missing registry access showed as "failed and was rolled back" | Nobody could see what to do | **Fixed**: the page shows the `.npmrc` lines and the PAT scope |
| N3 | It was noticed only after installing and building the app | Minutes lost | **Fixed**: the registry is asked first |
| N4 | `--legacy-peer-deps` makes npm remove packages only a peer range asks for | The app could stop building | **Fixed**: used on every npm command; missing required peers are added back |
| N5 | On Windows, reading `state.json` while it is written gives "Permission denied" | Errors in the terminal; could fail a step | **Fixed**: they take turns, with a short retry |

## React and plain HTML apps

Found by running four real apps (HTML, React 17, 18, 19 + TypeScript) through the pipeline with a stand-in AI that makes typical mistakes.

| # | Gap | Effect | Status |
|---|---|---|---|
| W1 | Library fields send no `change`, library buttons do not submit, Enter does nothing | Forms stop working, no error shown | **Fixed**: `pui-forms.js` |
| W2 | No comparison of behaviour, only screenshots | Lost actions, links or field names were not noticed | **Fixed**: `agents/web_parity.py` |
| W3 | Only `/` of a React app was opened; an app built for a sub-folder showed a blank page | Broken pages not noticed | **Fixed** |
| W4 | Only the first 60 files / 240 KB were read | A larger app was migrated partly, without a word | **Fixed**: read in parts; files over 90 KB are named |
| W5 | Pages not saved as UTF-8 were skipped; line endings changed | Older HTML apps not migrated | **Fixed** |
| W6 | JSX in `.js` files was not scanned; only Vite and CRA could be built | Many React apps refused | **Fixed** |
| W7 | A `.gitignore` with `vendor/` left the library out of the change | HTML app without the library | **Fixed** |
| W8 | npm's old cache: "version does not exist" (all app types) | Install fails | **Fixed**: the registry is asked |
| W9 | The AI agent was forbidden to use the library card, yet every card was counted as left; "Try again" did nothing for it | "looked at by the AI agent and kept as it was" on every card | **Fixed**: text cards and accordions are converted through their data; cards with buttons, forms or tables stay |
| W10 | The AI agent was not asked why it left something | No usable reason on the page | **Fixed**: a reason is required, and asked for once more |
| W11 | The library shows every card as clickable | Hand cursor and tab stop on cards that do nothing | **Worked around** in `pui-forms.js`; to be fixed in the library (`isClickable` uses `cardClick.observed`, always true for web components) |
| W12 | Roll back checked React and HTML apps with an Angular build; it did not install packages again; a failure hid the real reason and could leave the pod's copy half undone (all app types) | Roll back always failed for React and HTML | **Fixed**: the app's own check is used, the reason is shown, a failed or stopped roll back changes nothing, and the page says which step has to go first |
