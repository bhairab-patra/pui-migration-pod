import { Component, computed, input } from '@angular/core';
import { CardComponent, PuiTableComponent, TableColumn } from '@solifi/platform-ui-lib';
import { contentCss } from '../../../shared/styles/content.css';

/** Who did what, and when. */
@Component({
  selector: 'app-audit-log',
  imports: [CardComponent, PuiTableComponent],
  templateUrl: './audit-log.html',
  host: { style: 'display: contents' },  // adds no box of its own, so the page layout stays the same
})
export class AuditLog {
  readonly entries = input.required<any>();
  protected readonly css = contentCss;

  protected readonly auditColumns: TableColumn[] = [
    { key: 'at', label: 'When' }, { key: 'event', label: 'Event' }, { key: 'what', label: 'Step' }, { key: 'by', label: 'By' },
  ];
  protected readonly auditTable = computed(() => (this.entries() ?? []).map((a: any) => ({ ...a, what: a.step || a.gate || '' })));
}
