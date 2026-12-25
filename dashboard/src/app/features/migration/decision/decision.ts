import { Component, inject, input } from '@angular/core';
import { ButtonComponent, CardComponent } from '@solifi/platform-ui-lib';
import { contentCss } from '../../../shared/styles/content.css';
import { FeedbackStore } from '../../../state/feedback.store';
import { MigrationStore } from '../../../state/migration.store';
import { MigrationView } from '../../../state/migration.view';
import { ChangeReview } from './change-review/change-review';
import { PlanChoices } from './plan-choices/plan-choices';

/** The question the run is waiting on, and the buttons that answer it. */
@Component({
  selector: 'app-decision',
  imports: [ButtonComponent, CardComponent, ChangeReview, PlanChoices],
  templateUrl: './decision.html',
  host: { style: 'display: contents' },  // adds no box of its own, so the page layout stays the same
})
export class Decision {
  protected readonly feedback = inject(FeedbackStore);
  protected readonly migration = inject(MigrationStore);
  protected readonly view = inject(MigrationView);
  readonly gate = input.required<any>();
  readonly run = input.required<any>();
  protected readonly css = contentCss;
}
