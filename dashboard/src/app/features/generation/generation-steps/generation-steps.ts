import { Component, inject, input } from '@angular/core';
import { BadgeComponent, ButtonComponent, CardComponent } from '@solifi/platform-ui-lib';
import { contentCss } from '../../../shared/styles/content.css';
import { tone } from '../../../shared/utils/format';
import { FeedbackStore } from '../../../state/feedback.store';
import { GenerationStore } from '../../../state/generation.store';

/** The steps of a generation, each with Retry. */
@Component({
  selector: 'app-generation-steps',
  imports: [BadgeComponent, ButtonComponent, CardComponent],
  templateUrl: './generation-steps.html',
  host: { style: 'display: contents' },  // adds no box of its own, so the page layout stays the same
})
export class GenerationSteps {
  protected readonly feedback = inject(FeedbackStore);
  protected readonly generation = inject(GenerationStore);
  readonly run = input.required<any>();
  protected readonly css = contentCss;
  protected readonly tone = tone;
}
