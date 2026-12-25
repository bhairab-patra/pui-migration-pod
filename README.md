# Platform UI Pod

Moves an Angular, React or plain HTML app to the platform UI library, one approved and verified step at a time.
Everything is done in the browser.

## Start

Double-click `start-pod.cmd`, or:

```powershell
cd C:\JAVA_MS_2027\PLATFORM\platform-ui-pod
```

```powershell
.\venv\Scripts\python -m pod
```

The browser opens at http://127.0.0.1:8765. Keep the window open; Ctrl+C stops it.

## A migration, step by step

1. **New migration**: enter the app folder or git URL (and `ui` if the app is in a sub-folder), then **Start**.
2. **Confirm the stack** the pod detected.
3. Read the **dependency report** and **inventory**, tick what to migrate, approve.
4. **Install and take baseline**: the app is installed, built and photographed as it is now, so later steps can be
   compared with it. It must build before anything is changed. Upgrading Angular is turned off for now (shown as
   *disabled*); put `POD_ENABLE_STEPS=prepare,cleanup,upgrade` in `.env` and restart to turn it on.
5. **Add the UI library**: review and approve.
6. **Common steps for every app, in this order**: the app shell (the nav bar, side bar and header are analysed together
   and become one `pui-lib-app-shell`, the entry point); every icon (`mat-icon`, Material Symbols, Font Awesome and
   Bootstrap icons become `pui-lib-icon`; an icon the library does not have is listed by name, never guessed; no AI
   tokens); the breadcrumb (`pui-lib-breadcrumb`); every loader (`pui-lib-spinner`, same condition as before). Only after
   these do the components follow.
7. **Components**: dialogs first (confirmation, error and form dialogs become `pui-lib-confirm-dialog`, `pui-lib-modal`
   or `pui-lib-form-dialog`, together with the code that opens them), tables last. Each table is analysed first (what
   it does: sorting, paging, selection, a row that opens, editing in place, row actions, loading) and gets the library
   table that fits: `pui-lib-table`, `pui-lib-data-table`, `pui-lib-expandable-table` or `pui-lib-editable-table`.
   The AI agent answers with small changes (a snippet and its replacement, or the first and last line of a block to
   replace), not whole files: far fewer output tokens, and a big component no longer hits the output limit.
8. **Old UI packages, styles and fonts** (Angular, no AI tokens, always reviewed): `@angular/material`, `@angular/cdk`,
   `@ng-bootstrap`, `primeng`, `ng-zorro-antd`, icon fonts and the like are removed from `package.json`, their theme from
   `angular.json` and styles, and the icon font link from `index.html`, but only when nothing in `src/` (specs included) uses
   them any more. A package still in use stays and is listed with the file that uses it.
9. **Dead code and format** (last, no AI tokens, always reviewed): components, imports and members that were used before
   the migration and are not any more are removed (code that was already unused before is left alone), then the
   files the migration changed are formatted with the project's own prettier settings (or inferred ones).
10. For each step: review the code changes, the left-over list and screenshots, then
   **Approve and apply to my folder** or **Reject**.
11. When the run finishes, every approved change is already in your folder. Run `npm install` there
   to refresh `node_modules`. You can also download the patch. Any step can be rolled back, which also
   takes it out of your folder.

**Start, Pause, Stop** are at the top of the page. After a run has ended, **Start** goes on with the same run: it
reads your folder again (so new or edited files are included) and migrates only what is left. **Try again** on a file
asks the AI agent again about something it kept. No new run, copy or scan is needed.

While a task runs you can **Pause** (nothing new starts; a command already running finishes first) or
**Stop now** (the running command is ended at once and the unfinished step is undone; approved steps
stay). Then **Continue from this step**.

**Your folder.** Each step is tested on a private copy in `work/<run>` first. The pod then writes the
approved files into your folder as plain edits. It never creates a branch, never commits and never
pushes in your repository, so they show up in `git status` for you to review and commit. Edits you
had not committed are included. A file you changed yourself while the run was going is not
overwritten; it is listed. For a git URL there is no folder of yours, so use the patch.

