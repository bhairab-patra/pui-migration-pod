import { Component, input } from '@angular/core';
import { BadgeComponent, CardComponent } from '@solifi/platform-ui-lib';
import { contentCss } from '../../../shared/styles/content.css';

/** The files that were written, how to run them, and the AI agent's notes. */
@Component({
  selector: 'app-generation-result',
  imports: [BadgeComponent, CardComponent],
  templateUrl: './generation-result.html',
  host: { style: 'display: contents' },  // adds no box of its own, so the page layout stays the same
})
export class GenerationResult {
  readonly run = input.required<any>();
  protected readonly css = contentCss;
}
