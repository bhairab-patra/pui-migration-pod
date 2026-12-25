import { Component, inject, input } from '@angular/core';
import { ButtonComponent } from '@solifi/platform-ui-lib';
import { MigrationStore } from '../../../../state/migration.store';
import { MigrationView } from '../../../../state/migration.view';

/** What was written to the user's folder, whether it builds there, and the files to download. */
@Component({
  selector: 'app-folder-result',
  imports: [ButtonComponent],
  templateUrl: './folder-result.html',
  host: { style: 'display: contents' },  // adds no box of its own, so the page layout stays the same
})
export class FolderResult {
  protected readonly migration = inject(MigrationStore);
  protected readonly view = inject(MigrationView);
  readonly run = input.required<any>();
}
