/** Shared by the page and by every library card: a card keeps its content in its own shadow root, so the page styles do not reach it. */
export const contentCss = `
h2 { display: flex; align-items: center; gap: 10px; flex-wrap: wrap; font-size: 18px; font-weight: 600; margin: 0 0 12px; }
p { margin: 8px 0; line-height: 1.55; }
code { font-size: 12px; background: var(--pui-neutral-100); padding: 1px 5px; border-radius: 4px; }
a { color: var(--pui-btn-primary-bg); }
.muted { color: var(--muted); }
.error { color: var(--bad); white-space: pre-wrap; }
.row { display: flex; gap: 12px; align-items: center; flex-wrap: wrap; margin-top: 16px; }
.grid { display: grid; grid-template-columns: repeat(auto-fit, minmax(240px, 1fr)); gap: 16px; margin-top: 16px; }
details.row { display: block; }
details { margin: 8px 0; padding: 8px 12px; border: 1px solid var(--line); border-radius: var(--pui-radius-md); background: var(--pui-neutral-50); }
details[open] > summary { margin-bottom: 8px; }
summary { cursor: pointer; padding: 2px 0; font-weight: 500; }
table { border-collapse: collapse; width: 100%; }
th, td { border-bottom: 1px solid var(--line); padding: 10px 12px; text-align: left; vertical-align: middle; overflow-wrap: anywhere; }
th { font-weight: 600; white-space: nowrap; overflow-wrap: normal; }
tr:last-child > th, tr:last-child > td { border-bottom: 0; }
tr.child th { font-weight: 400; }
tr.child td { color: var(--muted); }
tr.off { opacity: .55; }
.tight { white-space: nowrap; width: 1%; }
pre.ai-text { max-height: 340px; white-space: pre-wrap; word-break: break-word; }
@media (max-width: 1200px) { tr.child th, tr.child ~ tr th, tr:has(~ tr.child) th { white-space: normal; min-width: 150px; } }
th.todo { width: 38%; }
pre { background: var(--pui-neutral-900); color: var(--pui-neutral-100); padding: 14px 16px; border-radius: var(--pui-radius-md); max-height: 420px; overflow: auto; font-size: 12px; line-height: 1.5; margin: 8px 0; }
pre.log { max-height: 340px; white-space: pre-wrap; word-break: break-word; }
pre .add { color: var(--pui-success-300); } pre .del { color: var(--pui-error-300); } pre .hunk { color: var(--pui-info-300); }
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
.shots img { width: 100%; border: 1px solid var(--line); border-radius: var(--pui-radius-md); }
.warn { margin: 12px 0; padding: 12px 16px; background: var(--pui-error-50); border: 1px solid var(--pui-border-error-light); border-radius: var(--pui-radius-md); }
ul.left { margin: 8px 0; padding-left: 20px; line-height: 1.6; }
ol { padding-left: 22px; line-height: 1.7; }
.overall-head { display: flex; gap: 12px; align-items: center; flex-wrap: wrap; margin-bottom: 12px; }
.overall-head > span { flex: 1; }
.overall-head > pui-lib-badge { flex: none; }
.overall p { margin: 8px 0 0; }
.percent { font-size: 28px; font-weight: 600; line-height: 1; }
.run-card { display: flex; flex-direction: column; align-items: flex-start; gap: 6px; word-break: break-word; }
.header-actions { display: flex; gap: 20px; align-items: center; }
.grid.three { grid-template-columns: minmax(0, 1.4fr) minmax(0, 1fr) minmax(0, 1fr); align-items: start; }
@media (max-width: 1100px) { .grid.three { grid-template-columns: 1fr; } }
.pick { display: flex; gap: 12px; align-items: flex-end; }
.pick pui-lib-input { flex: 1; min-width: 0; }
.stack { display: grid; grid-template-columns: minmax(0, 1fr); gap: 16px; margin-top: 16px; }
.stack > *, .attach { min-width: 0; }
.plan { display: flex; gap: 10px; align-items: center; flex-wrap: wrap; margin-top: 16px; padding: 10px 14px; border-radius: var(--pui-radius-md); background: var(--pui-neutral-100); }
.plan.bad { background: var(--pui-error-50); }
.pui-file-btn { flex-wrap: wrap; max-width: 100%; }
.pui-file-btn__hint { white-space: normal; }
.pui-file-btn__area { flex: 0 1 auto; }
.attach { margin-top: 4px; display: grid; gap: 12px; }
.thumbs { display: flex; flex-wrap: wrap; gap: 12px; margin-top: 8px; }
.thumbs figure { margin: 0; display: grid; gap: 6px; justify-items: start; max-width: 180px; }
.thumbs img { max-width: 180px; max-height: 120px; border: 1px solid var(--pui-neutral-200); border-radius: var(--pui-radius-md); object-fit: cover; }
.thumbs figcaption { font-size: 12px; color: var(--pui-neutral-600); overflow-wrap: anywhere; }
.step-actions { display: flex; gap: 8px; flex-wrap: wrap; }

/* New migration form: the same design, with room to breathe */
.options { display: flex; flex-wrap: wrap; gap: 12px 40px; align-items: center; margin: 28px 0 8px; }
.options + p { margin-top: 12px; }
.options ~ .row { margin-top: 28px; }
`;

