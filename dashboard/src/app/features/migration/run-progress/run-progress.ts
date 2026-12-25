import { DecimalPipe } from '@angular/common';
import { Component, inject, input } from '@angular/core';
import { BadgeComponent, ButtonComponent, CardComponent, UploadProgressComponent } from '@solifi/platform-ui-lib';
import { contentCss } from '../../../shared/styles/content.css';
import { barCss, barBusyCss } from '../../../shared/styles/progress-bar.css';
import { tone } from '../../../shared/utils/format';
import { AppStore } from '../../../state/app.store';
import { FeedbackStore } from '../../../state/feedback.store';
import { MigrationStore } from '../../../state/migration.store';
import { MigrationView } from '../../../state/migration.view';

/** The bar at the top of a run, with Start, Pause and Stop. */
@Component({
  selector: 'app-run-progress',
  imports: [BadgeComponent, ButtonComponent, CardComponent, UploadProgressComponent, DecimalPipe],
  templateUrl: './run-progress.html',
  host: { style: 'display: contents' },  // adds no box of its own, so the page layout stays the same
})
export class RunProgress {
  protected readonly app = inject(AppStore);
  protected readonly feedback = inject(FeedbackStore);
  protected readonly migration = inject(MigrationStore);
  protected readonly view = inject(MigrationView);
  readonly run = input.required<any>();
  protected readonly css = contentCss;
  protected readonly barCss = barCss;
  protected readonly barBusyCss = barBusyCss;
  protected readonly tone = tone;
}
