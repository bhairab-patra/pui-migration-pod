import { Injectable, computed, inject, signal } from '@angular/core';
import { PodApi } from '../core/api/pod-api';
import { AppStore } from './app.store';
import { GenerationStore } from './generation.store';
import { MigrationStore } from './migration.store';

/** The live output of the run that is open. Only the new part is fetched each time. */
@Injectable({ providedIn: 'root' })
export class LiveLogStore {
  private readonly api = inject(PodApi);
  private readonly app = inject(AppStore);
  private readonly generation = inject(GenerationStore);
  private readonly migration = inject(MigrationStore);

  readonly text = signal('');
  /** The last command in the log. */
  readonly command = computed(() => {
    const lines = this.text().split('\n');
    const command = [...lines].reverse().find((l) => l.includes('  $ '));
    return command ? command.slice(command.indexOf('$ ')) : '';
  });
  private runId = '';
  private offset = -1;

  async poll() {
    const generating = this.app.mode() === 'generate';
    const id = generating ? this.generation.current()?.runId : this.migration.data()?.state.runId;
    if (!id || (generating ? this.generation.creating() : this.migration.creating())) return;
    if (id !== this.runId) {
      this.runId = id;
      this.offset = -1;
      this.text.set('');
    }
    try {
      const part = await this.api.get(`/api/runs/${id}/log?offset=${this.offset}`);
      if (id !== this.runId || (part.offset === this.offset && !part.text)) return;
      const box = document.getElementById('livelog');
      const atEnd = !box || box.scrollHeight - box.scrollTop - box.clientHeight < 40;
      this.offset = part.offset;
      this.text.update((text) => (text + part.text).slice(-300_000));
      if (atEnd) setTimeout(() => { const b = document.getElementById('livelog'); if (b) b.scrollTop = b.scrollHeight; });
    } catch { /* the next poll tries again */ }
  }
}
