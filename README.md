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
4. The pod installs packages, builds the untouched app and takes screenshots.
5. If Angular is too old, it upgrades one major version at a time. Approve each.
6. **Add the UI library**: review and approve.
7. For each element type: review the code changes, the left-over list and screenshots, then
   **Approve and apply to my folder** or **Reject**.
8. When the run finishes, every approved change is already in your folder. Run `npm install` there
   to refresh `node_modules`. You can also download the patch. Any step can be rolled back, which also
   takes it out of your folder.

While a task runs you can **Pause** (nothing new starts; a command already running finishes first) or
**Stop now** (the running command is ended at once and the unfinished step is undone; approved steps
stay). Then **Continue from this step**.

**Your folder.** Each step is tested on a private copy in `work/<run>` first. The pod then writes the
approved files into your folder as plain edits. It never creates a branch, never commits and never
pushes in your repository, so they show up in `git status` for you to review and commit. Edits you
had not committed are included. A file you changed yourself while the run was going is not
overwritten; it is listed. For a git URL there is no folder of yours, so use the patch.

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
| What the library cannot draw (for example custom table cells) | Kept, with the reason; the controls inside are still converted |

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
| Angular | upgrade to 20 (skippable), `npm i`, styles in angular.json | `pui-lib-app-shell` | codemod + AI, per component | `ng build`, screenshots |
| React (Vite or CRA) | `npm i`, import in the entry file | `<pui-lib-header>` / `<pui-lib-sidebar>` beside the content | AI, per file | the app's build, screenshots |
| Plain HTML | `npm i`, elements copied to `vendor/platform-ui/`, tags in each page | same as React | AI, per page | screenshots and console errors |

React and HTML use the library's web components. They draw in a shadow DOM, so the pod never wraps your
content inside one (that silently breaks events and styles). Converting React or HTML files needs the AI
agent; without it the library is installed and set up, and the rest is listed. Screenshots cannot prove
that clicks still work: try the pages yourself before approving.

## AI agent (optional)

It converts skipped elements and repairs a failed build, once. Tick **Allow the AI agent** on the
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
