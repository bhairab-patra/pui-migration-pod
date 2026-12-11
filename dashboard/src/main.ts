import { Component, computed, signal, provideZonelessChangeDetection } from '@angular/core';
import { bootstrapApplication } from '@angular/platform-browser';
import { ButtonComponent, PuiCheckboxComponent, PuiInputComponent } from '@solifi/platform-ui-lib';

const STEP_NAMES: Record<string, string> = {
  'switch-library': 'Switch library',
  clone: 'Copy the app', discovery: 'Detect technology', analyse: 'Check dependencies and scan UI',
  prepare: 'Install and take baseline', library: 'Add the UI library',
};

@Component({
  selector: 'app-root',
  imports: [ButtonComponent, PuiCheckboxComponent, PuiInputComponent],
  templateUrl: './app.html',
})
class App {
  readonly env = signal<any>(null);
  readonly runs = signal<any[]>([]);
  readonly data = signal<any>(null);
  readonly creating = signal(false);
  readonly sending = signal(false);
  readonly error = signal('');
  readonly message = signal('');
  readonly selected = signal<string[]>([]);
  readonly form = signal({ source: '', branch: '', appDir: '', audit: true, allowAi: false });

  readonly steps = computed(() => Object.entries<any>(this.data()?.state.steps ?? {}));
  readonly gate = computed(() => (this.data()?.state.status === 'waiting' ? this.data().state.gate : null));
  readonly change = computed(() => {
    const gate = this.gate();
    return gate?.step ? this.data().changes[gate.step] : null;
  });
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

  decide(approved: boolean) {
    return this.act('decision', { approved, selection: this.selected() });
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
