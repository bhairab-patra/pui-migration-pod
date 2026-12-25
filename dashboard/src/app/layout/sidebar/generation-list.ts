import { Component, inject } from '@angular/core';
import { ButtonComponent, CardComponent, PuiEmptyStateComponent } from '@solifi/platform-ui-lib';
import { RunCard } from '../../shared/components/run-card/run-card';
import { contentCss } from '../../shared/styles/content.css';
import { folderName } from '../../shared/utils/format';
import { AppStore } from '../../state/app.store';
import { GenerationStore } from '../../state/generation.store';

/** The generated UIs on the left. */
@Component({
  selector: 'app-generation-list',
  imports: [ButtonComponent, CardComponent, PuiEmptyStateComponent, RunCard],
  templateUrl: './generation-list.html',
  host: { style: 'display: contents' },  // adds no box of its own, so the page layout stays the same
})
export class GenerationList {
  protected readonly app = inject(AppStore);
  protected readonly generation = inject(GenerationStore);
  protected readonly css = contentCss;
  protected readonly folderName = folderName;
}
