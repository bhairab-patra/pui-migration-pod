import { contentCss } from './content.css';

/** The empty run list and the new-migration form sit side by side, so both cards get the same height. */
const equalCss = `:host { display: block; height: 100%; } .pui-card { height: 100%; box-sizing: border-box; display: flex; flex-direction: column; } .pui-card__body { flex: 1; display: flex; flex-direction: column; }`;
export const equalCardCss = contentCss + equalCss;
export const equalCenteredCardCss = equalCardCss + ` .pui-card__body { justify-content: center; }`;

/** The delete button is quiet until you point at it, then red: it sits on every card. */
export const deleteButtonCss = '.pui-icon-btn { background: transparent; border-color: transparent; color: var(--pui-neutral-600); } .pui-icon-btn:hover:not(:disabled) { background: var(--pui-error-50); border-color: transparent; color: var(--pui-error-600); }';
