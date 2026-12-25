import { Component, input } from '@angular/core';
import { CardComponent } from '@solifi/platform-ui-lib';
import { contentCss } from '../../../shared/styles/content.css';

/** The components found in the app at the start. */
@Component({
  selector: 'app-component-inventory',
  imports: [CardComponent],
  templateUrl: './component-inventory.html',
  host: { style: 'display: contents' },  // adds no box of its own, so the page layout stays the same
})
export class ComponentInventory {
  readonly manifest = input.required<any>();
  protected readonly css = contentCss;
}
