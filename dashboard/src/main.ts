import { barBusyCss, barCss, contentCss, equalCenterCss, equalCss } from './content-css';
import { Help } from './help';
import { DecimalPipe } from '@angular/common';
import { Component, computed, effect, signal, provideZonelessChangeDetection } from '@angular/core';
import { bootstrapApplication } from '@angular/platform-browser';
import { TooltipComponent, BadgeComponent, ButtonComponent, IconButtonComponent, CardComponent, HeaderComponent, PuiCheckboxComponent, PuiConfirmDialogComponent, PuiEmptyStateComponent, PuiInputComponent, ModalComponent, FileUploadButtonComponent, PuiSelectComponent, PuiTextareaComponent, PuiTableComponent, PuiTabsComponent, SpinnerComponent, TableColumn, TabItem, UploadProgressComponent } from '@solifi/platform-ui-lib';

const STEP_NAMES: Record<string, string> = {
  'switch-library': 'Switch library',
  clone: 'Copy the app', discovery: 'Detect technology', analyse: 'Check dependencies and scan UI',
  prepare: 'Install and take baseline', library: 'Add the UI library',
};

@Component({
  selector: 'app-root',
  imports: [TooltipComponent, PuiSelectComponent, PuiTextareaComponent, FileUploadButtonComponent, ModalComponent, PuiTabsComponent, Help, BadgeComponent, ButtonComponent, IconButtonComponent, CardComponent, HeaderComponent, PuiCheckboxComponent, PuiConfirmDialogComponent, PuiEmptyStateComponent, PuiInputComponent, PuiTableComponent, SpinnerComponent, UploadProgressComponent, DecimalPipe],
  templateUrl: './app.html',
})
class App {
  readonly barCss = barCss;
  readonly barBusyCss = barBusyCss;
  /** The run is doing something right now (not paused, not waiting for a person). */
  readonly working = computed(() => this.data()?.state.status === 'running' && !this.data()?.state.paused);
  readonly formCss = contentCss + equalCss;
  // Quiet until you point at it, then red: it sits on every card.
  readonly deleteCss = '.pui-icon-btn { background: transparent; border-color: transparent; color: var(--pui-neutral-600); } .pui-icon-btn:hover:not(:disabled) { background: var(--pui-error-50); border-color: transparent; color: var(--pui-error-600); }';
  readonly emptyCss = contentCss + equalCenterCss;
  readonly css = contentCss;  // goes into every library card through [customCss]
  readonly help = signal(false);
  // ---- New UI generate
  readonly showGenerate = false;  // set to true to show the New UI generate button and the Generated UIs tab again
  readonly mode = signal<'migrate' | 'generate'>('migrate');
  readonly gens = signal<any[]>([]);
  readonly gen = signal<any>(null);
  readonly genCreating = signal(false);
  readonly genForm = signal({ folder: '', tech: 'angular', name: '', prompt: '' });
  readonly formImages = signal<{ name: string; data: string }[]>([]);
  readonly followImages = signal<{ name: string; data: string }[]>([]);
  readonly followText = signal('');
  readonly plan = signal<any>(null);
  readonly techOptions = [{ label: 'Angular', value: 'angular' }, { label: 'React (Vite)', value: 'react' }, { label: 'Plain HTML', value: 'html' }];
  readonly navTabs = computed<TabItem[]>(() => [{ id: 'migrate', label: 'Migrations', badge: this.runs().length },
    { id: 'generate', label: 'Generated UIs', badge: this.gens().length }]);
  readonly genSteps = computed(() => Object.entries<any>(this.gen()?.steps ?? {}).map(([key, s]) => ({ key, ...s })));
  readonly genPercent = computed(() => {
    const g = this.gen();
    if (!g) return 0;
    const done = this.genSteps().filter((s) => s.status === 'passed').length;
    return g.status === 'completed' ? 100 : Math.round((done / Math.max(1, this.genSteps().length)) * 100);
  });
  readonly genWorking = computed(() => this.gen()?.status === 'running');
  readonly genHasFiles = computed(() => !!(this.gen()?.result?.created?.length || this.gen()?.result?.modified?.length));
  private planTimer: any;
  private genSeen = '';
  name(path: string) { return (path ?? '').split(/[\\/]/).filter(Boolean).pop() ?? ''; }
  readonly loaded = signal(false);  // true once the first answer from the pod has been shown
  readonly env = signal<any>(null);
  readonly runs = signal<any[]>([]);
  readonly confirmDelete = signal<string[]>([]);  // the runs waiting for a yes in the popup
  readonly chosen = signal<string[]>([]);  // the runs that Select all ticked
  readonly selectable = computed<string[]>(() => this.runs().filter((r) => r.status !== 'running' && !this.deleting().includes(r.runId)).map((r) => r.runId));
  readonly picked = computed(() => this.chosen().filter((id) => this.selectable().includes(id)));
  readonly allPicked = computed(() => this.picked().length > 0 && this.picked().length === this.selectable().length);
  readonly deleteTitle = computed(() => {
    const ids = this.confirmDelete();
    const run = ids.length === 1 && this.runs().find((r) => r.runId === ids[0]);
    return run ? `Delete ${this.name(run.source)} (${run.runId})?` : `Delete ${ids.length} runs?`;
  });
  readonly data = signal<any>(null);
  readonly creating = signal(false);
  readonly sending = signal(false);
  readonly deleting = signal<string[]>([]);  // runs being deleted in the background: their button spins, nothing else waits
  readonly starting = signal(false);  // only the Start button of a new migration: Browse or Delete must not make it spin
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
      done: ['✔ done', 'passed'], kept: ['✔ done, some kept', 'waiting'], partial: ['◐ partly done', 'waiting'], todo: ['not done', 'failed'],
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
  /** One entry per page (not per step): the original page, how it looks now, and how it looked after each step. */
  readonly shotRoutes = computed<any[]>(() => {
    const titles = new Map<string, string>(this.rows().map((r: any) => [r.key, r.title]));
    const pages = new Map<string, any>();
    for (const [key, c] of Object.entries<any>(this.data()?.changes ?? {})) {
      for (const p of c?.verification?.pages ?? []) {
        const entry = pages.get(p.route) ?? { route: p.route, name: p.route === '/' ? 'Home' : p.route, before: '', steps: [] };
        if (p.before && !entry.before) entry.before = p.before;
        entry.steps.push({ key, title: titles.get(key) ?? this.title(key), image: p.image, percent: p.changedPercent, blank: !!p.blank, verdict: this.verdict(p) });
        pages.set(p.route, entry);
      }
    }
    return [...pages.values()].map((e) => ({ ...e, now: e.steps[e.steps.length - 1] }));
  });
  /** In plain words: how far a page is from the original. */
  verdict(p: { changedPercent?: number; percent?: number; blank?: boolean }): { level: 'same' | 'small' | 'big' | 'blank'; label: string; color: string } {
    const percent = p.changedPercent ?? p.percent;
    if (p.blank) return { level: 'blank', label: 'Page is blank', color: 'warning' };
    if (percent === undefined) return { level: 'same', label: 'No comparison yet', color: 'info' };
    if (percent < 1) return { level: 'same', label: 'Looks the same', color: 'success' };
    if (percent < 10) return { level: 'small', label: 'Small differences', color: 'info' };
    return { level: 'big', label: 'Looks different', color: 'warning' };
  }
  readonly shotPageTab = signal('');
  readonly shotPageItems = computed<TabItem[]>(() => this.shotRoutes().map((r) => ({ id: r.route, label: r.name, badge: ['big', 'blank'].includes(r.now.verdict.level) ? '!' : undefined })));
  readonly shotPageKey = computed(() => { const s = this.shotRoutes(); return s.some((r) => r.route === this.shotPageTab()) ? this.shotPageTab() : (s[0]?.route ?? ''); });
  readonly shotPage = computed<any>(() => this.shotRoutes().find((r) => r.route === this.shotPageKey()));
  readonly shotCount = computed(() => this.shotRoutes().length);
  readonly shotSummary = computed(() => {
    const all = this.shotRoutes();
    return { total: all.length, check: all.filter((r) => ['big', 'blank'].includes(r.now.verdict.level)).length };
  });
  readonly zoom = signal<{ src: string; title: string } | null>(null);
  // ---- every call to the AI model: what was asked, what came back and whether it passed the checks
  readonly ai = signal<{ calls: any[]; models: any[] }>({ calls: [], models: [] });
  readonly aiOnly = signal(false);  // show only the calls that did not help
  readonly aiCall = signal<{ call: any; prompt: string; answer: string } | null>(null);
  readonly aiRows = computed(() => {
    const titles = new Map(this.rows().map((r: any) => [r.key, r.title]));
    return this.ai().calls.map((c) => ({ ...c, where: titles.get(c.step) ?? (c.step ? this.title(c.step) : 'prepared ahead'), result: this.aiResult(c) }))
      .filter((c) => !this.aiOnly() || c.result.color === 'danger').reverse();
  });
  /** One word for what became of an answer: the checks decide when they have run, else what the pod did with it. */
  aiResult(c: any): { label: string; color: 'success' | 'warning' | 'danger' | 'info' } {
    if (c.verdict === 'passed') return { label: 'passed', color: 'success' };
    if (c.verdict === 'failed') return { label: 'failed checks', color: 'danger' };
    if (['failed', 'refused', 'unreadable', 'cut off', 'declined', 'stopped'].includes(c.outcome)) return { label: c.outcome, color: 'danger' };
    return { label: c.outcome, color: c.outcome === 'waiting' ? 'warning' : 'info' };
  }
  shortModel(name: string) { return name.replace(/^.*?(?=claude-)/, ''); }
  async openAi(call: any) {
    try {
      this.aiCall.set({ call, ...(await this.get(`/api/runs/${this.data().state.runId}/ai/${call.n}`)) });
    } catch { this.error.set('The text of this call was not kept (POD_AI_TRACE=0).'); }
  }
  shot(file: string, step?: string) { return `/api/runs/${this.data().state.runId}/shots/${step ? step + '/' : ''}${file}`; }
  /** The badge colour for a status word. */
  tone(status?: string): 'success' | 'warning' | 'danger' | 'info' {
    if (['passed', 'committed', 'completed', 'ready'].includes(status ?? '')) return 'success';
    if (['failed', 'rolled_back', 'rejected', 'reverted'].includes(status ?? '')) return 'danger';
    if (['waiting', 'running', 'interrupted'].includes(status ?? '')) return 'warning';
    return 'info';
  }
  readonly depColumns: TableColumn[] = [
    { key: 'package', label: 'Package' }, { key: 'required', label: 'Library needs' },
    { key: 'declared', label: 'App has' }, { key: 'status', label: 'Status' },
  ];
  /** Built once per change of the data, so the library table is not rebuilt on every check. */
  readonly depTable = computed(() => (this.data()?.dependencies?.compatibility ?? []).map((c: any) => ({ ...c, declared: c.declared || '-' })));
  readonly auditColumns: TableColumn[] = [
    { key: 'at', label: 'When' }, { key: 'event', label: 'Event' }, { key: 'what', label: 'Step' }, { key: 'by', label: 'By' },
  ];
  readonly auditTable = computed(() => (this.data()?.audit ?? []).map((a: any) => ({ ...a, what: a.step || a.gate || '' })));
  needsAi(summary?: string): boolean { return (summary ?? '').includes('AI agent'); }
  readonly failedUpgrade = computed(() => this.data()?.state.status === 'failed' && /^upgrade-/.test(this.data()?.state.current ?? ''));
  readonly log = signal('');
  readonly now = computed(() => {
    const lines = this.log().split('\n');
    const command = [...lines].reverse().find((l) => l.includes('  $ '));
    return command ? command.slice(command.indexOf('$ ')) : '';
  });
  private seen = '';
  private logFor = '';
  private logOffset = -1;
  private gateSeen = '';
  private loading = false;

