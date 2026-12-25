import { Injectable, inject, signal } from '@angular/core';
import { PodApi } from '../core/api/pod-api';
import { AiCalls, MigrationForm } from '../core/models';
import { AppStore } from './app.store';
import { FeedbackStore } from './feedback.store';

/** The migrations: the list, the one that is open, and everything the user can do with it. */
@Injectable({ providedIn: 'root' })
export class MigrationStore {
  private readonly api = inject(PodApi);
  private readonly app = inject(AppStore);
  private readonly feedback = inject(FeedbackStore);

  readonly runs = signal<any[]>([]);
  readonly data = signal<any>(null);  // the open run, exactly as the pod sent it
  readonly ai = signal<AiCalls>({ calls: [], models: [] });
  readonly creating = signal(false);  // the New migration form is open
  readonly starting = signal(false);  // only the Start button of a new migration: Browse or Delete must not make it spin
  readonly form = signal<MigrationForm>({ source: '', branch: '', appDir: '', audit: true, allowAi: false });
  readonly selected = signal<string[]>([]);  // the parts of the plan that are ticked
  private seen = '';
  private gateSeen = '';

  // ---- keeping up with the pod (called by the poller)
  async refreshList() {
    const list = await this.api.get('/api/runs');
    if (JSON.stringify(list) !== JSON.stringify(this.runs())) this.runs.set(list);
  }

  async refreshOpen() {
    const shown = this.data()?.state.runId;
    if (shown && !this.runs().some((r) => r.runId === shown)) this.close();  // deleted, here or in another tab
    const id = this.data()?.state.runId ?? this.runs()[0]?.runId;
    if (id && !this.creating()) await this.load(id);
    if (!id) this.creating.set(true);
  }

  // ---- opening a run
  async open(id: string) {
    this.creating.set(false);
    this.feedback.clear();
    await this.load(id);
  }

  openForm() {
    this.app.mode.set('migrate');
    this.creating.set(true);
  }

  private async load(id: string) {
    const data = await this.api.get(`/api/runs/${id}`);
    const gate = data.state.gate;
    const key = gate ? `${id}:${gate.kind}` : '';
    if (gate?.kind === 'plan' && key !== this.gateSeen) this.selected.set(gate.options.map((o: any) => o.type));
    this.gateSeen = key;
    const same = JSON.stringify(data);
    if (same === this.seen) return;  // nothing changed: leave the page alone, so it does not flicker
    this.seen = same;
    this.data.set(data);
    if (data.state.aiUsage) {
      try { this.ai.set(await this.api.get(`/api/runs/${id}/ai`)); } catch { /* an older pod has no list of calls */ }
    } else this.ai.set({ calls: [], models: [] });
  }

  private close() {
    this.data.set(null);
    this.seen = '';
  }

  /** After a delete: the list again, and another run when the open one is gone. */
  async reloadAfterDelete() {
    this.runs.set(await this.api.get('/api/runs'));
    if (!this.runs().some((r) => r.runId === this.data()?.state.runId)) {
      this.close();
      if (this.runs().length) await this.load(this.runs()[0].runId);
      else this.creating.set(true);
    }
  }

  // ---- the New migration form
  setField(name: string, value: string | boolean) {
    this.form.update((f) => ({ ...f, [name]: value }));
  }

  async browse() {
    const result = await this.api.post('/api/generate/pick-folder', {});
    if (result?.folder) this.setField('source', result.folder);
  }

  async start() {
    this.starting.set(true);
    try {
      const result = await this.api.post('/api/runs', this.form());
      if (result) await this.open(result.runId);
    } finally {
      this.starting.set(false);
    }
  }

  // ---- the open run
  async act(action: string, body: object = {}) {
    const id = this.data().state.runId;
    const result = await this.api.post(`/api/runs/${id}/${action}`, body);
    if (result?.message) this.feedback.message.set(result.message);
    await this.load(id);
  }

  /** The Start button of an open run: go on after a pause, try again after a failure, or migrate what is left. */
  goOn() {
    const state = this.data().state;
    if (state.status === 'running') return this.act('continue');
    if (state.status === 'failed' || state.status === 'interrupted') return this.act('resume');
    return this.act('remaining');
  }

  stop() {
    return this.data().state.status === 'waiting' ? this.act('decision', { approved: false, stop: true }) : this.act('stop');
  }

  decide(approved: boolean, all = false) {
    return this.act('decision', { approved, selection: this.selected(), all });
  }

  toggle(type: string, on: boolean) {
    this.selected.update((list) => (on ? [...list, type] : list.filter((t) => t !== type)));
  }
}
