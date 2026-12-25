import { Component, inject } from '@angular/core';
import { BadgeComponent, ButtonComponent, CardComponent, PuiTabsComponent } from '@solifi/platform-ui-lib';
import { contentCss } from '../../../shared/styles/content.css';
import { ScreenshotsStore } from '../../../state/screenshots.store';

/** Does every page still look right? Before and after, page by page. */
@Component({
  selector: 'app-screenshots',
  imports: [BadgeComponent, ButtonComponent, CardComponent, PuiTabsComponent],
  templateUrl: './screenshots.html',
  host: { style: 'display: contents' },  // adds no box of its own, so the page layout stays the same
})
export class Screenshots {
  protected readonly shots = inject(ScreenshotsStore);
  protected readonly css = contentCss;
}
