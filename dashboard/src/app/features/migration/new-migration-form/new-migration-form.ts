import { Component, inject } from '@angular/core';
import { ButtonComponent, CardComponent, PuiCheckboxComponent, PuiInputComponent, TooltipComponent } from '@solifi/platform-ui-lib';
import { equalCardCss } from '../../../shared/styles/card.css';
import { contentCss } from '../../../shared/styles/content.css';
import { AppStore } from '../../../state/app.store';
import { FeedbackStore } from '../../../state/feedback.store';
import { MigrationStore } from '../../../state/migration.store';

/** The New migration form. */
@Component({
  selector: 'app-new-migration-form',
  imports: [ButtonComponent, CardComponent, PuiCheckboxComponent, PuiInputComponent, TooltipComponent],
  templateUrl: './new-migration-form.html',
  host: { style: 'display: contents' },  // adds no box of its own, so the page layout stays the same
})
export class NewMigrationForm {
  protected readonly app = inject(AppStore);
  protected readonly feedback = inject(FeedbackStore);
  protected readonly migration = inject(MigrationStore);
  protected readonly css = contentCss;
  protected readonly formCss = equalCardCss;
}
