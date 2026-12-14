import { DecimalPipe } from '@angular/common';
import { Component, computed, signal, provideZonelessChangeDetection } from '@angular/core';
import { bootstrapApplication } from '@angular/platform-browser';
import { ButtonComponent, PuiCheckboxComponent, PuiConfirmDialogComponent, PuiInputComponent } from '@solifi/platform-ui-lib';

const STEP_NAMES: Record<string, string> = {
  'switch-library': 'Switch library',
  clone: 'Copy the app', discovery: 'Detect technology', analyse: 'Check dependencies and scan UI',
  prepare: 'Install and take baseline', library: 'Add the UI library',
};

@Component({
  selector: 'app-root',
  imports: [ButtonComponent, PuiCheckboxComponent, PuiConfirmDialogComponent, PuiInputComponent, DecimalPipe],
  templateUrl: './app.html',
})
class App {
  readonly env = signal<any>(null);
  readonly runs = signal<any[]>([]);
  readonly confirmDelete = signal<string[]>([]);  // the runs waiting for a yes in the popup
  readonly chosen = signal<string[]>([]);  // the runs ticked in the list
  readonly selectable = computed<string[]>(() => this.runs().filter((r) => r.status !== 'running').map((r) => r.runId));
  readonly picked = computed(() => this.chosen().filter((id) => this.selectable().includes(id)));
  readonly data = signal<any>(null);
  readonly creating = signal(false);
  readonly sending = signal(false);
  readonly error = signal('');
  readonly message = signal('');
  readonly selected = signal<string[]>([]);
  readonly form = signal({ source: '', branch: '', appDir: '', audit: true, allowAi: false });

  readonly steps = computed(() => Object.entries<any>(this.data()?.state.steps ?? {}));
  /** The progress list: every component migration sits under "Add the UI library", including those not started yet. */
  readonly rows = computed(() => {
    const state = this.data()?.state;
    if (!state) return [];
    const done = new Map<string, any>(Object.entries(state.steps ?? {}));
    const children = (state.components ?? []).map((c: any) => ({ key: c.key, level: 1, title: c.title, status: 'pending',
      summary: c.shell ? 'header, menu and layout' : `${c.replaced} elements` + (c.left ? `, ${c.left} left for a person` : ''), ...(done.get(c.key) ?? {}) }));
    const finished = children.filter((c: any) => ['committed', 'skipped', 'rejected', 'reverted'].includes(c.status)).length;
    const rows: any[] = [];
    for (const [key, step] of done) {
      if (key.startsWith('migrate-')) continue;
      const row = { key, level: 0, title: step.title ?? this.title(key), ...step };
      if (key === 'library' && children.length) row.summary = `${step.summary ?? ''} · ${finished} of ${children.length} components done`;
      rows.push(row);
      if (key === 'library') rows.push(...children);
    }
    if (!done.has('library')) rows.push(...children);
    return rows;
  });
  /** Every file with its mark: done, being worked on, partly done, kept on purpose, or not done. */
  readonly files = computed(() => {
    const state = this.data()?.state;
    const marks: Record<string, [string, string]> = {
      done: ['✔ done', 'passed'], kept: ['✔ done, some kept', 'waiting'], partial: ['◐ partly done', 'waiting'], todo: ['✖ not done', 'failed'],
    };
    return (state?.coverage?.files ?? []).map((f: any) => {
      const key = 'migrate-' + f.file.replace(/\.(html|ts)$/, '').replace(/[^A-Za-z0-9]+/g, '_').replace(/^_+|_+$/g, '');
      const busy = state.current === key && ['running', 'waiting'].includes(state.status);
      const [label, tone] = busy ? [state.status === 'waiting' ? '⏳ waiting for you' : '⏳ in progress', 'running'] : marks[f.status];
      return { ...f, label, tone };
    });
  });
  readonly changed = computed(() => Object.values<any>(this.data()?.state.steps ?? {}).some((s) => s.status === 'committed'));
  /** The bar at the top: getting ready is the first 30%, the components are the other 70%. Turned-off steps do not count. */
  readonly progress = computed(() => {
    const state = this.data()?.state;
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
    const state = this.data()?.state;
    if (!state) return null;
    const ended = ['completed', 'stopped'].includes(state.status);
    const cut = ['failed', 'interrupted'].includes(state.status);
    const installed = state.steps?.library?.status === 'committed';
    const running = state.status === 'running';
    return { start: cut || (running && state.paused) || (ended && installed && state.flow === 2), pause: running && !state.paused,
      stop: running || state.status === 'waiting', ended, installed };
  });
  start_() {
    const state = this.data().state;
    if (state.status === 'running') return this.act('continue');
    if (state.status === 'failed' || state.status === 'interrupted') return this.act('resume');
    return this.act('remaining');
  }
  stopRun() {
    return this.data().state.status === 'waiting' ? this.act('decision', { approved: false, stop: true }) : this.act('stop');
  }
  /** A single file can be asked for again, once the run has ended. */
  readonly canRetry = computed(() => !!this.controls()?.ended && !!this.controls()?.installed);
  readonly gate = computed(() => (this.data()?.state.status === 'waiting' ? this.data().state.gate : null));
  readonly change = computed(() => {
    const gate = this.gate();
    return gate?.step ? this.data().changes[gate.step] : null;
  });
  readonly skippable = computed(() => /^(upgrade|library|migrate)/.test(this.data()?.state.current ?? ''));
  needsAi(summary?: string): boolean { return (summary ?? '').includes('AI agent'); }
  readonly failedUpgrade = computed(() => this.data()?.state.status === 'failed' && /^upgrade-/.test(this.data()?.state.current ?? ''));
  readonly log = signal('');
  readonly now = computed(() => {
    const lines = this.log().split('\n');
    const command = [...lines].reverse().find((l) => l.includes('  $ '));
    return command ? command.slice(command.indexOf('$ ')) : '';
  });
  private logFor = '';
  private logOffset = -1;
  private gateSeen = '';
  private loading = false;

