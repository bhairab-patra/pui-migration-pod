import { Component, input } from '@angular/core';
import { BadgeComponent, CardComponent } from '@solifi/platform-ui-lib';
import { contentCss } from '../../../shared/styles/content.css';

/** Everything that was asked for in this task. */
@Component({
  selector: 'app-generation-requests',
  imports: [BadgeComponent, CardComponent],
  templateUrl: './generation-requests.html',
  host: { style: 'display: contents' },  // adds no box of its own, so the page layout stays the same
})
export class GenerationRequests {
  readonly run = input.required<any>();
  protected readonly css = contentCss;
}