  constructor() {
    // An information message goes away by itself after a few seconds (errors stay until dismissed).
    effect((onCleanup) => {
      if (!this.message()) return;
      const timer = setTimeout(() => this.message.set(''), 7000);
      onCleanup(() => clearTimeout(timer));
    });
    this.refresh();
    setInterval(() => this.refresh(), 2500);
    setInterval(() => this.pollLog(), 1500);
  }

  async refresh() {
    if (this.loading) return;
    this.loading = true;
    try {
      if (!this.env()) this.env.set(await this.get('/api/environment'));
      const list = await this.get('/api/runs');
      if (JSON.stringify(list) !== JSON.stringify(this.runs())) this.runs.set(list);
      try {  // an older pod without this feature simply has no list
        const listed = await this.get('/api/generations');
        if (JSON.stringify(listed) !== JSON.stringify(this.gens())) this.gens.set(listed);
        const open = this.gen()?.runId;
        if (open && !listed.some((g: any) => g.runId === open)) { this.gen.set(null); this.genSeen = ''; if (this.mode() === 'generate') this.genCreating.set(true); }
        else if (open && this.mode() === 'generate' && !this.genCreating()) await this.loadGen(open);
      } catch { /* the migrations still work */ }
      const shown = this.data()?.state.runId;
      if (shown && !this.runs().some((r) => r.runId === shown)) { this.data.set(null); this.seen = ""; }  // deleted, here or in another tab
      const id = this.data()?.state.runId ?? this.runs()[0]?.runId;
      if (id && !this.creating()) await this.load(id);
      if (!id) this.creating.set(true);
    } catch {
      this.error.set('Cannot reach the pod. Is it still running? Start it with start-pod.cmd.');
    } finally {
      this.loading = false;
      this.loaded.set(true);
    }
  }

