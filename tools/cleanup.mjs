// Dead code agent and formatter. Deterministic: no AI tokens.
// stdin: {"app": dir, "files": [changed files, relative to app], "before": {file: text before the migration},
//         "library": {ClassName: selector}, "dry": bool, "format": bool}
// Only removes what the migration made unused: a component that was used before and is not any more, an import
// no template uses, a class member the old template used and nothing uses now, an import nothing refers to.
// stdout: {removedFiles, removedImports, removedMembers, formatted, note}
import fs from 'node:fs';
import path from 'node:path';
import ts from 'typescript';

const input = JSON.parse(fs.readFileSync(0, 'utf8'));
const { app, dry = false } = input;
const changed = new Set((input.files ?? []).map((f) => f.replaceAll('\\', '/')));
const before = input.before ?? {};
const libraryOf = input.library ?? {};
const src = path.join(app, 'src');
const rel = (f) => path.relative(app, f).replaceAll('\\', '/');
const report = { removedFiles: [], removedImports: [], removedMembers: [], formatted: [], note: '' };

const walk = (dir, out = []) => {
  if (!fs.existsSync(dir)) return out;
  for (const e of fs.readdirSync(dir, { withFileTypes: true })) {
    if (e.name === 'node_modules' || e.name.startsWith('.')) continue;
    const p = path.join(dir, e.name);
    if (e.isDirectory()) walk(p, out); else out.push(p);
  }
  return out;
};
const text = new Map();   // file -> current text (kept in memory, written at the end)
const read = (f) => (text.has(f) ? text.get(f) : (text.set(f, fs.readFileSync(f, 'utf8')), text.get(f)));
const deleted = new Set();
let files = walk(src);
const isCode = (f) => f.endsWith('.ts') && !f.endsWith('.d.ts');
const live = () => files.filter((f) => !deleted.has(f));

function components() {
  const found = [];
  for (const file of live().filter((f) => isCode(f) && !f.endsWith('.spec.ts'))) {
    const source = read(file);
    if (!source.includes('@Component')) continue;
    const sf = ts.createSourceFile(file, source, ts.ScriptTarget.Latest, true);
    const visit = (node) => {
      const decorators = ts.canHaveDecorators(node) ? ts.getDecorators(node) : undefined;
      const deco = decorators?.find((d) => ts.isCallExpression(d.expression) && d.expression.expression.getText() === 'Component');
      if (deco && ts.isClassDeclaration(node) && node.name) {
        const meta = deco.expression.arguments[0];
        const prop = (n) => meta?.properties?.find((p) => p.name?.getText() === n)?.initializer;
        const selector = prop('selector')?.text ?? null;
        const url = prop('templateUrl')?.text;
        const inline = prop('template');
        const styles = [prop('styleUrl'), ...(prop('styleUrls')?.elements ?? [])].filter(Boolean).map((s) => path.resolve(path.dirname(file), s.text));
        const html = url ? path.resolve(path.dirname(file), url) : null;
        const template = html ? (fs.existsSync(html) ? read(html) : '') : (inline?.text ?? inline?.getText?.() ?? '');
        found.push({ file, sf, node, name: node.name.text, selector, html, template, styles, imports: prop('imports') });
      }
      ts.forEachChild(node, visit);
    };
    visit(sf);
  }
  return found;
}
const allTemplates = () => live().filter((f) => f.endsWith('.html')).map(read).join('\n')
  + live().filter((f) => isCode(f) && !f.endsWith('.spec.ts')).map((f) => { const m = [...read(f).matchAll(/template:\s*`([\s\S]*?)`/g)]; return m.map((x) => x[1]).join('\n'); }).join('\n');
const usedTag = (html, selector) => new RegExp(`<${selector.replace(/[-]/g, '\\-')}[\\s>/]`).test(html);
const count = (name, exclude = null) => {
  const re = new RegExp(`(?<![\\w$])${name.replace(/\$/g, '\\$')}(?![\\w$])`, 'g');
  let n = 0;
  for (const f of live()) if (f !== exclude && /\.(ts|html)$/.test(f)) n += (read(f).match(re) ?? []).length;
  return n;
};
function splice(source, edits) {
  for (const e of edits.sort((a, b) => b.start - a.start)) source = source.slice(0, e.start) + e.text + source.slice(e.end);
  return source;
}

