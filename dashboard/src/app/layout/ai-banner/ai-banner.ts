import { Component, inject } from '@angular/core';
import { CardComponent } from '@solifi/platform-ui-lib';
import { contentCss } from '../../shared/styles/content.css';
import { AppStore } from '../../state/app.store';

/** The warning under the header when the AI agent cannot be used. */
@Component({
  selector: 'app-ai-banner',
  imports: [CardComponent],
  templateUrl: './ai-banner.html',
  host: { style: 'display: contents' },  // adds no box of its own, so the page layout stays the same
})
export class AiBanner {
  protected readonly app = inject(AppStore);
  protected readonly css = contentCss;
}
