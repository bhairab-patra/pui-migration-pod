import { Component, input, output } from '@angular/core';
import { BadgeComponent, CardComponent, IconButtonComponent, SpinnerComponent } from '@solifi/platform-ui-lib';
import { deleteButtonCss } from '../../../shared/styles/card.css';
import { contentCss } from '../../../shared/styles/content.css';
import { tone } from '../../../shared/utils/format';

/** One entry of the list on the left, with its delete button. */
@Component({
  selector: 'app-run-card',
  imports: [BadgeComponent, CardComponent, IconButtonComponent, SpinnerComponent],
  templateUrl: './run-card.html',
  host: { style: 'display: contents' },  // adds no box of its own, so the page layout stays the same
})
export class RunCard {
  protected readonly css = contentCss;
  protected readonly deleteCss = deleteButtonCss;
  protected readonly tone = tone;

  readonly status = input.required<string>();
  readonly title = input.required<string>();
  readonly details = input.required<string>();
  readonly deleteLabel = input.required<string>();
  readonly active = input(false);
  readonly deleting = input(false);
  readonly opened = output<void>();
  readonly deleted = output<void>();
}