  async pollLog() {
    const generating = this.mode() === 'generate';
    const id = generating ? this.gen()?.runId : this.data()?.state.runId;
    if (!id || (generating ? this.genCreating() : this.creating())) return;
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
    const same = JSON.stringify(data);
    if (same === this.seen) return;  // nothing changed: leave the page alone, so it does not flicker
    this.seen = same;
    this.data.set(data);
    if (data.state.aiUsage) {
      try { this.ai.set(await this.get(`/api/runs/${id}/ai`)); } catch { /* an older pod has no list of calls */ }
    } else this.ai.set({ calls: [], models: [] });
  }

  setMode(mode: string) {
    this.mode.set(mode === 'generate' ? 'generate' : 'migrate');
    this.message.set('');
    this.error.set('');
    if (this.mode() === 'generate' && !this.gen()) {
      if (this.gens().length) void this.openGen(this.gens()[0].runId); else this.genCreating.set(true);
    }
  }

  openGenerate() {
    this.mode.set('generate');
    this.genCreating.set(true);
    this.message.set('');
    this.error.set('');
  }

  openMigrate() {
    this.mode.set('migrate');
    this.creating.set(true);
  }

  setG(name: string, value: string) {
    this.genForm.update((f) => ({ ...f, [name]: value }));
    if (name === 'prompt') return;
    clearTimeout(this.planTimer);  // what will happen with this folder, shown a moment after typing stops
    this.planTimer = setTimeout(() => this.inspect(), 400);
  }

