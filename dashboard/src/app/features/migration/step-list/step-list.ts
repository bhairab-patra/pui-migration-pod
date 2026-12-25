import { Component, inject, input } from '@angular/core';
import { BadgeComponent, ButtonComponent, CardComponent } from '@solifi/platform-ui-lib';
import { contentCss } from '../../../shared/styles/content.css';
import { tone } from '../../../shared/utils/format';
import { AppStore } from '../../../state/app.store';
import { MigrationStore } from '../../../state/migration.store';
import { MigrationView } from '../../../state/migration.view';
import { FolderResult } from './folder-result/folder-result';

/** Every step with its state, and what can be done about it. */
@Component({
  selector: 'app-step-list',
  imports: [BadgeComponent, ButtonComponent, CardComponent, FolderResult],
  templateUrl: './step-list.html',
  host: { style: 'display: contents' },  // adds no box of its own, so the page layout stays the same
})
export class StepList {
  protected readonly app = inject(AppStore);
  protected readonly migration = inject(MigrationStore);
  protected readonly view = inject(MigrationView);
  readonly run = input.required<any>();
  protected readonly css = contentCss;
  protected readonly tone = tone;

  protected needsAi(summary?: string): boolean { return (summary ?? '').includes('AI agent'); }
}
