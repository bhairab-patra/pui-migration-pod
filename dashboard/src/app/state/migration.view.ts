import { Injectable, computed, inject } from '@angular/core';
import { stepTitle } from '../shared/utils/steps';
import { MigrationStore } from './migration.store';

/** The open migration in the form the page shows it. Everything here is worked out from MigrationStore; nothing is kept. */
@Injectable({ providedIn: 'root' })
export class MigrationView {
  private readonly store = inject(MigrationStore);
  private readonly state = computed(() => this.store.data()?.state);

  /** The run is doing something right now (not paused, not waiting for a person). */
  readonly working = computed(() => this.state()?.status === 'running' && !this.state()?.paused);
  readonly gate = computed(() => (this.state()?.status === 'waiting' ? this.state().gate : null));
  readonly change = computed(() => {
    const gate = this.gate();
    return gate?.step ? this.store.data().changes[gate.step] : null;
  });
  readonly changed = computed(() => Object.values<any>(this.state()?.steps ?? {}).some((s) => s.status === 'committed'));
  readonly skippable = computed(() => /^(upgrade|library|migrate)/.test(this.state()?.current ?? ''));
  readonly failedUpgrade = computed(() => this.state()?.status === 'failed' && /^upgrade-/.test(this.state()?.current ?? ''));

  /** The progress list: every component migration sits under "Add the UI library", including those not started yet. */
  readonly rows = computed(() => {
    const state = this.state();
    if (!state) return [];
    const done = new Map<string, any>(Object.entries(state.steps ?? {}));
    const children = (state.components ?? []).map((c: any) => ({ key: c.key, level: 1, title: c.title, status: 'pending',
      summary: c.shell ? 'header, menu and layout' : `${c.replaced} elements` + (c.left ? `, ${c.left} left for a person` : ''), ...(done.get(c.key) ?? {}) }));
    const finished = children.filter((c: any) => ['committed', 'skipped', 'rejected', 'reverted'].includes(c.status)).length;
    const rows: any[] = [];
    for (const [key, step] of done) {
      if (key.startsWith('migrate-')) continue;
      const row = { key, level: 0, title: step.title ?? stepTitle(key), ...step };
      if (key === 'library' && children.length) row.summary = `${step.summary ?? ''} · ${finished} of ${children.length} components done`;
      rows.push(row);
      if (key === 'library') rows.push(...children);
    }
    if (!done.has('library')) rows.push(...children);
    return rows;
  });

  /** The title of each step on the page, by its key. */
  readonly titles = computed(() => new Map<string, string>(this.rows().map((r: any) => [r.key, r.title])));

  /** Every file with its mark: done, being worked on, partly done, kept on purpose, or not done. */
  readonly files = computed(() => {
    const state = this.state();
    const marks: Record<string, [string, string]> = {
      done: ['✔ done', 'passed'], kept: ['✔ done, some kept', 'waiting'], partial: ['◐ partly done', 'waiting'], todo: ['not done', 'failed'],
    };
    return (state?.coverage?.files ?? []).map((f: any) => {
      const key = 'migrate-' + f.file.replace(/\.(html|ts)$/, '').replace(/[^A-Za-z0-9]+/g, '_').replace(/^_+|_+$/g, '');
      const busy = state.current === key && ['running', 'waiting'].includes(state.status);
      const [label, tone] = busy ? [state.status === 'waiting' ? '⏳ waiting for you' : '⏳ in progress', 'running'] : marks[f.status];
      return { ...f, label, tone };
    });
  });

  /** The bar at the top: getting ready is the first 30%, the components are the other 70%. Turned-off steps do not count. */
  readonly progress = computed(() => {
    const state = this.state();
    const rows = this.rows().filter((r: any) => r.status !== 'disabled');
    if (!state || !rows.length) return null;
    const finished = (r: any) => ['passed', 'committed', 'skipped', 'rejected', 'reverted', 'rolled_back'].includes(r.status);
    const ready = ['clone', 'discovery', 'analyse', 'library'].filter((key) => finished(state.steps?.[key] ?? {})).length;
    const parts = rows.filter((r: any) => r.level === 1);
    const partsDone = parts.filter(finished).length;
    const complete = state.status === 'completed';
    const percent = complete ? 100 : Math.min(99, Math.round(7.5 * ready + (parts.length ? (70 * partsDone) / parts.length : 0)));
    const done = rows.filter(finished).length;
    const running = rows.find((r: any) => r.key === state.current);
    return { percent, done, total: rows.length, left: complete ? 0 : rows.length - done, parts: parts.length, partsDone,
      working: state.status === 'running' && !state.paused, now: running?.title ?? '' };
  });

  /** Start, Pause and Stop for the run that is open. Each is enabled only when it can do something. */
  readonly controls = computed(() => {
    const state = this.state();
    if (!state) return null;
    const ended = ['completed', 'stopped'].includes(state.status);
    const cut = ['failed', 'interrupted'].includes(state.status);
    const installed = state.steps?.library?.status === 'committed';
    const running = state.status === 'running';
    return { start: cut || (running && state.paused) || (ended && installed && state.flow === 2), pause: running && !state.paused,
      stop: running || state.status === 'waiting', ended, installed };
  });

  /** A single file can be asked for again, once the run has ended. */
  readonly canRetry = computed(() => !!this.controls()?.ended && !!this.controls()?.installed);
}
