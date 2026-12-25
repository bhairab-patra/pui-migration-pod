import { Component, computed, inject } from '@angular/core';
import { PuiTabsComponent, TabItem } from '@solifi/platform-ui-lib';
import { FEATURES } from '../../core/config/features';
import { contentCss } from '../../shared/styles/content.css';
import { AppStore } from '../../state/app.store';
import { FeedbackStore } from '../../state/feedback.store';
import { GenerationStore } from '../../state/generation.store';
import { MigrationStore } from '../../state/migration.store';
import { GenerationList } from './generation-list';
import { MigrationList } from './migration-list';

/** The list on the left: migrations, or generated UIs. */
@Component({
  selector: 'app-sidebar',
  imports: [PuiTabsComponent, GenerationList, MigrationList],
  templateUrl: './sidebar.html',
  host: { style: 'display: contents' },  // adds no box of its own, so the page layout stays the same
})
export class Sidebar {
  protected readonly app = inject(AppStore);
  protected readonly feedback = inject(FeedbackStore);
  protected readonly migration = inject(MigrationStore);
  protected readonly generation = inject(GenerationStore);
  protected readonly css = contentCss;

  protected readonly showGenerate = FEATURES.generate;
  protected readonly navTabs = computed<TabItem[]>(() => [{ id: 'migrate', label: 'Migrations', badge: this.migration.runs().length },
    { id: 'generate', label: 'Generated UIs', badge: this.generation.list().length }]);

  protected setMode(mode: string) {
    this.app.mode.set(mode === 'generate' ? 'generate' : 'migrate');
    this.feedback.clear();
    if (this.app.mode() === 'generate') this.generation.openFirst();
  }
}
