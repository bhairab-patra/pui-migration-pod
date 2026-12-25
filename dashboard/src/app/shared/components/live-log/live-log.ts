import { Component, inject, input } from '@angular/core';
import { CardComponent } from '@solifi/platform-ui-lib';
import { contentCss } from '../../../shared/styles/content.css';
import { LiveLogStore } from '../../../state/live-log.store';

/** The live output of a run, with the command that is running now. */
@Component({
  selector: 'app-live-log',
  imports: [CardComponent],
  templateUrl: './live-log.html',
  host: { style: 'display: contents' },  // adds no box of its own, so the page layout stays the same
})
export class LiveLog {
  protected readonly log = inject(LiveLogStore);
  protected readonly css = contentCss;

  readonly runId = input.required<string>();
  readonly command = input('');
}
