import { Component, inject } from '@angular/core';
import { BadgeComponent, ButtonComponent, HeaderComponent } from '@solifi/platform-ui-lib';
import { FEATURES } from '../../core/config/features';
import { contentCss } from '../../shared/styles/content.css';
import { AppStore } from '../../state/app.store';
import { GenerationStore } from '../../state/generation.store';
import { MigrationStore } from '../../state/migration.store';

/** The library header: the catalog in use, the AI agent's state, and the buttons that start something new. */
@Component({
  selector: 'app-page-header',
  imports: [BadgeComponent, ButtonComponent, HeaderComponent],
  templateUrl: './page-header.html',
  host: { style: 'display: contents' },  // adds no box of its own, so the page layout stays the same
})
export class PageHeader {
  protected readonly app = inject(AppStore);
  protected readonly migration = inject(MigrationStore);
  protected readonly generation = inject(GenerationStore);
  protected readonly css = contentCss;

  protected readonly showGenerate = FEATURES.generate;
}
