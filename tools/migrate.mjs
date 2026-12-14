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
const types = input.types ?? [input.type];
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
console.log(JSON.stringify(report));