// A: component imports that the template no longer uses
function unusedStandaloneImports() {
  let removed = 0;
  for (const c of components()) {
    if (!c.imports || !ts.isArrayLiteralExpression(c.imports) || !c.template) continue;
    const others = new Map(components().map((o) => [o.name, o.selector]));
    const edits = [];
    for (const el of c.imports.elements) {
      const name = el.getText();
      const selector = libraryOf[name] ?? others.get(name);
      if (!selector || !/^[a-z][\w-]*$/.test(selector) || usedTag(c.template, selector)) continue;
      const end = c.imports.elements.indexOf(el) < c.imports.elements.length - 1 ? c.imports.elements[c.imports.elements.indexOf(el) + 1].getStart() : el.getEnd();
      edits.push({ start: el.getStart(), end, text: '' });
      report.removedImports.push(`${rel(c.file)}: ${name} (not used in its template)`);
      removed++;
    }
    if (edits.length) text.set(c.file, splice(read(c.file), edits).replace(/,\s*\]/g, ']'));
  }
  return removed;
}

// B: components that were used before the migration and are not used any more
function orphans() {
  const comps = components();
  const html = allTemplates();
  const beforeAll = Object.values(before).join('\n');
  let removed = 0;
  for (const c of comps) {
    if (!c.selector || /^app-root$/.test(c.selector) || c.file.endsWith('.spec.ts')) continue;
    if (usedTag(html, c.selector)) continue;
    if (count(c.name, c.file) > 0) continue;                       // routes, dialogs, imports arrays still name the class
    const usedBefore = usedTag(beforeAll, c.selector) || new RegExp(`\\b${c.name}\\b`).test(beforeAll);
    if (!usedBefore) continue;                                     // dead before the migration: not ours to remove
    const base = c.file.replace(/\.ts$/, '');
    const pieces = [c.file, c.html, ...c.styles, `${base}.spec.ts`].filter((f) => f && fs.existsSync(f) && !deleted.has(f));
    for (const f of pieces) { deleted.add(f); report.removedFiles.push(rel(f)); }
    removed++;
  }
  return removed;
}

// C: members of a changed component that its old template used and nothing uses now
function deadMembers() {
  let removed = 0;
  for (const c of components()) {
    const key = rel(c.file);
    if (!changed.has(key) && !(c.html && changed.has(rel(c.html)))) continue;
    const old = c.html ? (before[rel(c.html)] ?? '') : '';
    const edits = [];
    for (const m of c.node.members) {
      if (!(ts.isMethodDeclaration(m) || ts.isPropertyDeclaration(m) || ts.isGetAccessor(m)) || !m.name || !ts.isIdentifier(m.name)) continue;
      if (m.modifiers?.some((x) => x.kind === ts.SyntaxKind.StaticKeyword) || ts.getDecorators?.(m)?.length) continue;
      const name = m.name.text;
      if (/^(ng[A-Z]\w*|constructor)$/.test(name)) continue;
      if (!new RegExp(`(?<![\\w$])${name}(?![\\w$])`).test(old)) continue;          // the old template did not use it
      if (count(name) > 1) continue;                                                // used somewhere else
      edits.push({ start: m.getFullStart(), end: m.getEnd(), text: '' });
      report.removedMembers.push(`${key}: ${name}`);
      removed++;
    }
    if (edits.length) text.set(c.file, splice(read(c.file), edits));
  }
  return removed;
}

