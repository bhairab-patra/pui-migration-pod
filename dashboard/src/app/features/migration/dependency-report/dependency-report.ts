import { Component, computed, input } from '@angular/core';
import { CardComponent, PuiTableComponent, TableColumn } from '@solifi/platform-ui-lib';
import { contentCss } from '../../../shared/styles/content.css';

/** The packages the library needs, and known vulnerabilities. */
@Component({
  selector: 'app-dependency-report',
  imports: [CardComponent, PuiTableComponent],
  templateUrl: './dependency-report.html',
  host: { style: 'display: contents' },  // adds no box of its own, so the page layout stays the same
})
export class DependencyReport {
  readonly report = input.required<any>();
  protected readonly css = contentCss;

  protected readonly depColumns: TableColumn[] = [
    { key: 'package', label: 'Package' }, { key: 'required', label: 'Library needs' },
    { key: 'declared', label: 'App has' }, { key: 'status', label: 'Status' },
  ];
  /** Built once per change of the data, so the library table is not rebuilt on every check. */
  protected readonly depTable = computed(() => (this.report().compatibility ?? []).map((c: any) => ({ ...c, declared: c.declared || '-' })));
}
