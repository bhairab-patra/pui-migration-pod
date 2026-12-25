import { Injectable, computed, inject, signal } from '@angular/core';
import { PodApi } from '../core/api/pod-api';
import { GenerationForm, Picture } from '../core/models';
import { AppStore } from './app.store';
import { FeedbackStore } from './feedback.store';

/** New UI generate: the list, the one that is open, and everything the user can do with it. */
@Injectable({ providedIn: 'root' })
export class GenerationStore {
  private readonly api = inject(PodApi);
  private readonly app = inject(AppStore);
  private readonly feedback = inject(FeedbackStore);

  readonly list = signal<any[]>([]);
  readonly current = signal<any>(null);  // the open generation, exactly as the pod sent it
  readonly creating = signal(false);  // the Generate a new UI form is open
  readonly form = signal<GenerationForm>({ folder: '', tech: 'angular', name: '', prompt: '' });
  readonly formImages = signal<Picture[]>([]);
  readonly followText = signal('');
  readonly followImages = signal<Picture[]>([]);
  readonly plan = signal<any>(null);  // what will happen with the chosen folder
  private planTimer: any;
  private seen = '';

  readonly steps = computed(() => Object.entries<any>(this.current()?.steps ?? {}).map(([key, s]) => ({ key, ...s })));
  readonly percent = computed(() => {
    const g = this.current();
    if (!g) return 0;
    const done = this.steps().filter((s) => s.status === 'passed').length;
    return g.status === 'completed' ? 100 : Math.round((done / Math.max(1, this.steps().length)) * 100);
  });
  readonly working = computed(() => this.current()?.status === 'running');
  readonly hasFiles = computed(() => !!(this.current()?.result?.created?.length || this.current()?.result?.modified?.length));

  // ---- keeping up with the pod (called by the poller)
  async refresh() {
    const listed = await this.api.get('/api/generations');
    if (JSON.stringify(listed) !== JSON.stringify(this.list())) this.list.set(listed);
    const open = this.current()?.runId;
    if (open && !listed.some((g: any) => g.runId === open)) {
      this.close();
      if (this.app.mode() === 'generate') this.creating.set(true);
    } else if (open && this.app.mode() === 'generate' && !this.creating()) await this.load(open);
  }

  // ---- opening a generation
  async open(id: string) {
    this.app.mode.set('generate');
    this.creating.set(false);
    this.feedback.clear();
    this.seen = '';
    await this.load(id);
  }

  openForm() {
    this.app.mode.set('generate');
    this.creating.set(true);
    this.feedback.clear();
  }

  /** When the tab is opened and nothing is shown yet: the newest one, or the form. */
  openFirst() {
    if (this.current()) return;
    if (this.list().length) void this.open(this.list()[0].runId); else this.creating.set(true);
  }

  private async load(id: string) {
    const data = await this.api.get(`/api/generations/${id}`);
    const same = JSON.stringify(data);
    if (same === this.seen && this.current()?.runId === id) return;  // nothing changed: no redraw
    this.seen = same;
    this.current.set(data);
  }

  private close() {
    this.current.set(null);
    this.seen = '';
  }

  // ---- the form
  setField(name: string, value: string) {
    this.form.update((f) => ({ ...f, [name]: value }));
    if (name === 'prompt') return;
    clearTimeout(this.planTimer);  // what will happen with this folder, shown a moment after typing stops
    this.planTimer = setTimeout(() => this.inspect(), 400);
  }

  private async inspect() {
    const f = this.form();
    if (!f.folder.trim()) { this.plan.set(null); return; }
    try {
      this.plan.set(await this.api.ask('/api/generate/inspect', f));
    } catch { this.plan.set(null); }
  }

  async browse() {
    const result = await this.api.post('/api/generate/pick-folder', {});
    if (result?.folder) this.setField('folder', result.folder);
  }

  async generate() {
    const result = await this.api.post('/api/generate', { ...this.form(), images: this.formImages() });
    if (result) {
      this.formImages.set([]);
      await this.open(result.runId);
    }
  }

  // ---- the open generation
  async act(action: 'stop' | 'undo') {
    const id = this.current().runId;
    const result = await this.api.post(`/api/generations/${id}/${action}`, {});
    if (result?.message) this.feedback.message.set(result.message);
    await this.load(id);
  }

  canRetryStep(index: number): boolean {
    const g = this.current();
    if (!g || this.working()) return false;
    if ((g.requests?.length ?? 1) > 1 && index < 2) return false;  // the project is set up; only generate and build repeat
    return this.steps().slice(0, index).every((s) => s.status === 'passed');  // an earlier stage must have passed
  }

  async retryStep(step: string) {
    const id = this.current().runId;
    this.feedback.message.set('');
    if (await this.api.post(`/api/generations/${id}/retry`, { step })) {
      this.seen = '';
      await this.load(id);
    }
  }

  async sendFollow() {
    const id = this.current().runId;
    if (await this.api.post(`/api/generations/${id}/continue`, { prompt: this.followText(), images: this.followImages() })) {
      this.followText.set('');
      this.followImages.set([]);
      this.seen = '';
      await this.load(id);
    }
  }

  async remove(id: string) {
    this.app.markDeleting([id]);
    try {
      if (await this.api.post(`/api/generations/${id}/delete`, {}, true)) {
        this.list.set(this.list().filter((g) => g.runId !== id));
        if (this.current()?.runId === id) { this.close(); this.creating.set(true); }
      }
    } finally {
      this.app.unmarkDeleting([id]);
    }
  }
}
