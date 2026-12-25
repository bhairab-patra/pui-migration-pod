import { Component, inject, input } from '@angular/core';
import { BadgeComponent, ButtonComponent, CardComponent, UploadProgressComponent } from '@solifi/platform-ui-lib';
import { contentCss } from '../../../shared/styles/content.css';
import { barCss, barBusyCss } from '../../../shared/styles/progress-bar.css';
import { tone } from '../../../shared/utils/format';
import { FeedbackStore } from '../../../state/feedback.store';
import { MigrationStore } from '../../../state/migration.store';
import { MigrationView } from '../../../state/migration.view';

/** How much of each file is on the library, and what is left. */
@Component({
  selector: 'app-file-status',
  imports: [BadgeComponent, ButtonComponent, CardComponent, UploadProgressComponent],
  templateUrl: './file-status.html',
  host: { style: 'display: contents' },  // adds no box of its own, so the page layout stays the same
})
export class FileStatus {
  protected readonly feedback = inject(FeedbackStore);
  protected readonly migration = inject(MigrationStore);
  protected readonly view = inject(MigrationView);
  readonly coverage = input.required<any>();
  protected readonly css = contentCss;
  protected readonly barCss = barCss;
  protected readonly barBusyCss = barBusyCss;
  protected readonly tone = tone;
}
