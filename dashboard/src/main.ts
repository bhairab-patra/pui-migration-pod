import { bootstrapApplication } from '@angular/platform-browser';
import { App } from './app/app';
import { appConfig } from './app/app.config';
import { contentCss } from './app/shared/styles/content.css';

document.head.appendChild(Object.assign(document.createElement('style'), { textContent: contentCss }));  // the same rules for the page itself
bootstrapApplication(App, appConfig);
