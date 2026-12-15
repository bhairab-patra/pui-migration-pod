// Deterministic codemod. stdin: {"app": dir, "types": ["button","input","textarea"], "library": name,
//   "only": "src/app/x/x.component.ts" (one component; default all), "dry": true (change nothing)}
// Replaces only elements whose every binding has a known equivalent; the rest are reported, never guessed.
// A template and the TypeScript that must import its new components are always changed together or not at all.
import fs from 'node:fs';
import path from 'node:path';
import ts from 'typescript';
import { parseTemplate } from '@angular/compiler';

const input = JSON.parse(fs.readFileSync(0, 'utf8'));
const { app, library, only = null, dry = false } = input;
const types = (input.types ?? [input.type]).filter(Boolean);
const defaultStandalone = (input.angularMajor ?? 19) >= 19;
const SPECS = {
  button: { tag: 'pui-lib-button', component: 'ButtonComponent' },
  input: { tag: 'pui-lib-input', component: 'PuiInputComponent' },
  textarea: { tag: 'pui-lib-textarea', component: 'PuiTextareaComponent' },
};
for (const t of types) if (!SPECS[t]) { console.error(`No codemod for ${t}`); process.exit(2); }

const TEXT_TYPES = new Set(['text', 'email', 'password', 'tel', 'url', 'search']);
const COMPOSITE = /select|option|dropdown|trigger|toggle|tab\b|__tab|menu|chip|page/i;
const SECONDARY = /cancel|secondary|outline|back|reset|ghost|link/i;
const rel = (file) => path.relative(app, file).replaceAll('\\', '/');

function files(dir, out = []) {
  for (const e of fs.readdirSync(dir, { withFileTypes: true })) {
    if (e.name === 'node_modules' || e.name.startsWith('.')) continue;
    const p = path.join(dir, e.name);
    if (e.isDirectory()) files(p, out); else out.push(p);
  }
  return out;
}
const all = files(path.join(app, 'src'));

// templateUrl -> component file; component class -> the NgModule that declares it
const owners = new Map();
const moduleOf = new Map();
for (const file of all.filter((f) => f.endsWith('.ts') && !f.endsWith('.spec.ts'))) {
  const sf = ts.createSourceFile(file, fs.readFileSync(file, 'utf8'), ts.ScriptTarget.Latest, true);
  const visit = (node) => {
    if (ts.isDecorator(node) && ts.isCallExpression(node.expression) && node.expression.expression.getText() === 'Component') {
      const meta = node.expression.arguments[0];
      const url = meta?.properties.find((p) => p.name?.getText() === 'templateUrl')?.initializer;
      if (url) owners.set(path.resolve(path.dirname(file), url.text), file);
    }
    if (ts.isDecorator(node) && ts.isCallExpression(node.expression) && node.expression.expression.getText() === 'NgModule') {
      const declarations = node.expression.arguments[0]?.properties.find((p) => p.name?.getText() === 'declarations')?.initializer;
      if (declarations && ts.isArrayLiteralExpression(declarations))
        for (const e of declarations.elements) moduleOf.set(e.getText(), file);
    }
    ts.forEachChild(node, visit);
  };
  visit(sf);
}

// Attributes exactly as written, in source order.
function attributes(node, source) {
  const list = [...node.attributes, ...node.inputs, ...node.outputs, ...node.references];
  const seen = new Map();
  for (const a of list) {
    const text = source.slice(a.sourceSpan.start.offset, a.sourceSpan.end.offset);
    const name = text.split('=')[0].trim();
    const eq = text.indexOf('=');
    const value = eq < 0 ? null : text.slice(eq + 1).trim().slice(1, -1);
    seen.set(a.sourceSpan.start.offset, { name, value, text });
  }
  return [...seen.entries()].sort((a, b) => a[0] - b[0]).map((e) => e[1]);
}

