import { Component, inject } from '@angular/core';
import { ButtonComponent, CardComponent, PuiTextareaComponent } from '@solifi/platform-ui-lib';
import { PictureAttach } from '../../../shared/components/picture-attach/picture-attach';
import { contentCss } from '../../../shared/styles/content.css';
import { AppStore } from '../../../state/app.store';
import { FeedbackStore } from '../../../state/feedback.store';
import { GenerationStore } from '../../../state/generation.store';

/** Ask for a change to the UI that was written. */
@Component({
  selector: 'app-follow-up',
  imports: [ButtonComponent, CardComponent, PuiTextareaComponent, PictureAttach],
  templateUrl: './follow-up.html',
  host: { style: 'display: contents' },  // adds no box of its own, so the page layout stays the same
})
export class FollowUp {
  protected readonly app = inject(AppStore);
  protected readonly feedback = inject(FeedbackStore);
  protected readonly generation = inject(GenerationStore);
  protected readonly css = contentCss;
}