/** Goes into the library progress bar through [customCss]: a thicker bar, and moving stripes while the run is working. */
export const barCss = `.pui-up__track { height: 10px; } .pui-up__fill { position: relative; overflow: hidden; }`;
export const barBusyCss = barCss + ` .pui-up__fill { background-image: linear-gradient(45deg, rgba(255,255,255,.3) 25%, transparent 25%, transparent 50%, rgba(255,255,255,.3) 50%, rgba(255,255,255,.3) 75%, transparent 75%); background-size: 28px 28px; animation: pod-stripes 1s linear infinite; }
@keyframes pod-stripes { from { background-position: 28px 0; } to { background-position: 0 0; } }
@media (prefers-reduced-motion: reduce) { .pui-up__fill { animation: none; } }`;

/** The empty run list and the new-migration form sit side by side, so both cards get the same height. */
export const equalCss = `:host { display: block; height: 100%; } .pui-card { height: 100%; box-sizing: border-box; display: flex; flex-direction: column; } .pui-card__body { flex: 1; display: flex; flex-direction: column; }`;
export const equalCenterCss = equalCss + ` .pui-card__body { justify-content: center; }`;

/** Extra rules for the Help panel. */
export const helpCss = `
.help { padding: 16px 4px 32px; font-size: 14px; line-height: 1.6; color: var(--pui-neutral-800); }
.help .lead { font-size: 15px; margin: 4px 0 16px; padding: 12px 16px; background: var(--pui-brand-bg); border-left: 3px solid var(--pui-btn-primary-bg); border-radius: var(--pui-radius-md); }
.help h3 { font-size: 15px; font-weight: 600; margin: 20px 0 8px; }
.help ol.flow { list-style: none; counter-reset: step; padding: 0; margin: 8px 0; }
.help ol.flow > li { counter-increment: step; position: relative; padding: 4px 0 10px 40px; }
.help ol.flow > li::before { content: counter(step); position: absolute; left: 0; top: 2px; width: 26px; height: 26px; border-radius: 50%; background: var(--pui-btn-primary-bg); color: #fff; font-size: 12px; font-weight: 600; display: flex; align-items: center; justify-content: center; }
.help ul { padding-left: 20px; margin: 6px 0; }
.help li { margin: 2px 0; }
.help table { margin: 8px 0; }
.help th { width: 32%; vertical-align: top; white-space: normal; }
.help table.cases th { font-weight: 500; }
.help .note { margin-top: 16px; padding: 10px 14px; background: var(--pui-neutral-100); border-radius: var(--pui-radius-md); }`;
