import { Injectable, computed, inject, signal } from '@angular/core';
import { PodApi } from '../core/api/pod-api';
import { folderName } from '../shared/utils/format';
import { AppStore } from './app.store';
import { FeedbackStore } from './feedback.store';
import { MigrationStore } from './migration.store';

/** Select all, and deleting one or many migrations after a yes in the popup. */
@Injectable({ providedIn: 'root' })
export class RunSelectionStore {
  private readonly api = inject(PodApi);
  private readonly app = inject(AppStore);
  private readonly feedback = inject(FeedbackStore);
  private readonly migration = inject(MigrationStore);

  readonly toConfirm = signal<string[]>([]);  // the runs waiting for a yes in the popup
  private readonly chosen = signal<string[]>([]);  // the runs that Select all ticked
  readonly selectable = computed<string[]>(() =>
    this.migration.runs().filter((r) => r.status !== 'running' && !this.app.deleting().includes(r.runId)).map((r) => r.runId));
  readonly picked = computed(() => this.chosen().filter((id) => this.selectable().includes(id)));
  readonly allPicked = computed(() => this.picked().length > 0 && this.picked().length === this.selectable().length);
  readonly title = computed(() => {
    const ids = this.toConfirm();
    const run = ids.length === 1 && this.migration.runs().find((r) => r.runId === ids[0]);
    return run ? `Delete ${folderName(run.source)} (${run.runId})?` : `Delete ${ids.length} runs?`;
  });

  pickAll(on: boolean) {
    this.chosen.set(on ? this.selectable() : []);
  }

  async deleteConfirmed() {
    const ids = this.toConfirm();
    this.toConfirm.set([]);
    if (!ids.length) return;
    this.app.markDeleting(ids);  // in the background: the page stays usable while the files are removed
    try {
      const result = await this.api.post('/api/delete-runs', { runIds: ids }, true);
      if (!result) return;
      this.chosen.update((list) => list.filter((id) => !ids.includes(id)));
      this.feedback.message.set(result.message);
      await this.migration.reloadAfterDelete();
    } finally {
      this.app.unmarkDeleting(ids);
    }
  }
}
