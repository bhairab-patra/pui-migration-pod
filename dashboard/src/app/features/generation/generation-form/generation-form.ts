import { Component, inject } from '@angular/core';
import { BadgeComponent, ButtonComponent, CardComponent, PuiInputComponent, PuiSelectComponent, PuiTextareaComponent } from '@solifi/platform-ui-lib';
import { PictureAttach } from '../../../shared/components/picture-attach/picture-attach';
import { contentCss } from '../../../shared/styles/content.css';
import { AppStore } from '../../../state/app.store';
import { FeedbackStore } from '../../../state/feedback.store';
import { GenerationStore } from '../../../state/generation.store';

/** The Generate a new UI form. */
@Component({
  selector: 'app-generation-form',
  imports: [BadgeComponent, ButtonComponent, CardComponent, PuiInputComponent, PuiSelectComponent, PuiTextareaComponent, PictureAttach],
  templateUrl: './generation-form.html',
  host: { style: 'display: contents' },  // adds no box of its own, so the page layout stays the same
})
export class GenerationForm {
  protected readonly app = inject(AppStore);
  protected readonly feedback = inject(FeedbackStore);
  protected readonly generation = inject(GenerationStore);
  protected readonly css = contentCss;

  protected readonly techOptions = [{ label: 'Angular', value: 'angular' }, { label: 'React (Vite)', value: 'react' }, { label: 'Plain HTML', value: 'html' }];
}
