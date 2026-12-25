import { Component, inject } from '@angular/core';
import { ModalComponent } from '@solifi/platform-ui-lib';
import { ScreenshotsStore } from '../../../state/screenshots.store';

/** A screenshot shown large. */
@Component({
  selector: 'app-screenshot-zoom',
  imports: [ModalComponent],
  templateUrl: './screenshot-zoom.html',
  host: { style: 'display: contents' },  // adds no box of its own, so the page layout stays the same
})
export class ScreenshotZoom {
  protected readonly shots = inject(ScreenshotsStore);
}
