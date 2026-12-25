import { Component, inject } from '@angular/core';
import { ButtonComponent, CardComponent, PuiCheckboxComponent, PuiEmptyStateComponent } from '@solifi/platform-ui-lib';
import { RunCard } from '../../shared/components/run-card/run-card';
import { equalCenteredCardCss } from '../../shared/styles/card.css';
import { folderName } from '../../shared/utils/format';
import { AppStore } from '../../state/app.store';
import { MigrationStore } from '../../state/migration.store';
import { RunSelectionStore } from '../../state/run-selection.store';

/** The migrations on the left, with Select all and Delete all. */
@Component({
  selector: 'app-migration-list',
  imports: [ButtonComponent, CardComponent, PuiCheckboxComponent, PuiEmptyStateComponent, RunCard],
  templateUrl: './migration-list.html',
  host: { style: 'display: contents' },  // adds no box of its own, so the page layout stays the same
})
export class MigrationList {
  protected readonly app = inject(AppStore);
  protected readonly migration = inject(MigrationStore);
  protected readonly selection = inject(RunSelectionStore);
  protected readonly emptyCss = equalCenteredCardCss;
  protected readonly folderName = folderName;
}