function plan(node, source, form, componentSource, type) {
  const attrs = attributes(node, source);
  const get = (n) => attrs.find((a) => a.name === n);
  const out = [], warnings = [];
  const skip = (reason) => ({ skip: reason });
  const cls = get('class')?.value ?? '';
  if (/(^|\s)\*|routerLink|matMenuTrigger|cdk/.test(attrs.filter((a) => !a.name.startsWith('*')).map((a) => a.name).join(' ')))
    return skip('has a directive the library component may not support');
  for (const c of cls.split(/\s+/).filter(Boolean)) {
    if (componentSource.includes(`.${c}`) ) return skip(`component code looks up .${c}`);
  }

  if (type === 'button') {
    if (COMPOSITE.test(cls) || get('role')) return skip('part of a custom dropdown, tab or menu');
    const inner = source.slice(node.startSourceSpan.end.offset, node.endSourceSpan?.start.offset ?? node.startSourceSpan.end.offset);
    if (!inner.replace(/<span[^>]*material-symbols[^>]*>[^<]*<\/span>|<(mat-icon|svg)[\s\S]*?<\/(mat-icon|svg)>|<!--[\s\S]*?-->/g, '').replace(/<[^>]+>/g, '').trim())
      return skip('icon-only button needs a library icon name');
    const kind = get('type')?.value ?? (form ? 'submit' : 'button');
    if (kind === 'reset') return skip('reset button');
    let clicked = false;
    for (const a of attrs) {
      if (a.name === '(click)') { out.push(`(buttonClick)="${a.value}"`); clicked = true; }
      else if (['disabled', '[disabled]', 'id', 'title'].includes(a.name) || /^(\*|data-|\[attr\.|#)/.test(a.name)) out.push(a.text);
      else if (a.name === 'type' || a.name === 'class' || a.name === 'tabindex') continue;
      else return skip(`unmapped attribute ${a.name}`);
    }
    if (kind === 'submit' && form) {
      if (clicked) return skip('submit button with its own click handler');
      out.push(`(buttonClick)="${form.ref}.requestSubmit()"`);
      form.used = true;
    }
    out.unshift(`variant="${SECONDARY.test(cls) ? 'secondary' : 'primary'}"`);
    if (cls) warnings.push(`removed class "${cls}"; check spacing and layout`);
    return { attrs: out, warnings };
  }

  const inputType = (get('type')?.value ?? 'text').toLowerCase();
  if (get('[type]')) return skip('type is bound at runtime');
  if (type === 'input' && !TEXT_TYPES.has(inputType)) return skip(`input type "${inputType}" is not a library text input`);
  if (get('id') && new RegExp(`for="${get('id').value}"`).test(source)) warnings.push(`<label for="${get('id').value}"> no longer focuses the field`);
  for (const a of attrs) {
    const value = a.value ?? '';
    if (a.name === 'class') { if (cls) warnings.push(`removed class "${cls}"; check width and spacing`); }
    else if (a.name === 'type') { if (type === 'input') out.push(a.text); if (inputType === 'email') out.push('[validateEmail]="false"'); }
    else if (a.name === 'maxlength') out.push(`maxLength="${value}"`);
    else if (a.name === 'minlength') return skip('native minlength validation');
    else if (a.name === '(blur)' && !value.includes('$event')) out.push(`(blurred)="${value}"`);
    else if (a.name === '(input)' && value.includes('$event')) {
      const next = value.replace(/\$any\(\s*\$event\.target\s*\)\.value|\(\s*\$event\.target as HTMLInputElement\s*\)\.value|\$event\.target\.value/g, '$event');
      if (next === value || next.includes('$event.target')) return skip('(input) handler reads the DOM event');
      out.push(`(valueChange)="${next}"`);
    }
    else if (/^(\[?(placeholder|disabled|readonly|required|value|autocomplete)\]?|\[?\(?ngModel\)?\]?|\(ngModelChange\)|formControlName|\[formControlName\]|\[formControl\]|id|name|rows|\(keydown[.\w]*\)|\(keyup[.\w]*\))$/.test(a.name) || /^(\*|data-|aria-|\[attr\.|#)/.test(a.name)) out.push(a.text);
    else return skip(`unmapped attribute ${a.name}`);
  }
  if (get('aria-label') || get('[attr.aria-label]')) warnings.push('check the screen-reader label of this field');
  return { attrs: out, warnings };
}

function className(file) {
  const sf = ts.createSourceFile(file, fs.readFileSync(file, 'utf8'), ts.ScriptTarget.Latest, true);
  let name = null;
  const visit = (node) => {
    if (ts.isClassDeclaration(node) && node.name && ts.getDecorators?.(node)?.some((d) => d.expression.expression?.getText() === 'Component')) name = node.name.text;
    ts.forEachChild(node, visit);
  };
  visit(sf);
  return name;
}

// Make `spec.component` importable where the template is compiled: the component itself when standalone,
// otherwise the NgModule that declares it. Returns false (and writes nothing) when that cannot be done safely.
function addImport(file, spec, dry, decorator = 'Component') {
  let source = fs.readFileSync(file, 'utf8');
  const sf = ts.createSourceFile(file, source, ts.ScriptTarget.Latest, true);
  let meta, lastImport;
  const visit = (node) => {
    if (ts.isImportDeclaration(node)) lastImport = node;
    if (ts.isDecorator(node) && ts.isCallExpression(node.expression) && node.expression.expression.getText() === decorator) meta = node.expression.arguments[0];
    ts.forEachChild(node, visit);
  };
  visit(sf);
  if (!meta) return false;
  const prop = (n) => meta.properties.find((p) => p.name?.getText() === n);
  const imports = prop('imports');
  const flag = prop('standalone')?.initializer.kind;
  const standalone = flag === ts.SyntaxKind.TrueKeyword ? true : flag === ts.SyntaxKind.FalseKeyword ? false : defaultStandalone;
  if (decorator === 'Component' && !standalone) {
    const module = moduleOf.get(className(file));
    return module ? addImport(module, spec, dry, 'NgModule') : false;
  }
  if (imports && !ts.isArrayLiteralExpression(imports.initializer)) return false;
  if (dry) return true;
  if (!imports?.initializer.elements.some((e) => e.getText() === spec.component)) {
    if (imports) {
      const at = imports.initializer.getStart() + 1;
      source = source.slice(0, at) + spec.component + (imports.initializer.elements.length ? ', ' : '') + source.slice(at);
    } else {
      const at = meta.getStart() + 1;
      source = source.slice(0, at) + `\n  imports: [${spec.component}],` + source.slice(at);
    }
  }
  if (!new RegExp(`import\\s*\\{[^}]*\\b${spec.component}\\b[^}]*\\}\\s*from`).test(source)) {
    const line = `import { ${spec.component} } from '${library}';`;
    const at = lastImport ? lastImport.end : 0;
    source = source.slice(0, at) + (at ? '\n' : '') + line + (at ? '' : '\n') + source.slice(at);
  }
  fs.writeFileSync(file, source);
  return true;
}

const report = { types, replaced: [], skipped: [], components: {} };
const entry = (owner) => (report.components[rel(owner)] ??= { replaced: 0, skipped: 0 });
for (const type of types) {
  const spec = SPECS[type];
  for (const file of all.filter((f) => f.endsWith('.html'))) {
    const owner = owners.get(path.resolve(file));
    if (only && (!owner || rel(owner) !== only)) continue;
    const source = fs.readFileSync(file, 'utf8');
    if (!source.includes(`<${type}`)) continue;
    const parsed = parseTemplate(source, file, { preserveWhitespaces: true, preserveLineEndings: true });
    const edits = [], forms = [];
    const componentSource = owner ? fs.readFileSync(owner, 'utf8') : '';
    const mine = { replaced: [], skipped: [] };
    const visit = (node, form) => {
      if (!node) return;
      if (node.name === 'form' && node.attributes) {
        const existing = node.references.find((r) => !r.value);
        form = { node, ref: existing?.name ?? `podForm${forms.length}`, existing: !!existing, used: false };
        forms.push(form);
      }
      if (node.name === type && node.attributes && !node.constructor.name.startsWith('Template')) {
        const line = node.sourceSpan.start.line + 1;
        const result = !owner ? { skip: 'template has no component file' } : plan(node, source, form, componentSource, type);
        if (result.skip) mine.skipped.push({ type, component: owner && rel(owner), file: rel(file), line, reason: result.skip });
        else {
          const open = node.startSourceSpan, close = node.endSourceSpan;
          const indent = ' '.repeat(open.start.col + 2);
          const attrs = result.attrs.length > 2 ? '\n' + result.attrs.map((a) => indent + a).join('\n') + '\n' + ' '.repeat(open.start.col) : ' ' + result.attrs.join(' ');
          const voidElement = type === 'input';
          edits.push({ start: open.start.offset, end: open.end.offset, text: `<${spec.tag}${attrs}>` + (voidElement ? `</${spec.tag}>` : '') });
          if (!voidElement && close && close.start.offset !== open.start.offset) edits.push({ start: close.start.offset, end: close.end.offset, text: `</${spec.tag}>` });
          mine.replaced.push({ type, component: rel(owner), file: rel(file), line, warnings: result.warnings });
        }
      }
      for (const key of ['children', 'branches', 'cases', 'groups']) node[key]?.forEach?.((c) => visit(c, form));
      for (const key of ['empty', 'placeholder', 'loading', 'error']) if (node[key] && typeof node[key] === 'object') visit(node[key], form);
    };
    parsed.nodes.forEach((n) => visit(n, null));
    report.skipped.push(...mine.skipped);
    if (owner) entry(owner).skipped += mine.skipped.length;
    if (!edits.length) continue;
    for (const form of forms) {
      if (form.used && !form.existing) edits.push({ start: form.node.startSourceSpan.start.offset + 5, end: form.node.startSourceSpan.start.offset + 5, text: ` #${form.ref}` });
    }
    // Template and TypeScript together: if the import cannot be added, the template is left alone.
    if (!addImport(owner, spec, dry)) {
      for (const r of mine.replaced) report.skipped.push({ type, component: r.component, file: r.file, line: r.line, reason: 'could not add the library import to its component or module' });
      entry(owner).skipped += mine.replaced.length;
      continue;
    }
    report.replaced.push(...mine.replaced);
    entry(owner).replaced += mine.replaced.length;
    if (dry) continue;
    let next = source;
    for (const e of edits.sort((a, b) => b.start - a.start)) next = next.slice(0, e.start) + e.text + next.slice(e.end);
    fs.writeFileSync(file, next);
  }
}
// ---- icons -------------------------------------------------------------------------------------------
// Every icon font or icon element becomes <pui-lib-icon name="...">. Only icons with a library equivalent change;
// the others are reported by name and left alone.
const ICON_NAMES = {
  material: {
    home: 'home', settings: 'settings', logout: 'logout', exit_to_app: 'logout', search: 'search', close: 'close', clear: 'close',
    add: 'plus', remove: 'minus', check: 'check', done: 'check', check_circle: 'check-circle', cancel: 'close-circle',
    error: 'warning', error_outline: 'warning', warning: 'alert-triangle', info: 'info', info_outline: 'info', edit: 'edit',
    delete: 'trash', delete_outline: 'trash', content_copy: 'copy', file_copy: 'copy', download: 'download', file_download: 'download',
    upload: 'upload', file_upload: 'upload', filter_list: 'filter', menu: 'menu', more_horiz: 'more-horizontal', more_vert: 'more-vertical',
    open_in_new: 'external-link', notifications: 'bell', notifications_none: 'bell', mail: 'mail', email: 'mail', message: 'message',
    chat: 'message', description: 'file', insert_drive_file: 'file', folder: 'folder', folder_open: 'folder', trending_up: 'trending-up',
    bar_chart: 'chart', insert_chart: 'chart', analytics: 'chart', show_chart: 'chart', storage: 'database', cloud: 'cloud',
    person: 'user', account_circle: 'user', group: 'users', people: 'users', lock: 'lock', visibility: 'eye', visibility_off: 'eye-off',
    credit_card: 'credit-card', attach_money: 'dollar', paid: 'dollar', dashboard: 'dashboard', help: 'help', help_outline: 'help',
    calendar_today: 'calendar', event: 'calendar', schedule: 'clock', access_time: 'clock', code: 'code', inbox: 'inbox',
    support_agent: 'support', phone: 'phone', arrow_forward: 'arrow-right', arrow_back: 'arrow-left', arrow_upward: 'arrow-up',
    arrow_downward: 'arrow-down', chevron_right: 'chevron-right', navigate_next: 'chevron-right', keyboard_arrow_right: 'chevron-right',
    chevron_left: 'chevron-left', navigate_before: 'chevron-left', keyboard_arrow_left: 'chevron-left', expand_more: 'chevron-down',
    keyboard_arrow_down: 'chevron-down', arrow_drop_down: 'chevron-down', expand_less: 'chevron-up', keyboard_arrow_up: 'chevron-up',
    arrow_drop_up: 'chevron-up', list: 'list', view_list: 'list', table_chart: 'table', table_rows: 'table', label: 'tag',
    search_off: 'search-off', north_east: 'north-east', auto_awesome: 'sparkle',
  },
  fa: {
    home: 'home', user: 'user', users: 'users', cog: 'settings', gear: 'settings', search: 'search', times: 'close', xmark: 'close',
    plus: 'plus', minus: 'minus', check: 'check', trash: 'trash', 'trash-alt': 'trash', edit: 'edit', pencil: 'edit', 'pencil-alt': 'edit',
    pen: 'edit', download: 'download', upload: 'upload', bell: 'bell', envelope: 'mail', lock: 'lock', eye: 'eye', 'eye-slash': 'eye-off',
    'info-circle': 'info', 'exclamation-triangle': 'alert-triangle', 'exclamation-circle': 'warning', 'question-circle': 'help',
    calendar: 'calendar', clock: 'clock', 'chevron-right': 'chevron-right', 'chevron-left': 'chevron-left', 'chevron-up': 'chevron-up',
    'chevron-down': 'chevron-down', 'arrow-right': 'arrow-right', 'arrow-left': 'arrow-left', 'arrow-up': 'arrow-up',
    'arrow-down': 'arrow-down', bars: 'menu', 'sign-out-alt': 'logout', copy: 'copy', filter: 'filter', folder: 'folder', file: 'file',
    database: 'database', cloud: 'cloud', 'chart-line': 'trending-up', 'chart-bar': 'chart', 'credit-card': 'credit-card',
    'dollar-sign': 'dollar', phone: 'phone', comment: 'message', 'external-link-alt': 'external-link', 'ellipsis-h': 'more-horizontal',
    'ellipsis-v': 'more-vertical', 'check-circle': 'check-circle', 'times-circle': 'close-circle', list: 'list',
  },
  bi: {
    house: 'home', person: 'user', people: 'users', gear: 'settings', search: 'search', x: 'close', plus: 'plus', dash: 'minus',
    check: 'check', trash: 'trash', pencil: 'edit', download: 'download', upload: 'upload', bell: 'bell', envelope: 'mail', lock: 'lock',
    eye: 'eye', 'eye-slash': 'eye-off', 'info-circle': 'info', 'exclamation-triangle': 'alert-triangle', 'question-circle': 'help',
    calendar: 'calendar', clock: 'clock', 'chevron-right': 'chevron-right', 'chevron-left': 'chevron-left', 'chevron-up': 'chevron-up',
    'chevron-down': 'chevron-down', 'arrow-right': 'arrow-right', 'arrow-left': 'arrow-left', 'arrow-up': 'arrow-up',
    'arrow-down': 'arrow-down', list: 'menu', 'box-arrow-right': 'logout', clipboard: 'copy', funnel: 'filter', folder: 'folder',
    'file-earmark': 'file', database: 'database', cloud: 'cloud', 'graph-up': 'trending-up', 'bar-chart': 'chart',
    'credit-card': 'credit-card', 'currency-dollar': 'dollar', telephone: 'phone', chat: 'message', 'box-arrow-up-right': 'external-link',
    'three-dots': 'more-horizontal', 'three-dots-vertical': 'more-vertical', 'check-circle': 'check-circle', 'x-circle': 'close-circle',
  },
};
const FA_STYLE = /^(fa|fas|far|fab|fal|fad|fa-solid|fa-regular|fa-brands|fa-light|fa-fw|fa-lg|fa-xs|fa-sm|fa-[0-9]x|fa-spin|fa-pulse)$/;

function iconOf(tagName, attrText, text) {
  const cls = /\sclass="([^"]*)"/.exec(attrText)?.[1] ?? '';
  const classes = cls.split(/\s+/).filter(Boolean);
  if (tagName === 'mat-icon') {
    if (/\[?svgIcon\]?=/.test(attrText)) return { skip: 'svg icon from a registry' };
    const fontIcon = /\sfontIcon="([^"]+)"/.exec(attrText)?.[1];
    const name = (fontIcon ?? text).trim();
    if (!name || /\{\{|\[\(?fontIcon/.test(name + attrText)) return { skip: 'the icon name is dynamic' };
    return { kind: 'material', name, rest: classes, drop: [/^mat-/, /^material-/] };
  }
  const material = classes.find((c) => /^material-(icons|symbols)/.test(c));
  if (material) {
    if (/\{\{/.test(text) || !text.trim()) return { skip: 'the icon name is dynamic' };
    return { kind: 'material', name: text.trim(), rest: classes, drop: [/^material-(icons|symbols)/] };
  }
  const bi = classes.find((c) => /^bi-[\w-]+$/.test(c));
  if (classes.includes('bi') && bi) return { kind: 'bi', name: bi.slice(3), rest: classes, drop: [/^bi$/, /^bi-[\w-]+$/] };
  if (classes.some((c) => /^fa[srlbd]?$|^fa-(solid|regular|brands|light)$/.test(c))) {
    const fa = classes.find((c) => /^fa-[\w-]+$/.test(c) && !FA_STYLE.test(c));
    if (fa) return { kind: 'fa', name: fa.slice(3), rest: classes, drop: [/^fa[srlbd]?$/, /^fa-[\w-]+$/] };
  }
  return null;
}

function convertIcons(source) {
  const done = [], left = [];
  const out = source.replace(/<(mat-icon|span|i)\b([^>]*)>([^<]*)<\/\1>/g, (whole, tag, attrs, text, offset) => {
    const icon = iconOf(tag, attrs, text);
    if (!icon) return whole;
    const line = source.slice(0, offset).split('\n').length;
    if (icon.skip) { left.push({ line, name: '', reason: icon.skip }); return whole; }
    const mapped = ICON_NAMES[icon.kind][icon.name];
    if (!mapped) { left.push({ line, name: icon.name, reason: `no library icon for "${icon.name}"` }); return whole; }
    const kept = icon.rest.filter((c) => !icon.drop.some((d) => d.test(c)));
    const other = attrs.replace(/\sclass="[^"]*"/, '').replace(/\saria-hidden="[^"]*"/, '').replace(/\sfontIcon="[^"]*"/, '').trimEnd();
    done.push({ line, name: icon.name, to: mapped });
    return `<pui-lib-icon name="${mapped}"${kept.length ? ` class="${kept.join(' ')}"` : ''}${other}></pui-lib-icon>`;
  });
  return { out, done, left };
}

if (input.icons) {
  const spec = { tag: 'pui-lib-icon', component: 'IconComponent' };
  for (const file of all.filter((f) => f.endsWith('.html'))) {
    const owner = owners.get(path.resolve(file));
    const plain = input.framework === 'html';
    const source = fs.readFileSync(file, 'utf8');
    if (!/mat-icon|material-|\bfa[srlbd]?\b|\bbi\b/.test(source)) continue;
    const { out, done, left } = convertIcons(source);
    const here = rel(file);
    for (const l of left) report.skipped.push({ type: 'icon', component: owner && rel(owner), file: here, line: l.line, reason: l.reason });
    if (!done.length) continue;
    if (!plain && (!owner || !addImport(owner, spec, dry))) {
      for (const d of done) report.skipped.push({ type: 'icon', component: owner && rel(owner), file: here, line: d.line, reason: 'could not add the library import to its component or module' });
      continue;
    }
    for (const d of done) report.replaced.push({ type: 'icon', component: owner && rel(owner), file: here, line: d.line, warnings: [] });
    if (!dry) fs.writeFileSync(file, out);
  }
}

console.log(JSON.stringify(report));
