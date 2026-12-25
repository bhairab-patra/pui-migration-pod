import { Component, input, output, signal } from '@angular/core';
import { PuiTabsComponent, SidePanelComponent, TabItem } from '@solifi/platform-ui-lib';
import { contentCss } from '../../shared/styles/content.css';
import { helpCss } from './help.css';

/** The Help panel: how the pod works, in short pages a user can read once and trust. */
@Component({
  selector: 'app-help',
  imports: [SidePanelComponent, PuiTabsComponent],
  templateUrl: './help.html',
})
export class Help {
  readonly open = input(false);
  readonly closed = output<void>();
  readonly tab = signal('how');
  readonly css = contentCss + helpCss;
  readonly tabs: TabItem[] = [
    { id: 'how', label: 'How it works' },
    { id: 'steps', label: 'The steps' },
    { id: 'again', label: 'Stop and run again' },
    { id: 'generate', label: 'New UI generate' },
    { id: 'ai', label: 'AI agent' },
    { id: 'limits', label: 'Limits and checks' },
  ];
}
