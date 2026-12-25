/** Warnings, lists and the headline of a card. */
export const summaryCss = `
.warn { margin: 12px 0; padding: 12px 16px; background: var(--pui-error-50); border: 1px solid var(--pui-border-error-light); border-radius: var(--pui-radius-md); }
ul.left { margin: 8px 0; padding-left: 20px; line-height: 1.6; }
ol { padding-left: 22px; line-height: 1.7; }
.overall-head { display: flex; gap: 12px; align-items: center; flex-wrap: wrap; margin-bottom: 12px; }
.overall-head > span { flex: 1; }
.overall-head > pui-lib-badge { flex: none; }
.overall p { margin: 8px 0 0; }
.percent { font-size: 28px; font-weight: 600; line-height: 1; }
.run-card { display: flex; flex-direction: column; align-items: flex-start; gap: 6px; word-break: break-word; }
.header-actions { display: flex; gap: 20px; align-items: center; }`;
