import { Component, inject } from '@angular/core';
import { PuiConfirmDialogComponent } from '@solifi/platform-ui-lib';
import { RunSelectionStore } from '../../state/run-selection.store';

/** Asks before migrations are deleted. */
@Component({
  selector: 'app-delete-dialog',
  imports: [PuiConfirmDialogComponent],
  templateUrl: './delete-dialog.html',
  host: { style: 'display: contents' },  // adds no box of its own, so the page layout stays the same
})
export class DeleteDialog {
  protected readonly selection = inject(RunSelectionStore);
}