// D: imports that nothing in the file uses
function unusedImportStatements() {
  let removed = 0;
  for (const file of live().filter((f) => isCode(f) && !f.endsWith('.spec.ts') && changed.has(rel(f)))) {
    const source = read(file);
    const sf = ts.createSourceFile(file, source, ts.ScriptTarget.Latest, true);
    const edits = [];
    for (const st of sf.statements) {
      if (!ts.isImportDeclaration(st) || !st.importClause || st.importClause.isTypeOnly) continue;
      const clause = st.importClause;
      const rest = source.slice(0, st.getStart()) + source.slice(st.getEnd());
      const used = (n) => new RegExp(`(?<![\\w$])${n.replace(/\$/g, '\\$')}(?![\\w$])`).test(rest);
      const named = clause.namedBindings;
      const names = named && ts.isNamedImports(named) ? [...named.elements] : [];
      const dead = names.filter((e) => !used(e.name.text));
      const defaultDead = clause.name && !used(clause.name.text);
      if (!dead.length && !defaultDead) continue;
      const keep = names.filter((e) => !dead.includes(e)).map((e) => e.getText());
      const keepDefault = clause.name && !defaultDead ? clause.name.text : '';
      const from = st.moduleSpecifier.getText();
      const next = keep.length || keepDefault
        ? `import ${[keepDefault, keep.length ? `{ ${keep.join(', ')} }` : ''].filter(Boolean).join(', ')} from ${from};`
        : '';
      edits.push({ start: st.getStart(), end: next ? st.getEnd() : st.getEnd() + (source[st.getEnd()] === '\n' ? 1 : 0), text: next });
      for (const e of dead) report.removedImports.push(`${rel(file)}: import ${e.name.text} (not used)`);
      if (defaultDead) report.removedImports.push(`${rel(file)}: import ${clause.name.text} (not used)`);
      removed += dead.length + (defaultDead ? 1 : 0);
    }
    if (edits.length) text.set(file, splice(source, edits));
  }
  return removed;
}

for (let round = 0; round < 4; round++) {
  const n = unusedStandaloneImports() + orphans() + deadMembers() + unusedImportStatements();
  if (!n) break;
}

if (!dry) {
  for (const [file, content] of text) if (!deleted.has(file) && fs.existsSync(file) && fs.readFileSync(file, 'utf8') !== content) fs.writeFileSync(file, content);
  for (const f of deleted) fs.rmSync(f, { force: true });
  for (const f of deleted) { let d = path.dirname(f); while (d.startsWith(src) && d !== src && fs.existsSync(d) && !fs.readdirSync(d).length) { fs.rmdirSync(d); d = path.dirname(d); } }
}

// E: format the files the migration changed, with the project's own prettier settings when it has them
if (input.format && !dry) {
  let prettier = null;
  try { prettier = (await import('prettier')).default ?? (await import('prettier')); } catch { report.note = 'prettier is not installed in the pod tools folder (run npm install there); nothing was formatted'; }
  if (prettier) {
    const codeFiles = live().filter((f) => isCode(f) && !f.endsWith('.spec.ts'));
    const singles = codeFiles.map((f) => (fs.readFileSync(f, 'utf8').match(/from '/g) ?? []).length).reduce((a, b) => a + b, 0);
    const doubles = codeFiles.map((f) => (fs.readFileSync(f, 'utf8').match(/from "/g) ?? []).length).reduce((a, b) => a + b, 0);
    for (const key of changed) {
      const file = path.join(app, key);
      if (!fs.existsSync(file) || deleted.has(file) || !/\.(ts|html|scss|css)$/.test(file) || file.endsWith('.spec.ts')) continue;
      const own = await prettier.resolveConfig(file, { editorconfig: true });
      const options = own ?? { singleQuote: singles >= doubles, printWidth: 120 };
      const parser = file.endsWith('.html') ? 'angular' : file.endsWith('.ts') ? 'typescript' : file.endsWith('.scss') ? 'scss' : 'css';
      try {
        const source = fs.readFileSync(file, 'utf8');
        const out = await prettier.format(source, { ...options, parser });
        if (out !== source) { fs.writeFileSync(file, out); report.formatted.push(key); }
      } catch (error) { report.note += `${key}: not formatted (${String(error.message).split('\n')[0].slice(0, 80)}); `; }
    }
  }
}
console.log(JSON.stringify(report));
