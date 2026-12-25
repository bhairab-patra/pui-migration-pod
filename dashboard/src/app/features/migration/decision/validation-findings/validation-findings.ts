import { Component, input } from '@angular/core';
import { BadgeComponent } from '@solifi/platform-ui-lib';

/** What the validation agent proved, lost or could not try. */
@Component({
  selector: 'app-validation-findings',
  imports: [BadgeComponent],
  templateUrl: './validation-findings.html',
  host: { style: 'display: contents' },  // adds no box of its own, so the page layout stays the same
})
export class ValidationFindings {
  readonly parity = input.required<any>();
}
