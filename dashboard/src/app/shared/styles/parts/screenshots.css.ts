/** Before and after pictures. */
export const screenshotsCss = `
.shot-tabs { display: flex; align-items: center; gap: 12px; margin-top: 12px; overflow-x: auto; }
.shot-label { flex: none; font-size: 11px; font-weight: 600; letter-spacing: .06em; text-transform: uppercase; color: var(--muted); min-width: 36px; }
.shot-tabs pui-lib-tabs { min-width: 0; }
.shots { display: grid; grid-template-columns: 1fr 1fr; gap: 12px; }
.shot-route { display: flex; align-items: center; gap: 10px; flex-wrap: wrap; font-size: 14px; font-weight: 600; margin: 20px 0 8px; }
.shots figure { margin: 0; }
.shot-history { margin-top: 16px; }
.shot-history table { width: 100%; }
.shot-history th { text-align: left; font-weight: 500; }
.shots figcaption { font-size: 12px; font-weight: 600; color: var(--muted); margin-bottom: 4px; text-transform: uppercase; letter-spacing: .04em; }
.shots img { cursor: zoom-in; }
.shots img { width: 100%; border: 1px solid var(--line); border-radius: var(--pui-radius-md); }`;