## New UI generate

The **New UI generate** button (next to *New migration*) writes a new screen from a prompt, with the platform UI library
attached to the project. Fill in the folder (or **Browse…**), the technology (Angular, React with Vite, or plain HTML),
the project name, the prompt and the acceptance criteria.

- Existing code is protected. The AI agent is told to only add, never rewrite. After every answer the pod counts the old lines
  that are gone from each existing file; if a file lost more than 15% (40% for a change request that asks to remove things),
  the file is put back and the agent is asked again to add only. The notes show, per file, how many old lines were kept,
  added and removed. Undo restores the originals.
- If the folder already holds a project of that technology, it is used and the screen is added to it. If not, a new project is
  created (`ng new`, `create-vite`, or a plain `index.html`). A project of another technology is refused with the reason.
- The library is attached when it is not yet (package, styles; for React and HTML the web components).
- The AI agent writes the screen with library components only; every `pui-lib-*` tag must exist in the catalog, and an Angular
  component must import each one it uses. Then the project is built. A failed build is read by the agent, which names the cause (`Cause: …`, `Fix: …` in the notes) and fixes the files, including an existing file the error points at (a copy is kept for Undo); the build then runs again, up to three fixes. It stops early when a fix changes nothing, and the last error is reported.
- It needs the AI agent (your prompt and the project's main files are sent to the provider). Only paths inside the project's
  source are written (`src/` for Angular and React); config files, secrets and anything outside the project are refused.
- One box holds the requirements and the acceptance criteria. Optional screenshots (up to 4, 4 MB each) are sent to the AI agent
  with the request, so it can match a mockup.
- **Change this UI** adds another request to the same task, with no folder or project to pick again: add, change or remove UI or
  behaviour. Only Generate and Build run again, on top of the files already written. Retrying Generate on a later request undoes
  only that request.
- Every created file is listed, and each changed file is copied first: **Undo everything it wrote** removes the new files and
  puts the changed ones back. The project and the library setup stay.

## Validation agent: nothing that worked may stop working

Building and screenshots cannot show that a `mat-table` still sorts, pages, filters and selects after it became a library
table. The validation agent compares the app **before and after every step** and fixes what it finds.

1. **Static parity** (Angular, no AI tokens). The old and new templates are parsed with the Angular compiler. Every event
   handler the old template called, every two-way binding, form control, link and validation rule must still be there.
   Every feature of the old third-party component is looked up in `catalog/capability-map.json`: the library component must
   be bound with the input/output that carries it (`sortable` + `sortChange`, `selectable` + `selectionChange`, ...), or the
   feature has no equivalent (footer row, frozen columns, drag and drop, `compareWith`, stepper ...) and the element must stay.
2. **Runtime parity** (all technologies). The same page is used before and after: how many rows a table shows, and whether a
   click on a header re-orders them, typing in the search box filters, the next-page button moves, a row checkbox selects.
   Form fields, tabs, checkboxes, buttons and links are counted. A behaviour that worked before and does not now fails the step.
3. **Fix, never just report.** The AI agent is given the exact lost behaviour and the library input that carries it (up to 3
   tries). If it is still lost, or the AI agent is off, the component is **put back exactly as it was** and the review page says
   which file stayed and why. Nothing is left broken.
4. **Behaviour contract.** Before the AI agent converts a component it is told which methods the template calls and which
   features the old element has, so it keeps them or leaves the element alone.
5. **Report.** Every review page has a *Validation agent* section (lost / to check / proved / not tried). When the run ends,
   `runs/<run>/validation-report.md` (also downloadable from the page) covers every step.

Pages that need a back end or sign-in show no rows, so sorting and paging cannot be tried there: they are listed as *not tried*,
never as passed. Put API answers, sign-in state and extra routes in `pod-validation.json` in the app folder:

```json
{ "routes": ["/users"], "storage": { "token": "test" },
  "fixtures": [{ "url": "**/api/users**", "json": [{ "id": 1, "name": "Ann" }, { "id": 2, "name": "Bo" }] }] }
```

Already migrated by hand or in an earlier run? Compare the folder with its last commit (no build, no AI; exit code 1 when
behaviour was lost, so it can run in CI):

```powershell
.\venv\Scripts\python -m pod validate C:\path\to\app
```

`POD_VALIDATE=0` turns the agent off. The full list of gaps found in this pod, and what is still open, is in [GAPS.md](GAPS.md).

## What the checks do and do not prove

- A step fails and is rolled back if the app no longer builds, a page turns blank, or new console errors appear.
- External requests are blocked during screenshots, so pages needing a back end or sign-in show little.
  **Click through those pages yourself before merging.**
- Unit and end-to-end tests of the app are not run or updated (open: see GAPS.md).
- Clicks that save, delete or submit are never made by the page checks.

## What is migrated

| Element | How |
|---|---|
| Buttons with text, text inputs, textareas | Rule-based codemod |
| Everything else with a library equivalent: what the codemod leaves, plain HTML, Angular Material, Bootstrap, PrimeNG and ng-zorro elements, `MatSnackBar` | AI agent, one request per component; without it, listed with the reason |
| Tables (`mat-table`, `table`, `p-table`) | Always converted, asked a second time if left. What a cell cannot draw changes shape: a toggle becomes a badge and a row action, inline add/edit with dropdowns moves into a dialog. **Check these by hand** |

Detected in any app: every `mat-*` element and Material directive (buttons, datepicker, tooltip, badge, tab nav bar),
the `MatSnackBar` / `MatBottomSheet` services, Bootstrap by its classes and `data-bs-*` attributes, ng-bootstrap,
ngx-bootstrap, PrimeNG, ng-zorro, and Material UI / react-bootstrap component names. What has no library component
(for example `mat-slider`, `mat-stepper`, `mat-tree`, a Bootstrap alert or carousel) is listed on the page.

Parts of a component (table cells, options, form field wrappers) are counted with their parent. The mapping is in
`catalog/native-map.json`.

**Status.** The page lists every file as done, partly done, not done, in progress or kept, with the percentage of elements
on the library. It is counted from the code after each approved step.

**Running the same app again** only does what is left. A library element is never converted twice. A file the AI agent
reviewed and that has not changed is not sent to it again (`ledger/`); new or edited files are picked up. To have kept
elements tried again without editing the file, delete that app's file in `ledger/`.

## One agent per technology

| App | Library setup | Layout first | Then | Proof |
|---|---|---|---|---|
| Angular | `npm i` (upgrade to 20 turned off for now), styles in angular.json | `pui-lib-app-shell` | codemod + AI, per component | `ng build`, screenshots |
| React (Vite or CRA) | `npm i`, import in the entry file | `<pui-lib-header>` / `<pui-lib-sidebar>` beside the content | AI, per file | the app's build, screenshots |
| Plain HTML | `npm i`, elements copied to `vendor/platform-ui/`, tags in each page | same as React | AI, per page | screenshots and console errors |

React and HTML use the library's web components. They draw in a shadow DOM, so the pod never wraps your
content inside one (that silently breaks events and styles). Converting React or HTML files needs the AI
agent; without it the library is installed and set up, and the rest is listed. Screenshots cannot prove
that clicks still work: try the pages yourself before approving.

## AI agent (optional)

It converts skipped elements and repairs a failed build. It works on several components at once, ahead of their
step (`POD_AI_PARALLEL`, default 4; 1 turns it off). Stopping a run can leave a few of those requests already paid for. Tick **Allow the AI agent** on the
run, because source code is sent to the provider.

- **Amazon Bedrock:** copy `.env.example` to `.env`, set the model and region, and sign in with
  `aws configure` (or put keys in `.env`). The account needs model access in that region.
- **Claude API:** `ant auth login`, or `ANTHROPIC_API_KEY`. Model: `POD_MODEL` (default `claude-opus-5-5`).
- **Light model:** forms and ordinary components use `POD_MODEL_LIGHT` (default `claude-sonnet-5-5`) with little thinking; the app shell, tables, dialogs and every repair use the main model.

## Seeing what each AI call did

The **AI calls** card of a run lists every question sent to the model: the step, what was asked, tokens, seconds, and whether the answer
passed the build and behaviour checks. **View** shows the exact prompt and answer. The same is on disk in `runs/<run>/ai/`:
`0001.json` (facts), `0001.prompt.txt`, `0001.answer.txt`. Secrets are hidden before anything is written, the files stay on this machine,
and they go when the run is deleted. `prompts` in the facts is the version of the pod's prompt wording: it changes when a rule in
`pod/agents/llm.py` is edited, so answers from before and after an edit can be told apart.

- `POD_AI_TRACE=0` keeps the facts but not the prompts and answers.
- `POD_AI_PRICES=claude-sonnet-4-6:3/15` (USD per million tokens, input/output) shows a cost on Amazon Bedrock or under a company
  contract. Without it a cost is shown only for the Claude API, from list prices; it is an estimate, not a bill.

## Changing the model

1. Try it first: `python -m pod model-check --model <name>`. It gives the model four small components with the real prompts and judges the
   answers like a real migration (4 to 8 billed calls; it asks before it starts). The last result of every model tried is listed side by side.
2. Set the name in `.env` (`ANTHROPIC_MODEL` on Bedrock, `POD_MODEL` on the Claude API) and restart the pod.

What keeps a migration the same with another model: the request is shaped for that model (`pod/agents/models.py`), and a setting it does
not know is left out instead of failing the step; every answer goes through the same checks, whoever wrote it; finished files are not
touched again. Elements the earlier model kept stay kept; **Try again** on a file asks the new model. No check can promise that two models
write the same code: they promise that what is accepted builds and loses no behaviour the checks can see.

Keep the `anthropic` package below version 2 (see `requirements.txt`): newer versions cannot reach Claude 4.6 and older on Bedrock.

## Order of a migration

Each phase is finished, built and page-checked (and the validation agent run) before the next one starts, so the app runs after every phase.

1. **P0 app shell:** navbar / toolbar / side menu (`mat-toolbar`, `mat-sidenav`, plain `<nav>`), first.
2. **P1 forms:** buttons, inputs, text areas, selects, checkboxes, radios, switches, date pickers, autocomplete.
3. **P2 components:** cards, tabs, menus, chips, tooltips, spinners, accordions, paginators and the rest.
4. **P3 tables and dialogs.**
5. Old UI packages removed, then dead code and formatting.

## Custom blocks (markup with no standard name)

A tile such as `<a class="cat" *ngFor ... routerLink>` has no name the pod could look up. It is found by what it looks like and does
(`pod/agents/blocks.py`, no AI): the class is styled like a component (border, radius, shadow or background, from the component's own
CSS, its inline `styles`, or `styles.css`) **and** the element is repeated (`*ngFor` / `@for`) or clickable. Templates in `.html` files
and templates written inside the TypeScript are both read. These blocks are part of **P2**. For each one the AI agent decides: replace
it with the library component that fits (keeping href / routerLink / click handlers / loops / conditions), or keep it with a reason.
The same build, page-diff, behaviour-contract and review checks as any other step apply, so a wrong guess is rolled back.

To correct the pod, add `pod-migration.json` to the app folder (nothing needs marking up front):

```json
{"blocks": [{"match": "a.cat", "as": "card"}, {"match": ".promo", "keep": true}, {"match": "li.row", "file": "orders", "as": "list item"}]}
```

`as` forces a block to be migrated to that kind of component; `keep` leaves it alone. `match` is `tag`, `.class` or `tag.class`.
`POD_CUSTOM_BLOCKS=0` turns the search off.

## Repeat runs are quick

What is unchanged is not done again (`pod/cache.py`; every result is keyed by a hash of exactly what it was made from):

- **Packages:** a run that is already installed for the current `package.json` + lock file does not run `npm ci` again. A new run takes the
  `node_modules` of an earlier *finished* run when it was installed from the same package files (a move, not a copy: copying tens of
  thousands of files takes minutes on Windows).
- **Baseline:** the build and page captures of code that has not changed since an earlier run are reused (`cache/baseline`).
- **`npm audit`:** reused for a day for the same lock file.
- **Nothing changed:** a step that changed no code is not built and captured again. Lost behaviour and invented elements are looked for
  before the build, so the AI agent can repair them without waiting for one.
- **Already migrated:** components the AI agent looked at and kept, and files that are already on the library, are not sent again.

The first run on an app pays full price. A changed file, `package.json` or lock file always means a fresh result.

## React and plain HTML apps

The same steps as Angular: copy, baseline, library, layout, then one file at a time, each built, opened in a browser and approved.
Converting the files needs the AI agent; without it only the library is installed.

- **React:** 17, 18 and 19, JavaScript or TypeScript, built with Vite, Create React App or any `npm run build` that writes an
  `index.html` to `dist`, `build` or `out`. React Router pages are found and checked. Next.js, Gatsby, Remix, Expo and React Native
  are refused before anything is changed.
- **HTML:** every page gets the library from `vendor/platform-ui/`. Nothing needs a build. Old Windows encodings are kept.
- **`pui-forms.js`** is added to the app and must stay: the library's fields send no `change` event and its buttons do not submit
  a form; this small script restores both, and Enter.
- **Nothing lost:** `agents/web_parity.py` compares each changed file with how it was: actions, links, field names, ids in use,
  required/disabled, form submit, script selectors, and React event names that would never fire. A loss is repaired by the AI
  agent; if that fails, the step is undone.
- **Kept as they are:** cards, dialogs and tabs around your own buttons, forms or tables (the web components cannot hold them), and
  files over 90 KB. Cards and accordions that only show text are converted. The page gives the reason for everything that stays.

## The library comes from the registry (GitLab, needs a token)

`@solifi/platform-ui-lib` is private: npm needs to know the GitLab registry and your personal access token (PAT, scope
`read_api`). Put this once in `.npmrc` in your user folder (`C:\Users\<you>\.npmrc`), or next to the app's `package.json`:

```
@solifi:registry=https://gitlab.com/api/v4/projects/85776875/packages/npm/
//gitlab.com/api/v4/projects/85776875/packages/npm/:_authToken=YOUR_GITLAB_PAT
```

Never commit a `.npmrc` that holds a token. The pod asks the registry before it installs or builds anything, and says so on the
page when access is missing. Add the file and press Start: it is read again each time, no restart needed.

Every npm command uses `--legacy-peer-deps`. npm then leaves out packages that only a peer range asks for, so the pod adds the
required ones back. In your own folder use `npm install --legacy-peer-deps`.

The pod runs `npm install @solifi/platform-ui-lib@<version>`; it does not use `vendor/*.tgz`. Set `POD_LIBRARY_REGISTRY` in `.env`
to use another registry (otherwise the one in `.npmrc`, then the one in the app's lock file, is used). `POD_USE_BUNDLED_LIBRARY=1`
installs the copy in `vendor/` instead, for offline use.


Restart the pod after changing settings.

## Setup (first time only)

Needs Python 3.11+, Node 20+, git and Microsoft Edge (used for screenshots).

```powershell
py -3.13 -m venv venv
```

```powershell
.\venv\Scripts\python -m pip install -r requirements.txt
```

```powershell
cd tools; npm install; cd ..\dashboard; npm install; npm run build; cd ..
```

The code of the web page is in `dashboard/src`; [dashboard/README.md](dashboard/README.md) shows the folders and where to look for what.

The library is indexed once per version, from the UI or with
`python -m pod index <built library folder | git URL>`.

## Tests

```powershell
.\venv\Scripts\python -m unittest discover -s tests -v
```

LangSmith tracing is forced off. Set `POD_TRACING=1` to allow it.