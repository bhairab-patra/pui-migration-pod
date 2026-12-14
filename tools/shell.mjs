// Finds the application shell: the component that holds the <router-outlet> together with the header and the menu.
// stdin: {"app": dir}.  stdout: {found, kind, shell, header, sidebar, files, migrated}
//   kind: "sidebar" (side menu + header), "menu" (a single menu in the header, no sidebar), "header", "plain"
// Read-only: nothing is changed.
import fs from 'node:fs';
import path from 'node:path';

const { app } = JSON.parse(fs.readFileSync(0, 'utf8'));
const src = path.join(app, 'src');
const rel = (f) => path.relative(app, f).replaceAll('\\', '/');

function walk(dir, out = []) {
  if (!fs.existsSync(dir)) return out;
  for (const e of fs.readdirSync(dir, { withFileTypes: true })) {
    if (e.name === 'node_modules' || e.name.startsWith('.')) continue;
    const p = path.join(dir, e.name);
    if (e.isDirectory()) walk(p, out); else if (p.endsWith('.ts') && !p.endsWith('.spec.ts') && !p.endsWith('.d.ts')) out.push(p);
  }
  return out;
}

const components = {};   // selector -> {ts, html, template, className}
for (const file of walk(src)) {
  const text = fs.readFileSync(file, 'utf8');
  const meta = /@Component\(\s*\{([\s\S]*?)\}\s*\)\s*export\s+class\s+(\w+)/.exec(text);
  if (!meta) continue;
  const selector = /selector:\s*['"`]([^'"`]+)['"`]/.exec(meta[1])?.[1];
  if (!selector) continue;
  const url = /templateUrl:\s*['"`]([^'"`]+)['"`]/.exec(meta[1])?.[1];
  let html = null, template = null;
  if (url) { html = path.resolve(path.dirname(file), url); template = fs.existsSync(html) ? fs.readFileSync(html, 'utf8') : null; }
  else template = /template:\s*`([\s\S]*?)`/.exec(meta[1])?.[1] ?? null;
  components[selector] = { ts: file, html: html && fs.existsSync(html) ? html : null, template, className: meta[2] };
}

const HEADER = /header|toolbar|topbar|banner|app-bar/i;
const SIDE = /sidebar|side-nav|sidenav|drawer|rail|nav|menu/i;
const used = (tpl) => [...tpl.matchAll(/<([a-z][\w]*-[\w-]+)/g)].map((m) => m[1]);

// The layout is the component holding the <router-outlet>, or a component wrapped around the outlet
// (<app-layout><router-outlet/></app-layout>), which shows the page through <ng-content>.
const holders = [];
for (const [selector, c] of Object.entries(components)) {
  if (!c.template || !/<router-outlet/.test(c.template)) continue;
  holders.push([selector, c, null]);
  for (const tag of new Set(used(c.template))) {
    const wrapper = components[tag];
    if (wrapper?.template?.includes('<ng-content') && new RegExp(`<${tag}[\\s>][\\s\\S]*<router-outlet[\\s\\S]*</${tag}>`).test(c.template)) {
      holders.push([tag, wrapper, '<ng-content']);
    }
  }
}

let best = null;
for (const [selector, c, slot] of holders) {
  const kids = used(c.template).filter((s) => components[s]);
  const header = kids.find((s) => HEADER.test(s)) ?? null;
  const side = kids.find((s) => SIDE.test(s) && s !== header) ?? null;
  const native = (/<header[\s>]/.test(c.template) ? 1 : 0) + (/<(nav|aside)[\s>]/.test(c.template) ? 1 : 0);
  const score = (header ? 2 : 0) + (side ? 2 : 0) + native + (/shell|layout/i.test(selector) ? 1 : 0);
  if (score > 0 && (!best || score > best.score)) best = { selector, c, header, side, score, slot };
}

if (!best) {
  // No router: a single-page app. Its root component with a header or menu is still the layout around everything.
  for (const [selector, c] of Object.entries(components)) {
    if (selector === 'app-root' && c.template && /<(header|nav|aside)[\s>]/.test(c.template)) best = { selector, c, header: null, side: null, score: 1 };
  }
}
if (!best) { console.log(JSON.stringify({ found: false, kind: 'plain' })); process.exit(0); }

const part = (selector) => selector && components[selector]
  ? { selector, className: components[selector].className, ts: rel(components[selector].ts), html: components[selector].html ? rel(components[selector].html) : null }
  : null;
const shell = { selector: best.selector, className: best.c.className, ts: rel(best.c.ts), html: best.c.html ? rel(best.c.html) : null };
const header = part(best.header);
const sidebar = part(best.side);
let kind = 'plain';
if (sidebar || /<aside[\s>]/.test(best.c.template)) kind = 'sidebar';
else {
  // No side menu: is there a menu of links in the header (or in the shell itself)?
  const headerHtml = header?.html ? fs.readFileSync(path.join(app, header.html), 'utf8') : '';
  const menuLike = /<nav[\s>]|routerLink|role=["']menu|mat-menu|class="[^"]*(nav|menu|tabs)[^"]*"/.test(headerHtml + best.c.template);
  kind = menuLike ? 'menu' : (header || /<header[\s>]/.test(best.c.template) ? 'header' : 'plain');
}
const files = [...new Set([shell.ts, shell.html, header?.ts, header?.html, sidebar?.ts, sidebar?.html].filter(Boolean))];
const migrated = /<pui-lib-app-shell[\s>]/.test(best.c.template);
const outlet = /<router-outlet/.test(best.c.template);
console.log(JSON.stringify({ found: true, kind, shell, header, sidebar, files, migrated, outlet, slot: best.slot ?? null }));
