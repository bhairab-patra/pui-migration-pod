import { DecimalPipe } from '@angular/common';
import { Component, inject, input } from '@angular/core';
import { BadgeComponent, ButtonComponent, CardComponent, UploadProgressComponent } from '@solifi/platform-ui-lib';
import { contentCss } from '../../../shared/styles/content.css';
import { barCss, barBusyCss } from '../../../shared/styles/progress-bar.css';
import { folderName, tone } from '../../../shared/utils/format';
import { FeedbackStore } from '../../../state/feedback.store';
import { GenerationStore } from '../../../state/generation.store';

/** The bar at the top of a generation, with Stop and Undo. */
@Component({
  selector: 'app-generation-progress',
  imports: [BadgeComponent, ButtonComponent, CardComponent, UploadProgressComponent, DecimalPipe],
  templateUrl: './generation-progress.html',
  host: { style: 'display: contents' },  // adds no box of its own, so the page layout stays the same
})
export class GenerationProgress {
  protected readonly feedback = inject(FeedbackStore);
  protected readonly generation = inject(GenerationStore);
  readonly run = input.required<any>();
  protected readonly css = contentCss;
  protected readonly barCss = barCss;
  protected readonly barBusyCss = barBusyCss;
  protected readonly folderName = folderName;
  protected readonly tone = tone;
}
