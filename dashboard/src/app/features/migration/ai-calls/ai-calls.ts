import { DecimalPipe } from '@angular/common';
import { Component, inject, input } from '@angular/core';
import { BadgeComponent, ButtonComponent, CardComponent, PuiCheckboxComponent } from '@solifi/platform-ui-lib';
import { contentCss } from '../../../shared/styles/content.css';
import { shortModel } from '../../../shared/utils/format';
import { AiCallsStore } from '../../../state/ai-calls.store';
import { MigrationStore } from '../../../state/migration.store';

/** Every question sent to the AI model, and what became of its answer. */
@Component({
  selector: 'app-ai-calls',
  imports: [BadgeComponent, ButtonComponent, CardComponent, PuiCheckboxComponent, DecimalPipe],
  templateUrl: './ai-calls.html',
  host: { style: 'display: contents' },  // adds no box of its own, so the page layout stays the same
})
export class AiCalls {
  protected readonly migration = inject(MigrationStore);
  protected readonly aiCalls = inject(AiCallsStore);
  readonly run = input.required<any>();
  protected readonly css = contentCss;
  protected readonly shortModel = shortModel;
}