  constructor() {
    this.refresh();
    setInterval(() => this.refresh(), 2500);
    setInterval(() => this.pollLog(), 1500);
  }

  async refresh() {
    if (this.loading) return;
    this.loading = true;
    try {
      if (!this.env()) this.env.set(await this.get('/api/environment'));
      this.runs.set(await this.get('/api/runs'));
      const shown = this.data()?.state.runId;
      if (shown && !this.runs().some((r) => r.runId === shown)) this.data.set(null);  // deleted, here or in another tab
      const id = this.data()?.state.runId ?? this.runs()[0]?.runId;
      if (id && !this.creating()) await this.load(id);
      if (!id) this.creating.set(true);
    } catch {
      this.error.set('Cannot reach the pod. Is it still running? Start it with start-pod.cmd.');
    } finally {
      this.loading = false;
    }
  }

  async pollLog() {
    const id = this.data()?.state.runId;
    if (!id || this.creating()) return;
    if (id !== this.logFor) {
      this.logFor = id;
      this.logOffset = -1;
      this.log.set('');
    }
    try {
      const part = await this.get(`/api/runs/${id}/log?offset=${this.logOffset}`);
      if (id !== this.logFor || (part.offset === this.logOffset && !part.text)) return;
      const box = document.getElementById('livelog');
      const atEnd = !box || box.scrollHeight - box.scrollTop - box.clientHeight < 40;
      this.logOffset = part.offset;
      this.log.update((text) => (text + part.text).slice(-300_000));
      if (atEnd) setTimeout(() => { const b = document.getElementById('livelog'); if (b) b.scrollTop = b.scrollHeight; });
    } catch { /* the next poll tries again */ }
  }

  async open(id: string) {
    this.creating.set(false);
    this.message.set('');
    this.error.set('');
    await this.load(id);
  }

  private async load(id: string) {
    const data = await this.get(`/api/runs/${id}`);
    const gate = data.state.gate;
    const key = gate ? `${id}:${gate.kind}` : '';
    if (gate?.kind === 'plan' && key !== this.gateSeen) this.selected.set(gate.options.map((o: any) => o.type));
    this.gateSeen = key;
    this.data.set(data);
  }

  pick(id: string, on: boolean) {
    this.chosen.update((list) => (on ? [...list.filter((x) => x !== id), id] : list.filter((x) => x !== id)));
  }

  pickAll(on: boolean) {
    this.chosen.set(on ? this.selectable() : []);
  }

  async deleteRuns() {
    const ids = this.confirmDelete();
    this.confirmDelete.set([]);
    if (!ids.length) return;
    const result = await this.post('/api/delete-runs', { runIds: ids });
    if (!result) return;
    this.chosen.update((list) => list.filter((id) => !ids.includes(id)));
    await this.afterDelete(result.message);
  }

  private async afterDelete(message: string) {
    this.message.set(message);
    this.runs.set(await this.get('/api/runs'));
    if (!this.runs().some((r) => r.runId === this.data()?.state.runId)) {
      this.data.set(null);
      if (this.runs().length) await this.load(this.runs()[0].runId);
      else this.creating.set(true);
    }
  }

  set(name: string, value: string | boolean) {
    this.form.update((f) => ({ ...f, [name]: value }));
  }

  toggle(type: string, on: boolean) {
    this.selected.update((list) => (on ? [...list, type] : list.filter((t) => t !== type)));
  }

  async start() {
    const result = await this.post('/api/runs', this.form());
    if (result) await this.open(result.runId);
  }

  decide(approved: boolean, all = false) {
    return this.act('decision', { approved, selection: this.selected(), all });
  }

  async act(action: string, body: object = {}) {
    const id = this.data().state.runId;
    const result = await this.post(`/api/runs/${id}/${action}`, body);
    if (result?.message) this.message.set(result.message);
    await this.load(id);
  }

  title(key: string): string {
    if (STEP_NAMES[key]) return STEP_NAMES[key];
    const [kind, what] = key.split('-');
    return kind === 'upgrade' ? `Upgrade Angular to ${what}` : `Migrate ${what} elements`;
  }

  lines(diff: string) {
    return diff.split('\n').map((text) => ({
      text, kind: text.startsWith('@@') ? 'hunk' : text.startsWith('+') ? 'add' : text.startsWith('-') ? 'del' : '',
    }));
  }

  private async get(url: string) {
    const response = await fetch(url);
    if (!response.ok) throw new Error(response.statusText);
    return response.json();
  }

  private async post(url: string, body: object) {
    this.sending.set(true);
    this.error.set('');
    try {
      const response = await fetch(url, { method: 'POST', headers: { 'Content-Type': 'application/json', 'X-Pod': '1' }, body: JSON.stringify(body) });
      const data = await response.json();
      if (!response.ok) { this.error.set(data.error); return null; }
      return data;
    } catch {
      this.error.set('The request did not reach the pod.');
      return null;
    } finally {
      this.sending.set(false);
    }
  }
}

bootstrapApplication(App, { providers: [provideZonelessChangeDetection()] });
