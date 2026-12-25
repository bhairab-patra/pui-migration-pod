import { Injectable, computed, inject, signal } from '@angular/core';
import { TabItem } from '@solifi/platform-ui-lib';
import { ZoomedShot } from '../core/models';
import { stepTitle } from '../shared/utils/steps';
import { shotVerdict } from '../shared/utils/verdicts';
import { MigrationStore } from './migration.store';
import { MigrationView } from './migration.view';

/** The before and after pictures of every page of the open run. */
@Injectable({ providedIn: 'root' })
export class ScreenshotsStore {
  private readonly migration = inject(MigrationStore);
  private readonly view = inject(MigrationView);

  readonly zoomed = signal<ZoomedShot | null>(null);
  readonly picked = signal('');  // the page whose tab was clicked

  /** One entry per page (not per step): the original page, how it looks now, and how it looked after each step. */
  readonly pages = computed<any[]>(() => {
    const titles = this.view.titles();
    const pages = new Map<string, any>();
    for (const [key, c] of Object.entries<any>(this.migration.data()?.changes ?? {})) {
      for (const p of c?.verification?.pages ?? []) {
        const entry = pages.get(p.route) ?? { route: p.route, name: p.route === '/' ? 'Home' : p.route, before: '', steps: [] };
        if (p.before && !entry.before) entry.before = p.before;
        entry.steps.push({ key, title: titles.get(key) ?? stepTitle(key), image: p.image, percent: p.changedPercent, blank: !!p.blank, verdict: shotVerdict(p) });
        pages.set(p.route, entry);
      }
    }
    return [...pages.values()].map((e) => ({ ...e, now: e.steps[e.steps.length - 1] }));
  });
  readonly tabs = computed<TabItem[]>(() => this.pages().map((r) => ({ id: r.route, label: r.name, badge: this.worthALook(r) ? '!' : undefined })));
  readonly activeTab = computed(() => {
    const pages = this.pages();
    return pages.some((r) => r.route === this.picked()) ? this.picked() : (pages[0]?.route ?? '');
  });
  readonly page = computed<any>(() => this.pages().find((r) => r.route === this.activeTab()));
  readonly summary = computed(() => {
    const all = this.pages();
    return { total: all.length, check: all.filter((r) => this.worthALook(r)).length };
  });

  /** The address of a picture: of the original app, or after a step. */
  url(file: string, step?: string) {
    return `/api/runs/${this.migration.data().state.runId}/shots/${step ? step + '/' : ''}${file}`;
  }

  private worthALook(page: any): boolean {
    return ['big', 'blank'].includes(page.now.verdict.level);
  }
}
