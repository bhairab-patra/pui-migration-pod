import { Component, inject } from '@angular/core';
import { SpinnerComponent } from '@solifi/platform-ui-lib';
import { GenerationPage } from './features/generation/generation-page';
import { Help } from './features/help/help';
import { AiCallDialog } from './features/migration/ai-calls/ai-call-dialog';
import { MigrationPage } from './features/migration/migration-page';
import { ScreenshotZoom } from './features/migration/screenshots/screenshot-zoom';
import { AiBanner } from './layout/ai-banner/ai-banner';
import { Alerts } from './layout/alerts/alerts';
import { DeleteDialog } from './layout/delete-dialog/delete-dialog';
import { PageHeader } from './layout/page-header/page-header';
import { Sidebar } from './layout/sidebar/sidebar';
import { AppStore } from './state/app.store';
import { MigrationStore } from './state/migration.store';
import { Poller } from './state/poller';

/** The page: header on top, list on the left, work area on the right. The pop-ups come last. */
@Component({
  selector: 'app-root',
  imports: [SpinnerComponent, AiBanner, AiCallDialog, Alerts, DeleteDialog, GenerationPage, Help, MigrationPage, PageHeader, ScreenshotZoom, Sidebar],
  templateUrl: './app.html',
})
export class App {
  protected readonly app = inject(AppStore);
  protected readonly migration = inject(MigrationStore);

  constructor() {
    inject(Poller).start();
  }
}
