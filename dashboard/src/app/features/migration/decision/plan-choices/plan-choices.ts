import { Component, inject, input } from '@angular/core';
import { PuiCheckboxComponent } from '@solifi/platform-ui-lib';
import { MigrationStore } from '../../../../state/migration.store';

/** What will happen, and the parts of the plan the user can turn off. */
@Component({
  selector: 'app-plan-choices',
  imports: [PuiCheckboxComponent],
  templateUrl: './plan-choices.html',
  host: { style: 'display: contents' },  // adds no box of its own, so the page layout stays the same
})
export class PlanChoices {
  protected readonly migration = inject(MigrationStore);
  readonly gate = input.required<any>();
}
