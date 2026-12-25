import { Injectable, inject, signal } from '@angular/core';
import { PodApi } from '../core/api/pod-api';
import { Mode } from '../core/models';

/** What the whole page shares: the pod's environment, which half is open, and the runs being deleted. */
@Injectable({ providedIn: 'root' })
export class AppStore {
  private readonly api = inject(PodApi);

  readonly loaded = signal(false);  // true once the first answer from the pod has been shown
  readonly env = signal<any>(null);
  readonly mode = signal<Mode>('migrate');
  readonly help = signal(false);
  readonly deleting = signal<string[]>([]);  // runs being deleted in the background: their button spins, nothing else waits

  async loadEnvironment() {
    if (!this.env()) this.env.set(await this.api.get('/api/environment'));
  }

  markDeleting(ids: string[]) {
    this.deleting.update((list) => [...list, ...ids]);
  }

  unmarkDeleting(ids: string[]) {
    this.deleting.update((list) => list.filter((id) => !ids.includes(id)));
  }
}
