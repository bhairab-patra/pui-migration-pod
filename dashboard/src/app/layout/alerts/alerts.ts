import { Component, inject } from '@angular/core';
import { FeedbackStore } from '../../state/feedback.store';

/** The messages at the top right. */
@Component({
  selector: 'app-alerts',
  templateUrl: './alerts.html',
  host: { style: 'display: contents' },  // adds no box of its own, so the page layout stays the same
})
export class Alerts {
  protected readonly feedback = inject(FeedbackStore);
}
