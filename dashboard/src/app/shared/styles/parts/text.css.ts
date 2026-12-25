/** Headings, text, links, rows and folding sections. */
export const textCss = `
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
summary { cursor: pointer; padding: 2px 0; font-weight: 500; }`;
