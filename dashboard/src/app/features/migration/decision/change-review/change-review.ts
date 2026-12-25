import { Component, input } from '@angular/core';
import { BadgeComponent } from '@solifi/platform-ui-lib';
import { diffLines } from '../../../../shared/utils/format';
import { ValidationFindings } from '../validation-findings/validation-findings';

/** One change to look at: checks, warnings, what was left, pictures and the code. */
@Component({
  selector: 'app-change-review',
  imports: [BadgeComponent, ValidationFindings],
  templateUrl: './change-review.html',
  host: { style: 'display: contents' },  // adds no box of its own, so the page layout stays the same
})
export class ChangeReview {
  readonly change = input.required<any>();
  readonly run = input.required<any>();
  protected readonly diffLines = diffLines;
}
