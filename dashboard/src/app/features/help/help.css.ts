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
