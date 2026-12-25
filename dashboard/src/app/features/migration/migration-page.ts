import { Component, inject } from '@angular/core';
import { LiveLog } from '../../shared/components/live-log/live-log';
import { LiveLogStore } from '../../state/live-log.store';
import { MigrationStore } from '../../state/migration.store';
import { MigrationView } from '../../state/migration.view';
import { ScreenshotsStore } from '../../state/screenshots.store';
import { AiCalls } from './ai-calls/ai-calls';
import { AuditLog } from './audit-log/audit-log';
import { ComponentInventory } from './component-inventory/component-inventory';
import { Decision } from './decision/decision';
import { DependencyReport } from './dependency-report/dependency-report';
import { FileStatus } from './file-status/file-status';
import { NewMigrationForm } from './new-migration-form/new-migration-form';
import { RunProgress } from './run-progress/run-progress';
import { Screenshots } from './screenshots/screenshots';
import { StepList } from './step-list/step-list';

/** The work area for migrations: the form, or the cards of the run that is open. */
@Component({
  selector: 'app-migration-page',
  imports: [AiCalls, AuditLog, ComponentInventory, Decision, DependencyReport, FileStatus, LiveLog, NewMigrationForm, RunProgress, Screenshots, StepList],
  templateUrl: './migration-page.html',
  host: { style: 'display: contents' },  // adds no box of its own, so the page layout stays the same
})
export class MigrationPage {
  protected readonly migration = inject(MigrationStore);
  protected readonly view = inject(MigrationView);
  protected readonly shots = inject(ScreenshotsStore);
  protected readonly log = inject(LiveLogStore);
}
