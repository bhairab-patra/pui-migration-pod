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
8. **Dead code and format** (last, no AI tokens, always reviewed): components, imports and members that were used before
   the migration and are not any more are removed (code that was already unused before is left alone), then the
   files the migration changed are formatted with the project's own prettier settings (or inferred ones).
9. For each step: review the code changes, the left-over list and screenshots, then
   **Approve and apply to my folder** or **Reject**.
10. When the run finishes, every approved change is already in your folder. Run `npm install` there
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

## What the checks do and do not prove

- A step fails and is rolled back if the app no longer builds, a page turns blank, or new console errors appear.
- External requests are blocked during screenshots, so pages needing a back end or sign-in show little.
  **Click through those pages yourself before merging.**
- Unit and end-to-end tests are not run or updated.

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

The library is indexed once per version, from the UI or with
`python -m pod index <built library folder | git URL>`.

## Tests

```powershell
.\venv\Scripts\python -m unittest discover -s tests -v
```

LangSmith tracing is forced off. Set `POD_TRACING=1` to allow it.
