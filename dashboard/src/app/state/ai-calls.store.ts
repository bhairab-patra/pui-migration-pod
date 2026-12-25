import { Injectable, computed, inject, signal } from '@angular/core';
import { PodApi } from '../core/api/pod-api';
import { OpenedAiCall } from '../core/models';
import { stepTitle } from '../shared/utils/steps';
import { aiVerdict } from '../shared/utils/verdicts';
import { FeedbackStore } from './feedback.store';
import { MigrationStore } from './migration.store';
import { MigrationView } from './migration.view';

/** Every call to the AI model: what was asked, what came back and whether it passed the checks. */
@Injectable({ providedIn: 'root' })
export class AiCallsStore {
  private readonly api = inject(PodApi);
  private readonly feedback = inject(FeedbackStore);
  private readonly migration = inject(MigrationStore);
  private readonly view = inject(MigrationView);

  readonly onlyUnhelpful = signal(false);  // show only the calls that did not help
  readonly opened = signal<OpenedAiCall | null>(null);
  readonly rows = computed(() => {
    const titles = this.view.titles();
    return this.migration.ai().calls.map((c) => ({ ...c, where: titles.get(c.step) ?? (c.step ? stepTitle(c.step) : 'prepared ahead'), result: aiVerdict(c) }))
      .filter((c) => !this.onlyUnhelpful() || c.result.color === 'danger').reverse();
  });

  async open(call: any) {
    try {
      this.opened.set({ call, ...(await this.api.get(`/api/runs/${this.migration.data().state.runId}/ai/${call.n}`)) });
    } catch { this.feedback.error.set('The text of this call was not kept (POD_AI_TRACE=0).'); }
  }
}
