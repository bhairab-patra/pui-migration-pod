# Dashboard code

The web page of the pod. Angular 20, one component per card.

```
src/
  main.ts                 starts the app
  styles.css              loads styles/ (page colours, layout, run list, messages)
  app/
    app.ts, app.html      the page: header, list on the left, work area, pop-ups
    core/
      api/                pod-api.ts: every request to the pod
      config/             features.ts: switches, such as New UI generate
      models/             the shapes shared by the code
    state/                the data and the actions (no HTML here)
    layout/               header, AI warning, messages, list on the left, delete question
    features/
      migration/          the cards of a migration
      generation/         the cards of New UI generate
      help/               the Help panel
    shared/
      components/         used in more than one place: run card, live log, attach pictures
      styles/             the styles that go into the library cards
      utils/              small functions without state
```

## Where to look when something is wrong

| What you see | Where to look |
| --- | --- |
| A request fails, or the wrong address is called | `core/api/pod-api.ts` |
| The page does not update by itself | `state/poller.ts` |
| Start, Pause, Stop, Approve or Reject | `state/migration.store.ts` |
| Percentage, step list or file marks are wrong | `state/migration.view.ts` |
| Select all or delete | `state/run-selection.store.ts`, `layout/sidebar`, `layout/delete-dialog` |
| New migration form | `features/migration/new-migration-form` |
| "Your decision" card | `features/migration/decision` |
| Progress table, roll back, run again | `features/migration/step-list` |
| "Your folder was updated" and downloads | `features/migration/step-list/folder-result` |
| Before and after pictures | `state/screenshots.store.ts`, `features/migration/screenshots` |
| AI calls | `state/ai-calls.store.ts`, `features/migration/ai-calls` |
| Live output | `state/live-log.store.ts`, `shared/components/live-log` |
| New UI generate | `state/generation.store.ts`, `features/generation` |
| Colours of a status | `shared/utils/format.ts` |
| Spacing or looks inside a card | `shared/styles/parts` |
| Spacing or looks of the page | `src/styles` |

## Rules that keep it easy to follow

- A component shows data and calls a store. It does not call the pod itself.
- A store holds data and actions. It does not know any HTML.
- A library card keeps its content in its own shadow root, so page styles do not reach it. That is why each card gets `[customCss]="css"`.
- Every component has `display: contents`, so it adds no box of its own to the page layout.

After a change, build it and restart nothing: reload the page.

```powershell
npm run build
```
