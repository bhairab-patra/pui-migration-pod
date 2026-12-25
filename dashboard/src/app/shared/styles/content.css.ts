import { codeCss } from './parts/code.css';
import { formsCss } from './parts/forms.css';
import { screenshotsCss } from './parts/screenshots.css';
import { summaryCss } from './parts/summary.css';
import { tablesCss } from './parts/tables.css';
import { textCss } from './parts/text.css';

/** Shared by the page and by every library card: a card keeps its content in its own shadow root, so the page styles do not reach it. */
export const contentCss = textCss + tablesCss + codeCss + screenshotsCss + summaryCss + formsCss;
