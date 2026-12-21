// Reads an Angular library (source tree or built package) and prints its components as JSON.
// Usage: node index.mjs <libraryDir>
import fs from 'node:fs';
import path from 'node:path';
import ts from 'typescript';

const root = path.resolve(process.argv[2]);
const SKIP = new Set(['node_modules', 'dist', '.git', 'coverage', '.angular', 'target']);

function walk(dir, out = []) {
  for (const e of fs.readdirSync(dir, { withFileTypes: true })) {
    const p = path.join(dir, e.name);
    if (e.isDirectory()) { if (!SKIP.has(e.name)) walk(p, out); }
    else if (/\.ts$/.test(e.name) && !/\.(spec|test)\.ts$/.test(e.name)) out.push(p);
  }
  return out;
}

// The library is the folder whose package.json has Angular as a peer dependency.
function findPackage(dir, depth = 0) {
  const file = path.join(dir, 'package.json');
  if (fs.existsSync(file)) {
    const pkg = JSON.parse(fs.readFileSync(file, 'utf8').replace(/^\uFEFF/, ''));
    if (pkg.peerDependencies?.['@angular/core']) return { dir, pkg };
  }
  if (depth > 4) return null;
  for (const e of fs.readdirSync(dir, { withFileTypes: true })) {
    if (!e.isDirectory() || SKIP.has(e.name)) continue;
    const found = findPackage(path.join(dir, e.name), depth + 1);
    if (found) return found;
  }
  return null;
}

const found = findPackage(root);
if (!found) { console.error(`No Angular library package.json under ${root}`); process.exit(2); }
const meta = { library: found.pkg.name, version: found.pkg.version, peerDependencies: found.pkg.peerDependencies };
if (process.argv.includes('--version-only')) { console.log(JSON.stringify(meta)); process.exit(0); }

const text = (node) => (node && ts.isStringLiteralLike(node) ? node.text : undefined);
const prop = (obj, name) =>
  obj?.properties.find((p) => ts.isPropertyAssignment(p) && p.name.getText() === name)?.initializer;
const decorator = (node, name) =>
  (ts.canHaveDecorators(node) ? ts.getDecorators(node) ?? [] : [])
    .map((d) => d.expression)
    .find((e) => ts.isCallExpression(e) && e.expression.getText() === name);

function members(cls) {
  const inputs = [], outputs = [];
  for (const m of cls.members) {
    if (!m.name) continue;
    const name = m.name.getText().replace(/['"]/g, '');
    const type = m.type?.getText() ?? m.parameters?.[0]?.type?.getText();
    const input = decorator(m, 'Input'), output = decorator(m, 'Output');
    if (input) inputs.push({ name: text(input.arguments[0]) ?? name, type: type ?? 'unknown' });
    else if (output) outputs.push(text(output.arguments[0]) ?? name);
    else if (ts.isPropertyDeclaration(m) && m.initializer && ts.isCallExpression(m.initializer)) {
      const call = m.initializer;
      const fn = call.expression.getText();
      const t = call.typeArguments?.[0]?.getText() ?? type ?? 'unknown';
      if (fn === 'input' || fn === 'input.required') inputs.push({ name, type: t, required: fn.endsWith('required') });
      if (fn === 'output') outputs.push(name);
      if (fn === 'model' || fn === 'model.required') { inputs.push({ name, type: t }); outputs.push(`${name}Change`); }
    }
  }
  return { inputs, outputs };
}

// Built packages declare components as: static ɵcmp: ɵɵComponentDeclaration<Class, "selector", never, {inputs}, {outputs}, ...>
function fromDeclaration(cls) {
  const decl = cls.members.find((m) => m.name?.getText() === 'ɵcmp');
  const args = decl?.type?.typeArguments;
  if (!args) return null;
  const literal = (n) => (n && ts.isLiteralTypeNode(n) ? text(n.literal) : undefined);
  const keys = (n) => (n && ts.isTypeLiteralNode(n) ? n.members.map((m) => m.name.getText().replace(/['"]/g, '')) : []);
  return {
    selector: literal(args[1]),
    inputs: keys(args[3]).map((name) => ({
      name,
      type: cls.members.filter((m) => m.name?.getText() === name)
        .map((m) => (m.type ?? m.parameters?.[0]?.type)?.getText()).find(Boolean) ?? 'unknown',
    })),
    outputs: keys(args[4]),
  };
}

const components = new Map();
// The shapes behind the inputs (table columns, actions...) and the public methods of the toast service: without them
// a component with a `columns` input cannot be used properly.
const types = {}, services = {};
for (const file of walk(found.dir)) {
  const sf = ts.createSourceFile(file, fs.readFileSync(file, 'utf8'), ts.ScriptTarget.Latest, true);
  const visit = (node) => {
    if ((ts.isInterfaceDeclaration(node) || ts.isTypeAliasDeclaration(node)) && node.name) {
      types[node.name.text] = node.getText().replace(/\/\*[\s\S]*?\*\//g, '').replace(/^export\s+(declare\s+)?/, '').replace(/\n\s*\n/g, '\n');
    }
    if (ts.isClassDeclaration(node) && node.name?.text === 'ToastService') {
      services[node.name.text] = node.members
        .filter((m) => (ts.isMethodDeclaration(m) || ts.isMethodSignature(m)) && !ts.getModifiers(m)?.some((x) => x.kind === ts.SyntaxKind.PrivateKeyword))
        .map((m) => `${m.name.getText()}(${m.parameters.map((p) => p.getText()).join(', ')})`);
    }
    if (ts.isClassDeclaration(node) && node.name) {
      const dec = decorator(node, 'Component');
      const data = dec
        ? { selector: text(prop(dec.arguments[0], 'selector')), ...members(node) }
        : fromDeclaration(node);
      if (data?.selector) {
        components.set(node.name.text, {
          name: node.name.text,
          importPath: found.pkg.name,
          sourceFile: path.relative(found.dir, file).replaceAll('\\', '/'),
          ...data,
        });
      }
    }
    ts.forEachChild(node, visit);
  };
  visit(sf);
}
console.log(JSON.stringify({ ...meta, components: [...components.values()].sort((a, b) => a.selector.localeCompare(b.selector)), types, services }));