  async inspect() {
    const f = this.genForm();
    if (!f.folder.trim()) { this.plan.set(null); return; }
    try {
      const response = await fetch('/api/generate/inspect', { method: 'POST', headers: { 'Content-Type': 'application/json', 'X-Pod': '1' }, body: JSON.stringify(f) });
      this.plan.set(await response.json());
    } catch { this.plan.set(null); }
  }

  async browse() {
    const result = await this.post('/api/generate/pick-folder', {});
    if (result?.folder) this.setG('folder', result.folder);
  }

  async browseSource() {
    const result = await this.post('/api/generate/pick-folder', {});
    if (result?.folder) this.set('source', result.folder);
  }

  async generate() {
    const result = await this.post('/api/generate', { ...this.genForm(), images: this.formImages() });
    if (result) {
      this.formImages.set([]);
      await this.openGen(result.runId);
    }
  }

  async openGen(id: string) {
    this.mode.set('generate');
    this.genCreating.set(false);
    this.message.set('');
    this.error.set('');
    this.genSeen = '';
    await this.loadGen(id);
  }

  private async loadGen(id: string) {
    const data = await this.get(`/api/generations/${id}`);
    const same = JSON.stringify(data);
    if (same === this.genSeen && this.gen()?.runId === id) return;  // nothing changed: no redraw
    this.genSeen = same;
    this.gen.set(data);
  }

