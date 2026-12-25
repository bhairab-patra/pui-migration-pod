import { Component, inject } from '@angular/core';
import { LiveLog } from '../../shared/components/live-log/live-log';
import { GenerationStore } from '../../state/generation.store';
import { LiveLogStore } from '../../state/live-log.store';
import { FollowUp } from './follow-up/follow-up';
import { GenerationForm } from './generation-form/generation-form';
import { GenerationProgress } from './generation-progress/generation-progress';
import { GenerationRequests } from './generation-requests/generation-requests';
import { GenerationResult } from './generation-result/generation-result';
import { GenerationSteps } from './generation-steps/generation-steps';

/** The work area for New UI generate: the form, or the cards of the generation that is open. */
@Component({
  selector: 'app-generation-page',
  imports: [FollowUp, GenerationForm, GenerationProgress, GenerationRequests, GenerationResult, GenerationSteps, LiveLog],
  templateUrl: './generation-page.html',
  host: { style: 'display: contents' },  // adds no box of its own, so the page layout stays the same
})
export class GenerationPage {
  protected readonly log = inject(LiveLogStore);
  protected readonly generation = inject(GenerationStore);
}
