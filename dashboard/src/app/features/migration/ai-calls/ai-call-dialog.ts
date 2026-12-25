import { Component, inject } from '@angular/core';
import { ModalComponent } from '@solifi/platform-ui-lib';
import { contentCss } from '../../../shared/styles/content.css';
import { shortModel } from '../../../shared/utils/format';
import { AiCallsStore } from '../../../state/ai-calls.store';

/** The prompt and the answer of one call. */
@Component({
  selector: 'app-ai-call-dialog',
  imports: [ModalComponent],
  templateUrl: './ai-call-dialog.html',
  host: { style: 'display: contents' },  // adds no box of its own, so the page layout stays the same
})
export class AiCallDialog {
  protected readonly aiCalls = inject(AiCallsStore);
  protected readonly css = contentCss;
  protected readonly shortModel = shortModel;
}