  async actGen(action: string) {
    const id = this.gen().runId;
    const result = await this.post(`/api/generations/${id}/${action}`, {});
    if (result?.message) this.message.set(result.message);
    await this.loadGen(id);
  }

  canRetryStep(index: number): boolean {
    const g = this.gen();
    if (!g || this.genWorking()) return false;
    if ((g.requests?.length ?? 1) > 1 && index < 2) return false;  // the project is set up; only generate and build repeat
    return this.genSteps().slice(0, index).every((s) => s.status === 'passed');  // an earlier stage must have passed
  }

  async retryStep(step: string) {
    const id = this.gen().runId;
    this.message.set('');
    if (await this.post(`/api/generations/${id}/retry`, { step })) {
      this.genSeen = '';
      await this.loadGen(id);
    }
  }

  async attach(files: FileList, where: 'form' | 'follow') {
    const list = where === 'form' ? this.formImages : this.followImages;
    const added: { name: string; data: string }[] = [];
    for (const file of Array.from(files ?? [])) {
      if (!/^image\/(png|jpeg|webp|gif)$/.test(file.type)) { this.error.set(`${file.name}: attach a PNG, JPG, WebP or GIF picture.`); continue; }
      if (file.size > 4_000_000) { this.error.set(`${file.name} is larger than 4 MB. Use a smaller screenshot.`); continue; }
      const data = await new Promise<string>((done) => { const reader = new FileReader(); reader.onload = () => done(String(reader.result)); reader.readAsDataURL(file); });
      added.push({ name: file.name, data });
    }
    const all = [...list(), ...added];
    if (all.length > 4) this.error.set('At most 4 pictures can be attached to one request.');
    list.set(all.slice(0, 4));
  }

  unattach(index: number, where: 'form' | 'follow') {
    (where === 'form' ? this.formImages : this.followImages).update((items) => items.filter((_, i) => i !== index));
  }

  async sendFollow() {
    const id = this.gen().runId;
    if (await this.post(`/api/generations/${id}/continue`, { prompt: this.followText(), images: this.followImages() })) {
      this.followText.set('');
      this.followImages.set([]);
      this.genSeen = '';
      await this.loadGen(id);
    }
  }

  async deleteGen(id: string) {
    this.deleting.update((l) => [...l, id]);
    try {
      if (await this.post(`/api/generations/${id}/delete`, {}, true)) {
        this.gens.set(this.gens().filter((g) => g.runId !== id));
        if (this.gen()?.runId === id) { this.gen.set(null); this.genSeen = ''; this.genCreating.set(true); }
      }
    } finally {
      this.deleting.update((l) => l.filter((x) => x !== id));
    }
  }

  pickAll(on: boolean) {
    this.chosen.set(on ? this.selectable() : []);
  }

  async deleteRuns() {
    const ids = this.confirmDelete();
    this.confirmDelete.set([]);
    if (!ids.length) return;
    this.deleting.update((l) => [...l, ...ids]);  // in the background: the page stays usable while the files are removed
    try {
      const result = await this.post('/api/delete-runs', { runIds: ids }, true);
      if (!result) return;
      this.chosen.update((list) => list.filter((id) => !ids.includes(id)));
      await this.afterDelete(result.message);
    } finally {
      this.deleting.update((l) => l.filter((id) => !ids.includes(id)));
    }
  }

  private async afterDelete(message: string) {
    this.message.set(message);
    this.runs.set(await this.get('/api/runs'));
    if (!this.runs().some((r) => r.runId === this.data()?.state.runId)) {
      { this.data.set(null); this.seen = ""; }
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
    this.starting.set(true);
    try {
      const result = await this.post('/api/runs', this.form());
      if (result) await this.open(result.runId);
    } finally {
      this.starting.set(false);
    }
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

  private async post(url: string, body: object, background = false) {
    if (!background) this.sending.set(true);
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
      if (!background) this.sending.set(false);
    }
  }
}

document.head.appendChild(Object.assign(document.createElement('style'), { textContent: contentCss }));  // the same rules for the page itself
bootstrapApplication(App, { providers: [provideZonelessChangeDetection()] });
