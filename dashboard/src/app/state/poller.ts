import { Injectable, inject } from '@angular/core';
import { AppStore } from './app.store';
import { FeedbackStore } from './feedback.store';
import { GenerationStore } from './generation.store';
import { LiveLogStore } from './live-log.store';
import { MigrationStore } from './migration.store';

/** Keeps the page up to date: asks the pod for news every few seconds. */
@Injectable({ providedIn: 'root' })
export class Poller {
  private readonly app = inject(AppStore);
  private readonly feedback = inject(FeedbackStore);
  private readonly generation = inject(GenerationStore);
  private readonly log = inject(LiveLogStore);
  private readonly migration = inject(MigrationStore);
  private loading = false;

  start() {
    this.refresh();
    setInterval(() => this.refresh(), 2500);
    setInterval(() => this.log.poll(), 1500);
  }

  private async refresh() {
    if (this.loading) return;
    this.loading = true;
    try {
      await this.app.loadEnvironment();
      await this.migration.refreshList();
      // An older pod without New UI generate simply has no list: the migrations still work.
      try { await this.generation.refresh(); } catch { /* nothing to show */ }
      await this.migration.refreshOpen();
    } catch {
      this.feedback.error.set('Cannot reach the pod. Is it still running? Start it with start-pod.cmd.');
    } finally {
      this.loading = false;
      this.app.loaded.set(true);
    }
  }
}
